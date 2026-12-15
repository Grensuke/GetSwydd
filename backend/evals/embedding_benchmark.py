"""Read-only P2-M4a dev DB benchmark & Hero top-match spot check (zero Postgres writes)."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import math
import os
import statistics
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.core.loop import selector_loop_factory
from app.db.models.job import Job, JobSource
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.user import User
from app.db.repositories.job_scope import visible_jobs_filter
from app.db.session import get_engine, get_session_factory
from app.jobs.embedder import build_job_embedding_text
from app.llm.base import LLMCallContext
from app.llm.local_embedder import (
    PINNED_LOCAL_EMBEDDING_MODELS,
    LocalEmbeddingClient,
    get_pinned_model_dir,
)
from app.llm.privacy import LLMPrivacyContext
from app.matching.filters import (
    dedupe_scored_candidates,
    evaluate_job_filters,
)
from app.matching.scoring import CandidateScoreBreakdown, score_candidate_job
from sqlalchemy import select


@dataclass(frozen=True, slots=True)
class ModelRunStats:
    """Measured local ONNX performance and score summary for one candidate model."""

    model_name: str
    dimension: int
    license_id: str
    disk_mb: float
    init_ms: float
    encode_passing_ms: float
    encode_ms_per_job: float
    projected_795_jobs_s: float
    rss_before_mb: float
    rss_after_mb: float
    rss_delta_mb: float
    cos_min: float
    cos_mean: float
    cos_max: float


def _dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return round(total / (1024 * 1024), 2)


def _rank_spearman(order_a: list[UUID], order_b: list[UUID]) -> float:
    common = [jid for jid in order_a if jid in set(order_b)]
    n = len(common)
    if n < 2:
        return 1.0 if n == 1 else 0.0
    rank_a = {jid: idx + 1 for idx, jid in enumerate(common)}
    rank_b_all = {jid: idx + 1 for idx, jid in enumerate(order_b)}
    ordered_b = [jid for jid in order_b if jid in rank_a]
    rank_b = {jid: idx + 1 for idx, jid in enumerate(ordered_b)}
    d2_sum = sum((rank_a[jid] - rank_b[jid]) ** 2 for jid in common)
    _ = rank_b_all
    rho = 1.0 - (6.0 * d2_sum) / (n * (n * n - 1))
    return round(rho, 4)


def _kendall_tau(order_a: list[UUID], order_b: list[UUID]) -> float:
    common = [jid for jid in order_a if jid in set(order_b)]
    n = len(common)
    if n < 2:
        return 1.0 if n == 1 else 0.0
    pos_b = {jid: idx for idx, jid in enumerate(order_b) if jid in set(common)}
    concordant = 0
    discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            bi = pos_b[common[i]]
            bj = pos_b[common[j]]
            if bi < bj:
                concordant += 1
            elif bi > bj:
                discordant += 1
    denom = concordant + discordant
    return round((concordant - discordant) / denom, 4) if denom else 0.0


def _overlap_at_k(order_a: list[UUID], order_b: list[UUID], k: int) -> tuple[int, int, float]:
    top_a = set(order_a[:k])
    top_b = set(order_b[:k])
    denom = max(1, min(k, len(order_a), len(order_b)))
    hits = len(top_a & top_b)
    return hits, denom, round(hits / denom * 100.0, 1)


def _get_process_rss_mb() -> float:
    """Measure current process resident set size (RSS) in MiB using stdlib only."""
    if os.name == "nt":

        class _ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.K32GetProcessMemoryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(_ProcessMemoryCounters),
            ctypes.c_ulong,
        ]
        k32.K32GetProcessMemoryInfo.restype = ctypes.c_int
        handle = k32.GetCurrentProcess()
        ok = k32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        if ok:
            return round(float(counters.WorkingSetSize) / (1024.0 * 1024.0), 1)
        return 0.0
    return 0.0


async def run_dev_benchmark(
    *,
    user_id_override: UUID | None = None,
    semantic_floor: float = 0.35,
    semantic_ceil: float = 0.85,
) -> None:
    """Run read-only dev benchmark comparing BGE-small and Nomic-Q without DB mutation."""
    settings = get_settings()
    engine = get_engine()
    today_ist = datetime.now(ZoneInfo(settings.default_timezone)).date()

    try:
        async with get_session_factory()() as db:
            if user_id_override is not None:
                prof_row = (
                    await db.execute(
                        select(Profile, User)
                        .join(User, User.id == Profile.user_id)
                        .where(Profile.user_id == user_id_override, Profile.is_active.is_(True))
                    )
                ).first()
            else:
                prof_row = (
                    await db.execute(
                        select(Profile, User)
                        .join(User, User.id == Profile.user_id)
                        .where(
                            Profile.is_active.is_(True),
                            Profile.confirmed_by_user.is_(True),
                            ~User.email.like("%@example.%"),
                        )
                        .order_by(Profile.updated_at.desc())
                    )
                ).first()

            if prof_row is None:
                raise RuntimeError("No active non-test confirmed profile found in dev DB.")
            profile, user = prof_row[0], prof_row[1]

            pref = (
                await db.execute(select(Preference).where(Preference.user_id == user.id))
            ).scalar_one_or_none()
            skills = list(
                (
                    await db.execute(
                        select(ProfileSkill).where(ProfileSkill.profile_id == profile.id)
                    )
                )
                .scalars()
                .all()
            )
            skill_names = [
                (s.normalized_name or s.raw_name or "").strip()
                for s in skills
                if (s.normalized_name or s.raw_name)
            ]

            raw_jobs = (
                await db.execute(
                    select(Job, JobSource.name)
                    .join(JobSource, JobSource.id == Job.source_id)
                    .where(Job.is_active.is_(True), visible_jobs_filter(user.id))
                    .order_by(Job.posted_at.desc().nulls_last(), Job.first_seen_at.desc())
                )
            ).all()

        all_jobs = [row[0] for row in raw_jobs]
        source_by_id = {row[0].id: str(row[1]) for row in raw_jobs}

        # 1. Analyze the 276 unembedded jobs + filter decisions for Hero's profile
        unembedded_jobs = [j for j in all_jobs if j.embedding is None]
        embedded_jobs = [j for j in all_jobs if j.embedding is not None]
        unemb_filter_reasons: Counter[str] = Counter()
        passing_embedded: list[Any] = []
        passing_unembedded: list[Any] = []

        for j in all_jobs:
            dec = evaluate_job_filters(
                j,
                profile_json=profile.profile_json or {},
                preference=pref,
                today_ist=today_ist,
            )
            if j.embedding is None:
                unemb_filter_reasons[
                    "PASSED_FILTER" if dec.passed else (dec.rejection_reason or "unknown")
                ] += 1
                if dec.passed:
                    passing_unembedded.append((j, dec))
            elif dec.passed:
                passing_embedded.append((j, dec))

        passing_all = passing_embedded + passing_unembedded

        print("=== DEV CATALOG & 276 UNEMBEDDED JOBS IMPACT ===")
        print(
            f"active_jobs={len(all_jobs)} | gemini_embedded={len(embedded_jobs)} | "
            f"unembedded={len(unembedded_jobs)}"
        )
        print(
            f"hero_profile_id={profile.id} | "
            f"had_profile_embedding={profile.embedding is not None} | "
            f"passing_embedded={len(passing_embedded)} | "
            f"passing_unembedded={len(passing_unembedded)}"
        )
        print(f"unembedded_filter_reasons={dict(unemb_filter_reasons)}")

        # 2. Compute Hero baseline (deterministic skill-only because profile.embedding is None)
        grad_year = (pref.graduation_year if pref is not None else None) or (
            profile.profile_json or {}
        ).get("graduation_year")
        if not isinstance(grad_year, int):
            grad_year = None

        baseline_triples: list[tuple[Job, Any, CandidateScoreBreakdown]] = []
        for j, dec in passing_all:
            bd = score_candidate_job(
                job=j,
                profile_skills=skills,
                profile_skill_names=skill_names,
                profile_embedding=None,
                preference=pref,
                experience=dec.experience,
                settings=settings,
                today_ist=today_ist,
                hybrid_mode=False,
                graduation_year=grad_year,
            )
            baseline_triples.append((j, dec, bd))

        baseline_deduped = dedupe_scored_candidates(baseline_triples, status_map={})
        baseline_sorted = sorted(baseline_deduped, key=lambda x: x[2].candidate_score, reverse=True)
        baseline_by_id = {t[0].id: t[2] for t in baseline_sorted}
        baseline_order = [t[0].id for t in baseline_sorted]

        # 3. Benchmark both local models offline on passing jobs (and 100-job throughput sample)
        local_results: dict[str, list[tuple[Job, Any, CandidateScoreBreakdown]]] = {}
        local_by_id: dict[str, dict[UUID, CandidateScoreBreakdown]] = {}
        model_stats: list[ModelRunStats] = []
        passing_jobs = [t[0] for t in baseline_sorted]
        bench_jobs = all_jobs[:100]

        for model_name, spec in PINNED_LOCAL_EMBEDDING_MODELS.items():
            offline_settings = settings.model_copy(
                update={
                    "embedding_provider": "local",
                    "local_embedding_model": model_name,
                    "local_embedding_revision": spec.default_revision,
                    "local_embedding_local_files_only": True,
                }
            )
            client = LocalEmbeddingClient(offline_settings, model_name=model_name)
            rss_before = _get_process_rss_mb()
            t0 = time.monotonic()
            client.warmup_sync()
            init_ms = round((time.monotonic() - t0) * 1000.0, 1)
            rss_after = _get_process_rss_mb()

            ctx = LLMCallContext(
                purpose="benchmark_embed",
                prompt_version="embedding_v1",
                privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=True),
                max_output_tokens=0,
                estimated_reasoning_tokens=0,
            )
            prof_res = await client.embed(
                texts=[profile.profile_text], ctx=ctx, task_type="RETRIEVAL_QUERY"
            )
            prof_vec = prof_res.vectors[0]

            passing_texts = [
                build_job_embedding_text(j, max_chars=spec.recommended_max_chars)
                for j in passing_jobs
            ]
            t1 = time.monotonic()
            job_res = await client.embed(
                texts=passing_texts, ctx=ctx, task_type="RETRIEVAL_DOCUMENT"
            )
            encode_passing_ms = round((time.monotonic() - t1) * 1000.0, 1)

            bench_texts = [
                build_job_embedding_text(j, max_chars=spec.recommended_max_chars)
                for j in bench_jobs
            ]
            t2 = time.monotonic()
            await client.embed(texts=bench_texts, ctx=ctx, task_type="RETRIEVAL_DOCUMENT")
            bench_ms = (time.monotonic() - t2) * 1000.0
            ms_per_job = round(bench_ms / max(1, len(bench_texts)), 2)

            tuned_settings = settings.model_copy(
                update={
                    "match_semantic_floor": semantic_floor,
                    "match_semantic_ceil": semantic_ceil,
                }
            )
            vec_by_id = {j.id: vec for j, vec in zip(passing_jobs, job_res.vectors, strict=True)}
            scored_list: list[tuple[Job, Any, CandidateScoreBreakdown]] = []
            raw_cosines: list[float] = []
            for j, dec, _ in baseline_sorted:
                j_copy = Job(
                    id=j.id,
                    source_id=j.source_id,
                    external_id=j.external_id,
                    canonical_key=j.canonical_key,
                    title=j.title,
                    company=j.company,
                    location=j.location,
                    location_raw=j.location_raw,
                    country=j.country,
                    is_remote=j.is_remote,
                    opportunity_type=j.opportunity_type,
                    description_text=j.description_text,
                    description_truncated=j.description_truncated,
                    apply_url=j.apply_url,
                    source_attribution=j.source_attribution,
                    origin=j.origin,
                    source_label=j.source_label,
                    posted_at=j.posted_at,
                    deadline=j.deadline,
                    deadline_source=j.deadline_source,
                    deadline_confidence=j.deadline_confidence,
                    stipend_min=j.stipend_min,
                    stipend_max=j.stipend_max,
                    salary_min=j.salary_min,
                    salary_max=j.salary_max,
                    currency=j.currency,
                    compensation_period=j.compensation_period,
                    is_estimated=j.is_estimated,
                    required_skills=j.required_skills,
                    preferred_skills=j.preferred_skills,
                    eligibility_json=j.eligibility_json,
                    embedding=vec_by_id[j.id],
                    is_active=j.is_active,
                )
                dot = max(
                    -1.0,
                    min(1.0, sum(a * b for a, b in zip(prof_vec, vec_by_id[j.id], strict=True))),
                )
                raw_cosines.append(dot)
                bd = score_candidate_job(
                    job=j_copy,
                    profile_skills=skills,
                    profile_skill_names=skill_names,
                    profile_embedding=prof_vec,
                    preference=pref,
                    experience=dec.experience,
                    settings=tuned_settings,
                    today_ist=today_ist,
                    hybrid_mode=True,
                    graduation_year=grad_year,
                )
                scored_list.append((j_copy, dec, bd))

            scored_sorted = sorted(scored_list, key=lambda x: x[2].candidate_score, reverse=True)
            local_results[model_name] = scored_sorted
            local_by_id[model_name] = {t[0].id: t[2] for t in scored_sorted}
            model_dir = get_pinned_model_dir(
                cache_dir=settings.local_embedding_cache_dir,
                model_name=model_name,
                revision=spec.default_revision,
            )
            model_stats.append(
                ModelRunStats(
                    model_name=model_name,
                    dimension=spec.dimension,
                    license_id=spec.license_id,
                    disk_mb=_dir_size_mb(model_dir),
                    init_ms=init_ms,
                    encode_passing_ms=encode_passing_ms,
                    encode_ms_per_job=ms_per_job,
                    projected_795_jobs_s=round(ms_per_job * len(all_jobs) / 1000.0, 2),
                    rss_before_mb=rss_before,
                    rss_after_mb=rss_after,
                    rss_delta_mb=round(max(0.0, rss_after - rss_before), 1),
                    cos_min=round(min(raw_cosines), 4) if raw_cosines else 0.0,
                    cos_mean=round(statistics.mean(raw_cosines), 4) if raw_cosines else 0.0,
                    cos_max=round(max(raw_cosines), 4) if raw_cosines else 0.0,
                )
            )
            del client

        print("\n=== MODEL PERFORMANCE & RESOURCE COMPARISON (OFFLINE WINDOWS CPU) ===")
        for st in model_stats:
            print(st)

        bge_order = [t[0].id for t in local_results["BAAI/bge-small-en-v1.5"]]
        nomic_order = [t[0].id for t in local_results["nomic-ai/nomic-embed-text-v1.5-Q"]]

        print("\n=== HERO PROFILE ORDERING CORRELATION ===")
        for label, o1, o2 in (
            ("Baseline(skill-only) vs BGE-small", baseline_order, bge_order),
            ("Baseline(skill-only) vs Nomic-Q", baseline_order, nomic_order),
            ("BGE-small vs Nomic-Q", bge_order, nomic_order),
        ):
            ov10 = _overlap_at_k(o1, o2, 10)
            ov15 = _overlap_at_k(o1, o2, 15)
            print(
                f"{label}: spearman={_rank_spearman(o1, o2)} kendall={_kendall_tau(o1, o2)} "
                f"top10={ov10[0]}/{ov10[1]} ({ov10[2]}%) top15={ov15[0]}/{ov15[1]} ({ov15[2]}%)"
            )

        nomic_rank_map = {jid: i + 1 for i, jid in enumerate(nomic_order)}
        base_rank_map = {jid: i + 1 for i, jid in enumerate(baseline_order)}

        print(
            "\n=== HERO TOP-15 MANUAL SPOT CHECK (ORDERED BY BGE-SMALL HYBRID CANDIDATE SCORE) ==="
        )
        for idx, (job, _dec, bd_bge) in enumerate(
            local_results["BAAI/bge-small-en-v1.5"][:15], start=1
        ):
            bd_base = baseline_by_id[job.id]
            bd_nom = local_by_id["nomic-ai/nomic-embed-text-v1.5-Q"][job.id]
            b_rank = base_rank_map[job.id]
            n_rank = nomic_rank_map[job.id]
            print(
                f"#{idx:02d} (base=#{b_rank:02d}, nomic=#{n_rank:02d}) "
                f"| {job.title} @ {job.company} [{source_by_id[job.id]} | origin={job.origin}] "
                f"| skill={bd_base.skill_overlap_score} "
                f"| base={bd_base.candidate_score} "
                f"| bge={bd_bge.candidate_score} (sem={bd_bge.semantic_score}) "
                f"| nomic={bd_nom.candidate_score} (sem={bd_nom.semantic_score}) "
                f"| matched={bd_bge.matched_skills[:5]}"
            )

        _ = math.isfinite(1.0)
    finally:
        await engine.dispose()


def main() -> None:
    """CLI entrypoint for read-only local embedding benchmark."""
    parser = argparse.ArgumentParser(description="Read-only dev benchmark for P2-M4a embeddings.")
    parser.add_argument("--user-id", type=UUID, default=None)
    parser.add_argument("--semantic-floor", type=float, default=0.35)
    parser.add_argument("--semantic-ceil", type=float, default=0.85)
    args = parser.parse_args()
    asyncio.run(
        run_dev_benchmark(
            user_id_override=args.user_id,
            semantic_floor=args.semantic_floor,
            semantic_ceil=args.semantic_ceil,
        ),
        loop_factory=selector_loop_factory,
    )


if __name__ == "__main__":
    main()
