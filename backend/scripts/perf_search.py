"""20-concurrent-user load benchmark for HW-R1 natural-language search (target: p95 < 3s)."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import statistics
import time
import uuid
from datetime import UTC, datetime

import httpx
from app.core.config import get_settings
from app.core.loop import selector_loop_factory
from app.core.security import ACCESS_COOKIE_NAME, create_access_token, hash_password
from app.db.models.job import Job
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import get_engine, get_session_factory
from sqlalchemy import select, text

_PERF_QUERIES: tuple[str, ...] = (
    "Python internships in Bengaluru",
    "React full-time jobs in Hyderabad paying 6 LPA",
    "Remote FastAPI and Docker internships above 15k",
)


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = max(0, min(len(sorted_vals) - 1, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return sorted_vals[idx]


async def _seed_bench_users(count: int) -> list[uuid.UUID]:
    sf = get_session_factory()
    now = datetime.now(UTC)
    run_tag = uuid.uuid4().hex[:8]
    created_ids: list[uuid.UUID] = []
    async with sf() as db, db.begin():
        sample_vec = (
            await db.execute(
                select(Job.embedding)
                .where(Job.is_active.is_(True), Job.embedding.is_not(None))
                .limit(1)
            )
        ).scalar_one_or_none()
        if isinstance(sample_vec, str):
            vec: list[float] = [float(x) for x in json.loads(sample_vec)]
        elif sample_vec is not None:
            vec = [float(x) for x in sample_vec]
        else:
            vec = [0.05] + [0.0] * 383
        pwd_hash = hash_password("PerfPass!2026")

        for idx in range(count):
            uid = uuid.uuid4()
            email = f"r1.perf.{run_tag}.{idx}@example.edu"
            db.add(
                User(
                    id=uid,
                    email=email,
                    password_hash=pwd_hash,
                    full_name=f"Perf Student {idx}",
                    timezone="Asia/Kolkata",
                    email_verified=True,
                    is_active=True,
                    consent_version="2026-12-15-v3",
                    consent_at=now,
                    notification_baseline_at=now,
                )
            )
            await db.flush()
            res_id = uuid.uuid4()
            db.add(
                Resume(
                    id=res_id,
                    user_id=uid,
                    original_filename="bench.pdf",
                    mime_type="application/pdf",
                    size_bytes=1024,
                    file_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
                    storage_key=f"perf/{res_id}.pdf",
                    status="confirmed",
                    is_active=True,
                )
            )
            await db.flush()
            prof_id = uuid.uuid4()
            db.add(
                Profile(
                    id=prof_id,
                    user_id=uid,
                    resume_id=res_id,
                    version_number=1,
                    generation_key=f"perf-{uuid.uuid4().hex[:10]}",
                    is_active=True,
                    confirmed_by_user=True,
                    confirmed_at=now,
                    profile_json={
                        "target_roles_suggested": ["Backend Engineer"],
                        "graduation_year": 2027,
                    },
                    profile_text="Python FastAPI PostgreSQL React Docker",
                    embedding=vec,
                    embedding_model="BAAI/bge-small-en-v1.5",
                    embedding_dim=384,
                )
            )
            await db.flush()
            for sk in ("Python", "FastAPI", "PostgreSQL", "React", "Docker"):
                db.add(
                    ProfileSkill(
                        id=uuid.uuid4(),
                        profile_id=prof_id,
                        raw_name=sk,
                        normalized_name=sk,
                        category="language",
                        evidence=f"Perf project with {sk}.",
                        confidence=0.95,
                        source="explicit",
                    )
                )
            db.add(
                Preference(
                    id=uuid.uuid4(),
                    user_id=uid,
                    opportunity_types=["internship", "job"],
                    desired_roles=["Backend Engineer"],
                    locations=["Bengaluru"],
                    remote_ok=True,
                    min_stipend_inr=15000,
                    min_salary_inr=600000,
                    graduation_year=2027,
                    notification_channels=["inapp"],
                )
            )
            created_ids.append(uid)
    return created_ids


async def _cleanup_bench_users(user_ids: list[uuid.UUID]) -> None:
    if not user_ids:
        return
    sf = get_session_factory()
    async with sf() as db, db.begin():
        await db.execute(text("DELETE FROM users WHERE id = ANY(:uids)"), {"uids": user_ids})


async def run_benchmark(*, base_url: str, concurrency: int, rounds: int) -> int:
    """Execute concurrent search benchmark with distinct synthetic users and report p50/p95."""
    settings = get_settings()
    user_ids = await _seed_bench_users(concurrency)
    parse_latencies: list[float] = []
    search_latencies: list[float] = []
    pool_sizes: list[int] = []
    errors = 0

    try:
        headers = {"X-Requested-With": "GetSwydd"}

        async def _worker(worker_idx: int, uid: uuid.UUID) -> None:
            nonlocal errors
            tok = create_access_token(uid, email_verified=True, settings=settings)
            cookies = {ACCESS_COOKIE_NAME: tok}
            async with httpx.AsyncClient(
                base_url=base_url, cookies=cookies, timeout=15.0
            ) as client:
                for r in range(rounds):
                    query = _PERF_QUERIES[(worker_idx + r) % len(_PERF_QUERIES)]
                    t0 = time.perf_counter()
                    p_res = await client.post(
                        "/api/v1/search/parse",
                        json={"query": query},
                        headers=headers,
                    )
                    t1 = time.perf_counter()
                    if p_res.status_code != 200:
                        errors += 1
                        continue
                    parse_latencies.append((t1 - t0) * 1000.0)
                    parsed = p_res.json()

                    t2 = time.perf_counter()
                    s_res = await client.post(
                        "/api/v1/search",
                        json={"query_text": query, "filters": parsed["filters"], "limit": 20},
                        headers=headers,
                    )
                    t3 = time.perf_counter()
                    if s_res.status_code != 200:
                        errors += 1
                        continue
                    search_latencies.append((t3 - t2) * 1000.0)
                    pool_sizes.append(int(s_res.json()["active_job_pool_size"]))

        await asyncio.gather(*(_worker(i, uid) for i, uid in enumerate(user_ids)))
    finally:
        await _cleanup_bench_users(user_ids)
        await get_engine().dispose()

    parse_sorted = sorted(parse_latencies)
    search_sorted = sorted(search_latencies)
    p50_parse = statistics.median(parse_sorted) if parse_sorted else 0.0
    p95_parse = _percentile(parse_sorted, 95)
    p50_search = statistics.median(search_sorted) if search_sorted else 0.0
    p95_search = _percentile(search_sorted, 95)
    pool = max(pool_sizes) if pool_sizes else 0

    print(
        f"Perf R1 ({concurrency} concurrent users x {rounds} rounds): "
        f"active_pool={pool} errors={errors} "
        f"parse_p50={p50_parse:.1f}ms parse_p95={p95_parse:.1f}ms "
        f"search_p50={p50_search:.1f}ms search_p95={p95_search:.1f}ms"
    )
    return 0 if (errors == 0 and pool >= 500 and p95_search < 3000.0) else 1


def main() -> None:
    """CLI entrypoint for python -m scripts.perf_search."""
    settings = get_settings()
    cli = argparse.ArgumentParser(
        description="Benchmark HW-R1 NL search under 20 concurrent users."
    )
    cli.add_argument("--base-url", default=settings.api_public_url)
    cli.add_argument("--concurrency", type=int, default=20)
    cli.add_argument("--rounds", type=int, default=3)
    args = cli.parse_args()
    code = asyncio.run(
        run_benchmark(base_url=args.base_url, concurrency=args.concurrency, rounds=args.rounds),
        loop_factory=selector_loop_factory,
    )
    raise SystemExit(code)


if __name__ == "__main__":
    main()
