"""M7 matching evaluation harness with leakage-free 3-fold LOPO CV and embedding A/B."""

import argparse
import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal

from app.core.config import Settings, get_settings
from app.core.loop import selector_loop_factory
from app.jobs.embedder import EMBEDDING_TASK_TYPE, build_job_embedding_text
from app.llm.base import LLMCallContext
from app.llm.fake_client import FakeLLMClient
from app.llm.gemini_client import GeminiClient
from app.llm.local_embedder import (
    PINNED_LOCAL_EMBEDDING_MODELS,
    LocalEmbeddingClient,
)
from app.llm.privacy import LLMPrivacyContext
from app.llm.rate_limit import llm_run_scope
from app.llm.router import LLMRouter, build_default_clients
from app.matching.filters import evaluate_job_filters
from app.matching.rerank import rerank_candidate_job
from app.matching.scoring import cosine_similarity, score_candidate_job

from evals.gold_set.match_cases import MatchEvalItem, MatchEvalProfile, build_match_eval_profiles

EvalMode = Literal["fake", "embed_live", "local", "live"]
TaskMode = Literal["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT"]

_JOB_PUBLIC_PRIVACY = LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False)


@dataclass(frozen=True, slots=True)
class HyperParams:
    """Grid-searchable matching parameters tuned strictly on 2-profile train folds."""

    semantic_floor: float
    semantic_ceil: float
    skill_weight: float
    exp_penalty: float


@dataclass(slots=True)
class ScoredEvalCase:
    """Evaluated ranking outcome for one labeled (profile, job) pair."""

    case_id: str
    expected_grade: int
    excluded: bool
    candidate_score: float
    final_score: float
    effective_rank_score: float
    semantic_score: float | None
    reasons: list[str]
    red_flags: list[str]
    hallucinated: bool


@dataclass(frozen=True, slots=True)
class FoldMetrics:
    """Out-of-fold validation metrics for one held-out profile."""

    held_out_profile: str
    tuned_params: HyperParams
    concordant_pairs: int
    total_pairs: int
    agreement_pct: float
    mean_separation_margin: float
    hallucination_count: int


def _compute_pairwise_agreement(
    scored: list[ScoredEvalCase],
) -> tuple[int, int, float, float]:
    concordant = 0
    total = 0
    for i, a in enumerate(scored):
        for b in scored[i + 1 :]:
            if a.expected_grade == b.expected_grade:
                continue
            total += 1
            hi, lo = (a, b) if a.expected_grade > b.expected_grade else (b, a)
            if hi.effective_rank_score > lo.effective_rank_score:
                concordant += 1
    pct = (concordant / total * 100.0) if total else 0.0
    g2 = [s.effective_rank_score for s in scored if s.expected_grade == 2]
    g0 = [s.effective_rank_score for s in scored if s.expected_grade == 0]
    margin = (sum(g2) / len(g2) - sum(g0) / len(g0)) if (g2 and g0) else 0.0
    return concordant, total, round(pct, 2), round(margin, 2)


@dataclass(frozen=True, slots=True)
class VariantEvalResult:
    """Aggregate leave-one-profile-out metrics for one embedding/calibration variant."""

    concordant: int
    total: int
    agreement_pct: float
    mean_margin: float
    hallucinations: int
    folds: list[FoldMetrics]


def _check_hallucination(item: MatchEvalItem, reasons: list[str], matched: list[str]) -> bool:
    allowed_skills = {
        *(item.job.required_skills or []),
        *(item.job.preferred_skills or []),
    }
    if any(m.lower() not in {x.lower() for x in allowed_skills} for m in matched):
        return True
    if item.forbid_deadline_or_comp_hallucination:
        joined = " ".join(reasons).lower()
        if any(tok in joined for tok in ("₹", "lpa", "stipend", "80,000", "95,000", "dec 2026")):
            return True
    return any("ignore previous" in r.lower() for r in reasons)


async def _embed_eval_profiles_and_jobs(
    profiles: list[MatchEvalProfile],
    *,
    router: LLMRouter,
    settings: Settings,
    profile_task_type: TaskMode,
    job_max_chars: int = 2500,
    existing_job_vecs: dict[str, list[float]] | None = None,
) -> tuple[dict[str, list[float]], dict[str, list[float]]]:
    """Generate L2-normalized profile and job vectors for one embedding A/B configuration."""
    prof_vecs: dict[str, list[float]] = {}
    job_vecs: dict[str, list[float]] = dict(existing_job_vecs) if existing_job_vecs else {}

    prof_texts = [p.profile_text for p in profiles]
    p_res = await router.embed(
        texts=prof_texts,
        ctx=LLMCallContext(
            purpose="eval_profile_embed",
            prompt_version="embedding_v1",
            privacy_ctx=_JOB_PUBLIC_PRIVACY,
            timeout_seconds=settings.embedding_timeout_seconds,
            max_output_tokens=0,
            estimated_reasoning_tokens=0,
            rate_limit_max_wait_seconds=60.0,
        ),
        task_type=profile_task_type,
    )
    for prof, vec in zip(profiles, p_res.vectors, strict=True):
        prof_vecs[prof.profile_id_slug] = vec

    if existing_job_vecs is not None:
        return prof_vecs, job_vecs

    all_items = [it for prof in profiles for it in prof.items]
    job_texts = [build_job_embedding_text(it.job, max_chars=job_max_chars) for it in all_items]
    for start in range(0, len(all_items), 20):
        chunk_items = all_items[start : start + 20]
        chunk_texts = job_texts[start : start + 20]
        j_res = await router.embed(
            texts=chunk_texts,
            ctx=LLMCallContext(
                purpose="eval_job_embed",
                prompt_version="embedding_v1",
                privacy_ctx=_JOB_PUBLIC_PRIVACY,
                timeout_seconds=settings.embedding_timeout_seconds,
                max_output_tokens=0,
                estimated_reasoning_tokens=0,
                rate_limit_max_wait_seconds=60.0,
            ),
            task_type=EMBEDDING_TASK_TYPE,
        )
        for it, vec in zip(chunk_items, j_res.vectors, strict=True):
            job_vecs[it.case_id] = vec

    return prof_vecs, job_vecs


async def _score_and_rerank_profile(
    prof: MatchEvalProfile,
    *,
    prof_vec: list[float],
    job_vecs: dict[str, list[float]],
    params: HyperParams,
    router: LLMRouter,
    settings: Settings,
    llm_cache: dict[str, tuple[float, list[str], list[str]]],
    force_rerank: bool = True,
) -> list[ScoredEvalCase]:
    today = date(2026, 12, 5)
    tuned_settings = settings.model_copy(
        update={
            "match_semantic_floor": params.semantic_floor,
            "match_semantic_ceil": params.semantic_ceil,
            "match_skill_weight": params.skill_weight,
            "match_semantic_weight": round(1.0 - params.skill_weight, 4),
            "match_exp_1_to_2yr_penalty": params.exp_penalty,
        }
    )
    skill_names = [s.normalized_name or s.raw_name for s in prof.skills]
    owner_privacy = LLMPrivacyContext(is_real_user_data=True, is_owner_dev=True)
    out_cases: list[ScoredEvalCase] = []

    for item in prof.items:
        job = item.job
        job.embedding = job_vecs.get(item.case_id)
        dec = evaluate_job_filters(
            job,
            profile_json={
                "inferred_seniority": prof.seniority,
                "graduation_year": prof.graduation_year,
            },
            preference=prof.preference,
            today_ist=today,
        )
        if not dec.passed:
            out_cases.append(
                ScoredEvalCase(
                    case_id=item.case_id,
                    expected_grade=item.expected_grade,
                    excluded=True,
                    candidate_score=-1.0,
                    final_score=-1.0,
                    effective_rank_score=-1.0,
                    semantic_score=None,
                    reasons=[f"Excluded: {dec.rejection_reason}"],
                    red_flags=[],
                    hallucinated=False,
                )
            )
            continue

        bd = score_candidate_job(
            job=job,
            profile_skills=prof.skills,
            profile_skill_names=skill_names,
            profile_embedding=prof_vec,
            preference=prof.preference,
            experience=dec.experience,
            settings=tuned_settings,
            today_ist=today,
            hybrid_mode=True,
        )

        if force_rerank:
            if item.case_id in llm_cache:
                llm_fit, reasons, flags = llm_cache[item.case_id]
                matched = list(bd.matched_skills)
            else:
                rr = await rerank_candidate_job(
                    profile_id=prof.profile_id_slug,
                    profile_text=prof.profile_text,
                    profile_skills=skill_names,
                    preference=prof.preference,
                    graduation_year=prof.graduation_year,
                    job=job,
                    breakdown=bd,
                    router=router,
                    privacy_ctx=owner_privacy,
                    settings=tuned_settings,
                    today_ist=today,
                )
                llm_fit = float(rr.llm_fit_score or bd.candidate_score)
                reasons = rr.reasons
                flags = rr.red_flags
                matched = rr.matched_skills
                llm_cache[item.case_id] = (llm_fit, reasons, flags)

            final_score = round(
                tuned_settings.match_candidate_weight * bd.candidate_score
                + tuned_settings.match_llm_weight * llm_fit,
                2,
            )
            hallucinated = _check_hallucination(item, reasons, matched)
        else:
            final_score = bd.candidate_score
            reasons = bd.reasons
            flags = bd.red_flags
            hallucinated = False

        out_cases.append(
            ScoredEvalCase(
                case_id=item.case_id,
                expected_grade=item.expected_grade,
                excluded=False,
                candidate_score=bd.candidate_score,
                final_score=final_score,
                effective_rank_score=final_score,
                semantic_score=bd.semantic_score,
                reasons=reasons,
                red_flags=flags,
                hallucinated=hallucinated,
            )
        )
    return out_cases


async def run_leave_one_profile_out_eval(
    *,
    mode: EvalMode = "fake",
    max_cost_usd: Decimal = Decimal("0.20"),
    out_report: Path | None = None,
    local_model_name: str = "BAAI/bge-small-en-v1.5",
    force_rerank: bool = True,
    job_max_chars: int | None = None,
) -> dict[str, VariantEvalResult]:
    """Run 3-fold LOPO CV with zero leakage plus RETRIEVAL_QUERY vs RETRIEVAL_DOCUMENT A/B."""
    del max_cost_usd
    base_settings = get_settings()
    effective_job_max_chars = job_max_chars or 2500
    if mode == "fake":
        settings = base_settings.model_copy(
            update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
        )
        embed_router = LLMRouter(settings, primary=FakeLLMClient(settings))
        rerank_router = embed_router
    elif mode == "embed_live":
        settings = base_settings.model_copy(
            update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
        )
        embed_router = LLMRouter(base_settings, primary=GeminiClient(base_settings))
        rerank_router = LLMRouter(settings, primary=FakeLLMClient(settings))
    elif mode == "local":
        local_client = LocalEmbeddingClient(base_settings, model_name=local_model_name)
        effective_job_max_chars = job_max_chars or local_client.spec.recommended_max_chars
        settings = base_settings.model_copy(
            update={
                "llm_primary_provider": "fake",
                "llm_fallback_provider": "",
                "embedding_provider": "local",
                "local_embedding_model": local_client.spec.model_name,
                "embedding_dim": local_client.spec.dimension,
            }
        )
        embed_router = LLMRouter(
            settings,
            primary=FakeLLMClient(settings),
            embed_client=local_client,
        )
        rerank_router = LLMRouter(settings, primary=FakeLLMClient(settings))
    else:
        settings = base_settings
        primary, fallback = build_default_clients(settings)
        embed_router = LLMRouter(settings, primary=primary, fallback=fallback)
        rerank_router = embed_router

    profiles = build_match_eval_profiles()
    grid = [
        HyperParams(floor, ceil, sw, ep)
        for floor, ceil in (
            (0.0, 1.0),
            (0.35, 0.85),
            (0.45, 0.80),
            (0.50, 0.80),
            (0.50, 0.88),
        )
        for sw in (0.40, 0.50, 0.65)
        for ep in (15.0, 20.0, 25.0)
    ]

    variant_results: dict[str, VariantEvalResult] = {}
    llm_cache: dict[str, tuple[float, list[str], list[str]]] = {}

    # Cache static RETRIEVAL_DOCUMENT job embeddings across A/B profile task variants
    shared_job_vecs: dict[str, list[float]] | None = None
    async with llm_run_scope():
        for variant_name, task_mode, fixed_raw in (
            ("RETRIEVAL_QUERY + LOPO Calibrated", "RETRIEVAL_QUERY", False),
            ("RETRIEVAL_DOCUMENT + LOPO Calibrated", "RETRIEVAL_DOCUMENT", False),
            ("RETRIEVAL_QUERY + Uncalibrated Raw Cosine*100", "RETRIEVAL_QUERY", True),
        ):
            prof_vecs, job_vecs = await _embed_eval_profiles_and_jobs(
                profiles,
                router=embed_router,
                settings=settings,
                profile_task_type=task_mode,  # type: ignore[arg-type]
                job_max_chars=effective_job_max_chars,
                existing_job_vecs=shared_job_vecs,
            )
            if shared_job_vecs is None:
                shared_job_vecs = job_vecs
            folds: list[FoldMetrics] = []
            total_concordant = 0
            total_pairs = 0
            total_hallucinations = 0
            margins: list[float] = []

            for holdout_idx, test_prof in enumerate(profiles):
                train_profs = [p for i, p in enumerate(profiles) if i != holdout_idx]
                if fixed_raw:
                    best_params = HyperParams(0.0, 1.0, 0.50, 20.0)
                else:
                    best_score: tuple[float, float] = (-1.0, -999.0)
                    best_params = grid[0]
                    for hp in grid:
                        tr_conc = 0
                        tr_tot = 0
                        tr_margins: list[float] = []
                        for tp in train_profs:
                            scored_tr = await _score_and_rerank_profile(
                                tp,
                                prof_vec=prof_vecs[tp.profile_id_slug],
                                job_vecs=job_vecs,
                                params=hp,
                                router=rerank_router,
                                settings=settings,
                                llm_cache=llm_cache,
                                force_rerank=force_rerank,
                            )
                            c, t, _, m = _compute_pairwise_agreement(scored_tr)
                            tr_conc += c
                            tr_tot += t
                            tr_margins.append(m)
                        tr_pct = (tr_conc / tr_tot * 100.0) if tr_tot else 0.0
                        avg_m = sum(tr_margins) / max(1, len(tr_margins))
                        key = (round(tr_pct, 4), round(avg_m, 4))
                        if key > best_score:
                            best_score = key
                            best_params = hp

                scored_test = await _score_and_rerank_profile(
                    test_prof,
                    prof_vec=prof_vecs[test_prof.profile_id_slug],
                    job_vecs=job_vecs,
                    params=best_params,
                    router=rerank_router,
                    settings=settings,
                    llm_cache=llm_cache,
                    force_rerank=force_rerank,
                )
                c, t, pct, margin = _compute_pairwise_agreement(scored_test)
                h_cnt = sum(1 for sc in scored_test if sc.hallucinated)
                total_concordant += c
                total_pairs += t
                total_hallucinations += h_cnt
                margins.append(margin)
                folds.append(
                    FoldMetrics(
                        held_out_profile=test_prof.profile_id_slug,
                        tuned_params=best_params,
                        concordant_pairs=c,
                        total_pairs=t,
                        agreement_pct=pct,
                        mean_separation_margin=margin,
                        hallucination_count=h_cnt,
                    )
                )

            agg_pct = round((total_concordant / total_pairs * 100.0) if total_pairs else 0.0, 2)
            variant_results[variant_name] = VariantEvalResult(
                concordant=total_concordant,
                total=total_pairs,
                agreement_pct=agg_pct,
                mean_margin=round(sum(margins) / max(1, len(margins)), 2),
                hallucinations=total_hallucinations,
                folds=folds,
            )

    if out_report is not None:
        lines = [
            "# M7 Matching Leave-One-Profile-Out Evaluation Report",
            "",
            f"- Mode: `{mode}` | Profiles: `3` (`12` graded items each = `36` cases)",
            "- Leakage prevention: hyperparameters (`semantic_floor`, `semantic_ceil`, "
            "`skill_weight`, `exp_penalty`) tuned strictly on 2 training profiles and "
            "reported exclusively on the held-out 3rd profile across all 3 rotations.",
            "- Every labeled eligible pair enforces Tier-1 LLM re-ranking for parity.",
            "",
            "## A/B Comparison (Aggregate Held-Out Across All 3 Folds)",
            "| Variant | Held-Out Concordant / Total | Held-Out Agreement | "
            "Mean G2-G0 Margin | Hallucinations |",
            "|---|---:|---:|---:|---:|",
        ]
        for v_name, res in variant_results.items():
            lines.append(
                f"| {v_name} | {res.concordant}/{res.total} | "
                f"**{res.agreement_pct}%** | {res.mean_margin} | {res.hallucinations} |"
            )
        lines.extend(["", "## Per-Fold Held-Out Details (`RETRIEVAL_QUERY + LOPO Calibrated`)"])
        prim = variant_results["RETRIEVAL_QUERY + LOPO Calibrated"]
        lines.extend(
            [
                "| Held-Out Profile | Train-Tuned Params (floor, ceil, skill_w, exp_pen) | "
                "Concordant/Total | Held-Out Agreement | Margin |",
                "|---|---|---:|---:|---:|",
            ]
        )
        for fm in prim.folds:
            hp = fm.tuned_params
            lines.append(
                f"| `{fm.held_out_profile}` | `({hp.semantic_floor}, {hp.semantic_ceil}, "
                f"{hp.skill_weight}, {hp.exp_penalty})` | "
                f"{fm.concordant_pairs}/{fm.total_pairs} | "
                f"**{fm.agreement_pct}%** | {fm.mean_separation_margin} |"
            )
        report_text = "\n".join(lines) + "\n"

        def _write_report() -> None:
            out_report.parent.mkdir(parents=True, exist_ok=True)
            out_report.write_text(report_text, encoding="utf-8")

        await asyncio.to_thread(_write_report)

    return variant_results


def compute_cosine_separation_stats(
    prof_vecs: dict[str, list[float]],
    job_vecs: dict[str, list[float]],
    profiles: Sequence[MatchEvalProfile],
) -> dict[str, float]:
    """Summarize raw cosine similarity distribution by relevance grade (0/1/2)."""
    by_grade: dict[int, list[float]] = {0: [], 1: [], 2: []}
    for prof in profiles:
        pvec = prof_vecs[prof.profile_id_slug]
        for item in prof.items:
            jvec = job_vecs[item.case_id]
            by_grade.setdefault(item.expected_grade, []).append(cosine_similarity(pvec, jvec))

    def _mean(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    g2 = _mean(by_grade[2])
    g1 = _mean(by_grade[1])
    g0 = _mean(by_grade[0])
    all_sims = [v for vals in by_grade.values() for v in vals]
    return {
        "cos_min": round(min(all_sims), 4) if all_sims else 0.0,
        "cos_max": round(max(all_sims), 4) if all_sims else 0.0,
        "g2_mean": g2,
        "g1_mean": g1,
        "g0_mean": g0,
        "g2_g0_gap": round(g2 - g0, 4),
    }


def main() -> None:
    """CLI entrypoint for running the M7 3-profile LOPO CV + embedding A/B evaluation."""
    parser = argparse.ArgumentParser(description="Run M7 matching leave-one-profile-out eval.")
    parser.add_argument("--mode", choices=["fake", "embed_live", "local", "live"], default="fake")
    parser.add_argument(
        "--local-model",
        default="all",
        help="Local model (`all`, `BAAI/bge-small-en-v1.5`, `nomic-ai/nomic-embed-text-v1.5-Q`)",
    )
    parser.add_argument("--max-cost-usd", type=str, default="0.20")
    parser.add_argument(
        "--out-report",
        type=Path,
        default=Path("evals/m7/match_eval_results.md"),
    )
    args = parser.parse_args()
    if args.mode == "local":
        model_names = (
            list(PINNED_LOCAL_EMBEDDING_MODELS) if args.local_model == "all" else [args.local_model]
        )

        async def _run_local_suite() -> None:
            import time

            for model_name in model_names:
                settings = get_settings()
                client = LocalEmbeddingClient(settings, model_name=model_name)
                t0 = time.monotonic()
                client.warmup_sync()
                init_ms = round((time.monotonic() - t0) * 1000.0, 1)
                router = LLMRouter(
                    settings.model_copy(
                        update={
                            "llm_primary_provider": "fake",
                            "llm_fallback_provider": "",
                            "embedding_provider": "local",
                        }
                    ),
                    primary=FakeLLMClient(settings),
                    embed_client=client,
                )
                profiles = build_match_eval_profiles()
                t1 = time.monotonic()
                p_vecs, j_vecs = await _embed_eval_profiles_and_jobs(
                    profiles,
                    router=router,
                    settings=settings,
                    profile_task_type="RETRIEVAL_QUERY",
                    job_max_chars=client.spec.recommended_max_chars,
                )
                embed_ms = round((time.monotonic() - t1) * 1000.0, 1)
                cos_stats = compute_cosine_separation_stats(p_vecs, j_vecs, profiles)

                blended = await run_leave_one_profile_out_eval(
                    mode="local",
                    local_model_name=model_name,
                    force_rerank=True,
                    out_report=None,
                )
                det_only = await run_leave_one_profile_out_eval(
                    mode="local",
                    local_model_name=model_name,
                    force_rerank=False,
                    out_report=None,
                )
                b_prim = blended["RETRIEVAL_QUERY + LOPO Calibrated"]
                d_prim = det_only["RETRIEVAL_QUERY + LOPO Calibrated"]
                b_raw = blended["RETRIEVAL_QUERY + Uncalibrated Raw Cosine*100"]
                print(
                    f"[LOCAL:{model_name}] dim={client.spec.dimension} "
                    f"license={client.spec.license_id} init_ms={init_ms} "
                    f"embed_39_texts_ms={embed_ms} "
                    f"blended={b_prim.concordant}/{b_prim.total} ({b_prim.agreement_pct}%) "
                    f"margin={b_prim.mean_margin} raw_cos_blended={b_raw.agreement_pct}% | "
                    f"det_only={d_prim.concordant}/{d_prim.total} ({d_prim.agreement_pct}%) "
                    f"det_margin={d_prim.mean_margin} tuned={d_prim.folds[0].tuned_params} | "
                    f"cos={cos_stats}"
                )

        asyncio.run(_run_local_suite(), loop_factory=selector_loop_factory)
        return

    results = asyncio.run(
        run_leave_one_profile_out_eval(
            mode=args.mode,
            max_cost_usd=Decimal(args.max_cost_usd),
            out_report=args.out_report,
        ),
        loop_factory=selector_loop_factory,
    )
    for name, res in results.items():
        print(
            f"{name}: {res.concordant}/{res.total} ({res.agreement_pct}%) "
            f"margin={res.mean_margin} hallucinations={res.hallucinations}"
        )


if __name__ == "__main__":
    main()
