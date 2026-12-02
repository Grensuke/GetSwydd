"""M3 gold-set evaluation, dry-run budget estimator, and MIN_EXTRACTED_ALPHA_RATIO calibrator."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from app.core.config import Settings, get_settings
from app.db.models.profile import Skill
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import LLMPrivacyContext, resolve_privacy_context
from app.llm.rate_limit import (
    estimate_cost_usd,
    estimate_tokens,
    llm_run_scope,
    reset_provider_rate_limiters,
)
from app.llm.router import LLMRouter
from app.resume.extract_text import compute_alpha_ratio, extract_resume_text
from app.resume.normalizer import SkillNormalizer
from app.resume.taxonomy_seed import load_taxonomy_entries
from app.services.profile_service import run_profile_extraction_pipeline

from evals.gold_set.synthetic_cases import SYNTHETIC_GOLD_CASES, GoldResumeCase

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_PRIVATE_DIR = _BACKEND_DIR.parent / "data" / "private"


def _in_memory_taxonomy() -> list[Skill]:
    """Load seeded canonical skills into detached Skill ORM instances for offline eval."""
    return [
        Skill(
            id=uuid4(),
            canonical_name=entry.canonical_name,
            category=entry.category,
            aliases=list(entry.aliases),
        )
        for entry in load_taxonomy_entries()
    ]


async def _load_private_cases(
    private_dir: Path,
    *,
    settings: Settings,
    owner_email: str | None,
) -> list[tuple[GoldResumeCase, bool]]:
    labels_path = private_dir / "labels.json"
    resumes_dir = private_dir / "resumes"
    if not labels_path.exists():
        return []

    raw_items: list[dict[str, Any]] = json.loads(labels_path.read_text(encoding="utf-8"))
    loaded: list[tuple[GoldResumeCase, bool]] = []
    for item in raw_items:
        file_path = resumes_dir / str(item["filename"])
        if not file_path.exists():
            continue
        suffix = file_path.suffix.lower()
        kind: Literal["pdf", "docx"] = "docx" if suffix == ".docx" else "pdf"
        is_owner = bool(item.get("is_owner", False))
        privacy_ctx = resolve_privacy_context(
            owner_email if is_owner else None,
            is_synthetic=False,
            settings=settings,
        )
        extracted = await extract_resume_text(
            file_path.read_bytes(),
            kind=kind,
            settings=settings,
            privacy_ctx=privacy_ctx,
        )
        case = GoldResumeCase(
            case_id=str(item["case_id"]),
            split=str(item.get("split", "dev")),
            layout_tag=str(item.get("layout_tag", "private")),
            raw_text=extracted.text,
            extracted_links=tuple(
                {"url": ln.url, "label": ln.label, "is_contact": ln.is_contact}
                for ln in extracted.links
            ),
            expected_name=item.get("expected_name"),
            expected_email=item.get("expected_email"),
            expected_phone=item.get("expected_phone"),
            expected_seniority=str(item.get("expected_seniority", "student")),
            expected_canonical_skills=tuple(item.get("expected_canonical_skills", [])),
            forbidden_skills=tuple(item.get("forbidden_skills", [])),
            forbidden_substrings=tuple(item.get("forbidden_substrings", [])),
            disallowed_in_profile_text=tuple(item.get("disallowed_in_profile_text", [])),
            extra_urls_allowed=tuple(item.get("extra_urls_allowed", [])),
        )
        loaded.append((case, is_owner))
    return loaded


def _filter_cases(
    cases: Sequence[tuple[GoldResumeCase, LLMPrivacyContext]],
    split: str,
) -> list[tuple[GoldResumeCase, LLMPrivacyContext]]:
    if split == "all":
        return list(cases)
    return [(c, ctx) for c, ctx in cases if c.split == split]


@dataclass(frozen=True)
class CaseEvalResult:
    """Zero-PII per-case scoring record using anonymous case_id only."""

    case_id: str
    split: str
    layout_tag: str
    contact_hits: int
    contact_total: int
    seniority_hit: bool
    pre_tp: int
    pre_fp: int
    pre_fn: int
    pre_unsupported: int
    post_tp: int
    post_fp: int
    post_fn: int
    post_unsupported: int
    forbidden_leaks: int
    contact_text_leaks: int
    url_leaks: int


def _score_skills(
    predicted: set[str],
    expected: set[str],
) -> tuple[int, int, int]:
    tp = len(predicted & expected)
    fp = len(predicted - expected)
    fn = len(expected - predicted)
    return tp, fp, fn


async def run_calibration(
    cases: Sequence[tuple[GoldResumeCase, LLMPrivacyContext]],
) -> str:
    """Compute alpha_ratio and extracted character distributions for MIN_EXTRACTED_ALPHA_RATIO."""
    if not cases:
        return "Calibration dataset is empty; add files to data/private/resumes or run synthetic."
    ratios = [compute_alpha_ratio(c.raw_text) for c, _ in cases]
    chars = [len(c.raw_text.strip()) for c, _ in cases]
    ratios_sorted = sorted(ratios)
    chars_sorted = sorted(chars)
    p10_ratio = ratios_sorted[max(0, int(0.10 * len(ratios_sorted)) - 1)]
    min_ratio = ratios_sorted[0]
    median_ratio = ratios_sorted[len(ratios_sorted) // 2]
    recommended = max(0.45, round(min(0.65, p10_ratio - 0.05), 2))
    lines = [
        "# MIN_EXTRACTED_ALPHA_RATIO Calibration Report",
        "",
        f"- Cases evaluated: {len(cases)}",
        f"- Min char count: {chars_sorted[0]} | Median char count: "
        f"{chars_sorted[len(chars_sorted) // 2]}",
        f"- Alpha ratio range: {min_ratio:.3f} .. {ratios_sorted[-1]:.3f} "
        f"(median {median_ratio:.3f})",
        f"- Suggested threshold (`MIN_EXTRACTED_ALPHA_RATIO`): **{recommended:.2f}** "
        "(current default: `0.65`)",
        "",
        "| Anonymous ID | Split | Layout | Chars | Alpha Ratio |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for case, _ in cases:
        lines.append(
            f"| `{case.case_id}` | {case.split} | {case.layout_tag} | "
            f"{len(case.raw_text.strip())} | {compute_alpha_ratio(case.raw_text):.3f} |"
        )
    return "\n".join(lines)


async def run_dry_run_estimate(
    cases: Sequence[tuple[GoldResumeCase, LLMPrivacyContext]],
    settings: Settings,
) -> str:
    """Compute token budget, cost USD, and quota headroom without any external API call."""
    model = settings.llm_primary_model_strong
    total_in = 0
    for case, _ in cases:
        total_in += (
            estimate_tokens(case.raw_text, chars_per_token=settings.llm_chars_per_token_estimate)
            + 250
        )
    est_out = len(cases) * 900
    est_cost = estimate_cost_usd(model, total_in, est_out)
    lines = [
        "# M3 Evaluation Dry-Run Quota & Cost Estimate",
        "",
        f"- Target cases: **{len(cases)}**",
        f"- Primary provider/model: `{settings.llm_primary_provider}` / `{model}`",
        f"- Estimated input tokens: `{total_in}`",
        f"- Estimated output tokens: `{est_out}`",
        f"- Estimated cost USD: `${est_cost}` "
        f"(Groq daily budget: `${settings.groq_daily_budget_usd:.2f}`)",
        f"- Call cap check: `{len(cases)}` parse calls <= "
        f"`{settings.groq_max_calls_per_run}` max/run",
        f"- Gemini free-tier real-user protection active: `{settings.gemini_tier == 'free'}`",
    ]
    return "\n".join(lines)


async def evaluate_cases(
    cases: Sequence[tuple[GoldResumeCase, LLMPrivacyContext]],
    *,
    settings: Settings,
    live: bool,
    max_cost_usd: Decimal,
) -> str:
    """Execute pre-filter vs post-filter M3 evaluation cleanly and format Markdown report."""
    reset_provider_rate_limiters()
    taxonomy = _in_memory_taxonomy()
    normalizer = SkillNormalizer(taxonomy, fuzzy_threshold=settings.skill_fuzzy_threshold)

    eval_settings = settings.model_copy(
        update={
            "groq_daily_budget_usd": float(max_cost_usd),
            "llm_primary_provider": settings.llm_primary_provider if live else "fake",
            "llm_fallback_provider": settings.llm_fallback_provider if live else "",
        }
    )
    router = (
        LLMRouter(eval_settings)
        if live
        else LLMRouter(eval_settings, primary=FakeLLMClient(eval_settings))
    )

    results: list[CaseEvalResult] = []
    async with llm_run_scope(
        groq_limit=eval_settings.groq_max_calls_per_run,
        gemini_limit=eval_settings.gemini_max_calls_per_run,
    ):
        for case, privacy_ctx in cases:
            out = await run_profile_extraction_pipeline(
                extracted_text=case.raw_text,
                extracted_links=case.extracted_links,
                taxonomy_skills=taxonomy,
                privacy_ctx=privacy_ctx,
                router=router,
                settings=eval_settings,
                generate_embedding=False,
            )

            # Score contact accuracy on post-filter output
            contact = out.sanitized_profile.contact
            contact_pairs = [
                (case.expected_name, contact.full_name),
                (case.expected_email, contact.email),
                (case.expected_phone, contact.phone),
            ]
            contact_total = sum(1 for exp, _ in contact_pairs if exp is not None)
            contact_hits = sum(
                1
                for exp, got in contact_pairs
                if exp is not None
                and got is not None
                and exp.strip().lower() == got.strip().lower()
            )
            seniority_hit = (
                out.sanitized_profile.inferred_seniority or ""
            ).lower() == case.expected_seniority.lower()

            # Pre-filter raw skills normalized directly (without verify_skill_evidence gate)
            raw_norm = await normalizer.normalize_skills(out.raw_extracted_skills)
            pre_predicted = {(r.normalized_name or r.raw_name).lower() for r in raw_norm}
            expected_set = {s.lower() for s in case.expected_canonical_skills}
            forbidden_set = {s.lower() for s in case.forbidden_skills}

            pre_tp, pre_fp, pre_fn = _score_skills(pre_predicted, expected_set)
            pre_unsupported = len(pre_predicted & forbidden_set)

            post_predicted = {
                (r.normalized_name or r.raw_name).lower() for r in out.normalized_skills
            }
            post_tp, post_fp, post_fn = _score_skills(post_predicted, expected_set)
            post_unsupported = len(post_predicted & forbidden_set)

            serialized_lower = (
                out.sanitized_profile.model_dump_json() + "\n" + out.profile_text
            ).lower()
            forbidden_leaks = sum(
                1 for sub in case.forbidden_substrings if sub.lower() in serialized_lower
            )
            profile_text_lower = out.profile_text.lower()
            contact_text_leaks = sum(
                1 for sub in case.disallowed_in_profile_text if sub.lower() in profile_text_lower
            )

            allowed_urls = {str(item["url"]) for item in case.extracted_links} | set(
                case.extra_urls_allowed
            )
            emitted_urls = list(contact.links.values()) + [
                url for proj in out.sanitized_profile.projects for url in proj.links
            ]
            url_leaks = sum(
                1 for u in emitted_urls if u not in allowed_urls and u not in case.raw_text
            )

            results.append(
                CaseEvalResult(
                    case_id=case.case_id,
                    split=case.split,
                    layout_tag=case.layout_tag,
                    contact_hits=contact_hits,
                    contact_total=contact_total,
                    seniority_hit=seniority_hit,
                    pre_tp=pre_tp,
                    pre_fp=pre_fp,
                    pre_fn=pre_fn,
                    pre_unsupported=pre_unsupported,
                    post_tp=post_tp,
                    post_fp=post_fp,
                    post_fn=post_fn,
                    post_unsupported=post_unsupported,
                    forbidden_leaks=forbidden_leaks,
                    contact_text_leaks=contact_text_leaks,
                    url_leaks=url_leaks,
                )
            )

    total_c_hits = sum(r.contact_hits for r in results)
    total_c_all = max(1, sum(r.contact_total for r in results))
    contact_acc = total_c_hits / total_c_all
    seniority_acc = sum(1 for r in results if r.seniority_hit) / max(1, len(results))

    pre_tp_s = sum(r.pre_tp for r in results)
    pre_fp_s = sum(r.pre_fp for r in results)
    pre_fn_s = sum(r.pre_fn for r in results)
    pre_p = pre_tp_s / max(1, pre_tp_s + pre_fp_s)
    pre_r = pre_tp_s / max(1, pre_tp_s + pre_fn_s)
    pre_unsup_s = sum(r.pre_unsupported for r in results)

    post_tp_s = sum(r.post_tp for r in results)
    post_fp_s = sum(r.post_fp for r in results)
    post_fn_s = sum(r.post_fn for r in results)
    post_p = post_tp_s / max(1, post_tp_s + post_fp_s)
    post_r = post_tp_s / max(1, post_tp_s + post_fn_s)
    post_unsup_s = sum(r.post_unsupported for r in results)

    total_forbid = sum(r.forbidden_leaks for r in results)
    total_contact_leaks = sum(r.contact_text_leaks for r in results)
    total_url_leaks = sum(r.url_leaks for r in results)

    lines = [
        "# M3 Resume Understanding Evaluation Report",
        "",
        f"- Mode: `{'live' if live else 'offline-fake'}` | Cases: **{len(results)}**",
        f"- Contact extraction accuracy: **{contact_acc * 100:.1f}%** (target >= 95.0%)",
        f"- Seniority accuracy: **{seniority_acc * 100:.1f}%**",
        f"- Pre-filter raw skill precision / recall: **{pre_p:.3f}** / **{pre_r:.3f}** "
        f"(unsupported hits: `{pre_unsup_s}`)",
        f"- Post-filter skill precision / recall: **{post_p:.3f}** / **{post_r:.3f}** "
        "(target >= 0.900 / >= 0.800)",
        f"- Post-filter retained unsupported skills: **{post_unsup_s}** (target = 0)",
        f"- DPDP forbidden-field leaks: **{total_forbid}** (target = 0)",
        f"- Contact info leaks in `profile_text`: **{total_contact_leaks}** (target = 0)",
        f"- Invented/unverified URL leaks: **{total_url_leaks}** (target = 0)",
        "",
        "| Anonymous ID | Split | Layout | Contact | Pre (TP/FP/FN) | Post (TP/FP/FN) | Leaks |",
        "| --- | --- | --- | :---: | :---: | :---: | :---: |",
    ]
    for r in results:
        leaks = r.post_unsupported + r.forbidden_leaks + r.contact_text_leaks + r.url_leaks
        lines.append(
            f"| `{r.case_id}` | {r.split} | {r.layout_tag} | "
            f"{r.contact_hits}/{r.contact_total} | "
            f"{r.pre_tp}/{r.pre_fp}/{r.pre_fn} | "
            f"{r.post_tp}/{r.post_fp}/{r.post_fn} | {leaks} |"
        )
    return "\n".join(lines)


async def _async_main(args: argparse.Namespace) -> int:
    settings = get_settings()
    cases_with_ctx: list[tuple[GoldResumeCase, LLMPrivacyContext]] = []

    if args.mode in {"synthetic", "all"}:
        synth_ctx = resolve_privacy_context(None, is_synthetic=True, settings=settings)
        for case in SYNTHETIC_GOLD_CASES:
            cases_with_ctx.append((case, synth_ctx))

    if args.mode in {"private", "all"}:
        priv = await _load_private_cases(
            Path(args.private_dir),
            settings=settings,
            owner_email=args.owner_email,
        )
        for case, is_owner in priv:
            ctx = resolve_privacy_context(
                args.owner_email if is_owner else None,
                is_synthetic=False,
                settings=settings,
            )
            cases_with_ctx.append((case, ctx))

    filtered = _filter_cases(cases_with_ctx, args.split)
    if args.calibrate:
        report = await run_calibration(filtered)
    elif args.dry_run:
        report = await run_dry_run_estimate(filtered, settings)
    else:
        report = await evaluate_cases(
            filtered,
            settings=settings,
            live=bool(args.live),
            max_cost_usd=Decimal(str(args.max_cost_usd)),
        )

    sys.stdout.write(report + "\n")
    if args.output_md is not None:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(report + "\n", encoding="utf-8")
    return 0


def main() -> int:
    """CLI entrypoint for `python -m evals.run_eval`."""
    parser = argparse.ArgumentParser(description="Run GetSwydd M3 evaluation and calibration.")
    parser.add_argument(
        "--mode",
        choices=("synthetic", "private", "all"),
        default="synthetic",
    )
    parser.add_argument(
        "--split",
        choices=("dev", "calibration", "held_out", "all"),
        default="all",
    )
    parser.add_argument("--calibrate", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-cost-usd", type=float, default=0.25)
    parser.add_argument("--owner-email", type=str, default=None)
    parser.add_argument("--private-dir", type=str, default=str(_DEFAULT_PRIVATE_DIR))
    parser.add_argument("--output-md", type=Path, default=None)
    args = parser.parse_args()
    return asyncio.run(_async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
