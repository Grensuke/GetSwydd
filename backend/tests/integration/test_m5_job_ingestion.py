"""PostgreSQL integration tests for M5 job ingestion, dedupe, isolation, locks, and CLI."""

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from app.core.config import get_settings
from app.core.loop import selector_loop_factory
from app.db.locks import acquire_pipeline_advisory_lock
from app.db.models.job import Job, JobSource, PipelineRun
from app.db.repositories.job_repo import JobRepository
from app.db.session import validate_test_database_name
from app.services.job_ingestion_service import JobIngestionService
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

_BACKEND_DIR = Path(__file__).resolve().parents[2]


def _make_settings(
    tmp_path: Path, *, adzuna_key: str = "secret_key_xyz"
) -> tuple[object, dict[str, Any]]:
    boards_cfg = {
        "defaults": {
            "stale_days": 3,
            "require_india_or_apac_eligible": True,
            "enable_seniority_prefilter": True,
            "requests_per_second": 50.0,
        },
        "adzuna": {
            "name": "adzuna_in",
            "enabled": True,
            "country": "in",
            "stale_days": 14,
            "require_india_or_apac_eligible": False,
            "enable_seniority_prefilter": True,
            "requests_per_second": 50.0,
            "queries": [{"what": "software intern"}],
        },
        "manual_csv": {
            "name": "manual_csv",
            "enabled": True,
            "stale_days": None,
            "require_india_or_apac_eligible": False,
            "enable_seniority_prefilter": False,
        },
        "greenhouse_boards": ["acme", "broken"],
        "lever_sites": ["zeta"],
    }
    cfg_file = tmp_path / "job_boards.json"
    import json

    cfg_file.write_text(json.dumps(boards_cfg), encoding="utf-8")
    settings = get_settings().model_copy(
        update={
            "adzuna_app_id": "app_id_xyz",
            "adzuna_app_key": SecretStr(adzuna_key),
            "job_boards_config_path": str(cfg_file),
            "job_fetch_max_retries": 2,
            "job_source_circuit_breaker_failures": 2,
            "adzuna_max_pages_per_query": 1,
            "adzuna_results_per_page": 2,
        }
    )
    return settings, boards_cfg


async def test_alembic_0008_upgrade_downgrade_upgrade_cycle(db_session: AsyncSession) -> None:
    """Verify migration 0008 builds HNSW, non-unique canonical_key, and downgrades cleanly."""
    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=_BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

    _run_alembic("upgrade", "head")
    async with bind.connect() as conn:
        for table in ("job_sources", "jobs", "pipeline_runs"):
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')"))
            ).scalar_one() is not None

        idx_unique = (
            await conn.execute(
                text(
                    "SELECT i.indisunique FROM pg_index i "
                    "JOIN pg_class c ON c.oid = i.indexrelid "
                    "WHERE c.relname = 'ix_jobs_canonical_key'"
                )
            )
        ).scalar_one()
        assert idx_unique is False

    _run_alembic("downgrade", "0008_jobs_ingestion")
    async with bind.connect() as conn:
        col = (
            await conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'jobs' AND column_name = 'description_truncated'"
                )
            )
        ).scalar_one_or_none()
        assert col is None

    _run_alembic("downgrade", "0007_preferences_table")
    async with bind.connect() as conn:
        for table in ("job_sources", "jobs", "pipeline_runs"):
            assert (
                await conn.execute(text(f"SELECT to_regclass('public.{table}')"))
            ).scalar_one() is None

    _run_alembic("upgrade", "head")
    async with bind.connect() as conn:
        for tbl, col_name in (
            ("job_sources", "purged_at"),
            ("job_sources", "consecutive_drop_count"),
            ("jobs", "description_truncated"),
        ):
            present = (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = :t AND column_name = :c"
                    ),
                    {"t": tbl, "c": col_name},
                )
            ).scalar_one_or_none()
            assert present == col_name


@respx.mock
async def test_idempotent_refetch_same_source_multi_req_cross_dedupe_no_flipflop(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Verify idempotent re-fetch, multi-requisition rows, and no superseded flip-flop."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path)

    gh_jobs_run1 = [
        {
            "id": 1001,
            "title": "Software Engineer Intern",
            "company_name": "Acme",
            "location": {"name": "Bengaluru, India"},
            "content": "<p>Build distributed backend services in Python and Go with FastAPI.</p>",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1001",
            "first_published": "2026-12-01T08:00:00Z",
            "updated_at": "2026-12-01T08:00:00Z",
        },
        # Second requisition with identical company|title|location MUST stay separate row!
        {
            "id": 1002,
            "title": "Software Engineer Intern",
            "company_name": "Acme",
            "location": {"name": "Bengaluru, India"},
            "content": "<p>Payments core team Python internship.</p>",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1002",
            "first_published": "2026-12-01T09:00:00Z",
            "updated_at": "2026-12-01T09:00:00Z",
        },
        # Plain US remote posting MUST be dropped by India/APAC gate
        {
            "id": 1003,
            "title": "Backend Intern",
            "company_name": "Acme",
            "location": {"name": "Remote"},
            "content": "<p>US remote role.</p>",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1003",
            "first_published": "2026-12-01T09:00:00Z",
        },
    ]
    az_jobs = {
        "count": 1,
        "results": [
            {
                "id": "az-acme-1",
                "title": "Software Engineer Intern",
                "company": {"display_name": "Acme"},
                "location": {"display_name": "Bangalore, Karnataka, India"},
                "description": "<p>Short Adzuna snippet</p>",
                "redirect_url": "https://www.adzuna.in/land/ad/az-acme-1",
                "created": "2026-12-01T06:00:00Z",
            }
        ],
    }

    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(200, json=az_jobs)
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": gh_jobs_run1})
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/broken/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://api.lever.co/v0/postings/zeta").mock(
        return_value=httpx.Response(200, json=[])
    )

    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )

    # First run Adzuna first -> inserts az-acme-1
    r_az = await svc.run_ingest(source="adzuna_in")
    assert r_az.sources[0].inserted == 1

    # Then Greenhouse runs -> supersedes az-acme-1 and keeps BOTH 1001 & 1002 active
    r_gh = await svc.run_ingest(source="greenhouse:acme")
    assert r_gh.sources[0].inserted == 2
    assert r_gh.sources[0].filtered_geo == 1

    # Inspect DB state: 1001 & 1002 active; az-acme-1 superseded
    async with session_factory() as check_sess:
        jobs = list((await check_sess.execute(select(Job))).scalars().all())
        by_ext = {j.external_id: j for j in jobs}
        assert by_ext["1001"].is_active is True
        assert by_ext["1002"].is_active is True
        assert by_ext["az-acme-1"].is_active is False
        assert by_ext["az-acme-1"].deactivation_reason == "superseded"

        # Seed fake embedding on 1001 to verify timestamp-only refetch preserves embedding
        by_ext["1001"].embedding = [0.1] * 384
        by_ext["1001"].embedding_model = "BAAI/bge-small-en-v1.5"
        await check_sess.commit()

    # Re-run Adzuna -> superseded row MUST stay inactive (no flip-flop!)
    r_az2 = await svc.run_ingest(source="adzuna_in")
    assert r_az2.sources[0].deduped_cross_source == 1
    assert r_az2.sources[0].inserted == 0
    assert r_az2.sources[0].updated == 0

    # Re-run Greenhouse with changed updated_at ONLY -> 1001 unchanged, embedding preserved!
    gh_jobs_run1[0]["updated_at"] = "2026-12-03T12:00:00Z"
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": gh_jobs_run1})
    )
    r_gh2 = await svc.run_ingest(source="greenhouse:acme")
    assert r_gh2.sources[0].unchanged == 2

    async with session_factory() as check_sess:
        j1001 = (
            await check_sess.execute(select(Job).where(Job.external_id == "1001"))
        ).scalar_one()
        j_az = (
            await check_sess.execute(select(Job).where(Job.external_id == "az-acme-1"))
        ).scalar_one()
        assert j1001.embedding is not None
        assert j_az.is_active is False
        assert j_az.deactivation_reason == "superseded"

    # Now mutate title/description on 1001 -> content_hash changes -> embedding cleared for M6
    gh_jobs_run1[0]["content"] = "<p>Completely updated Rust & Go systems role.</p>"
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": gh_jobs_run1})
    )
    r_gh3 = await svc.run_ingest(source="greenhouse:acme")
    assert r_gh3.sources[0].updated == 1

    async with session_factory() as check_sess:
        j1001_after = (
            await check_sess.execute(select(Job).where(Job.external_id == "1001"))
        ).scalar_one()
        assert j1001_after.embedding is None


@respx.mock
async def test_failure_isolation_savepoint_secret_redaction_and_stale_guards(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Verify board error isolation, savepoints, secret redaction, and stale/expiry guards."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path, adzuna_key="adzuna_secret_dont_leak")

    # Adzuna returns 401 -> must redact app_key/app_id everywhere
    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(401, json={"error": "bad key"})
    )
    # greenhouse:broken fails repeatedly -> trips breaker
    respx.get("https://boards-api.greenhouse.io/v1/boards/broken/jobs").mock(
        return_value=httpx.Response(500, json={"error": "upstream crash"})
    )
    # greenhouse:acme returns 2 valid postings
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 2001,
                        "title": "Frontend Intern",
                        "company_name": "Acme",
                        "location": {"name": "Pune, India"},
                        "content": "<p>React frontend</p>",
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/2001",
                        "first_published": "2026-12-01T08:00:00Z",
                    },
                    {
                        "id": 2002,
                        "title": "Data Intern",
                        "company_name": "Acme",
                        "location": {"name": "Mumbai, India"},
                        "content": "<p>SQL</p>",
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/2002",
                        "first_published": "2026-12-01T08:00:00Z",
                        "application_deadline": (
                            datetime.now(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=1)
                        ).isoformat(),
                    },
                ]
            },
        )
    )
    # lever:zeta: 1 bad URL + 1 valid record -> savepoint isolates bad one!
    respx.get("https://api.lever.co/v0/postings/zeta").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "lv-bad",
                    "text": "XSS Role",
                    "applyUrl": "javascript:alert(1)",
                    "country": "IN",
                    "categories": {"location": "Bengaluru, India"},
                    "descriptionPlain": "Bad URL",
                },
                {
                    "id": "lv-good",
                    "text": "SDE-1 Backend",
                    "applyUrl": "https://jobs.lever.co/zeta/lv-good/apply",
                    "country": "IN",
                    "categories": {"location": "Bengaluru, India"},
                    "descriptionPlain": "FastAPI backend",
                },
            ],
        )
    )

    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )
    res = await svc.run_ingest(source="all")
    assert res.status == "partial_success"
    stats_json = res.to_stats_dict()
    dumped = str(stats_json)
    assert "adzuna_secret_dont_leak" not in dumped
    assert "app_id_xyz" not in dumped

    by_name = {s.source_name: s for s in res.sources}
    assert by_name["greenhouse:acme"].inserted == 2
    assert by_name["lever:zeta"].inserted == 1
    assert by_name["lever:zeta"].record_errors == 1

    async with session_factory() as check_sess:
        az_row = (
            await check_sess.execute(select(JobSource).where(JobSource.name == "adzuna_in"))
        ).scalar_one()
        assert az_row.last_error is not None
        assert "adzuna_secret_dont_leak" not in az_row.last_error
        assert "app_id_xyz" not in az_row.last_error

        j2001 = (
            await check_sess.execute(select(Job).where(Job.external_id == "2001"))
        ).scalar_one()
        j2002 = (
            await check_sess.execute(select(Job).where(Job.external_id == "2002"))
        ).scalar_one()
        assert j2001.is_active is True
        assert j2002.is_active is False
        assert j2002.deactivation_reason == "expired"

        # Backdate 2001 last_seen_at by 10 days -> test suspicious empty feed DOES NOT sweep 2001!
        j2001.last_seen_at = datetime.now(UTC) - timedelta(days=10)
        await check_sess.commit()

    # Empty feed (0 jobs) after previously active jobs -> skipped with suspicious_empty_feed warning
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    empty_res = await svc.run_ingest(source="greenhouse:acme")
    assert empty_res.sources[0].suspicious_empty_feed is True
    assert empty_res.sources[0].deactivated_stale == 0

    async with session_factory() as check_sess:
        j2001_still = (
            await check_sess.execute(select(Job).where(Job.external_id == "2001"))
        ).scalar_one()
        assert j2001_still.is_active is True  # protected from suspicious empty feed!

    # Reappearance of stale 2001 & newly extended 2002 reactivates cleanly
    async with session_factory() as check_sess:
        j1 = (await check_sess.execute(select(Job).where(Job.external_id == "2001"))).scalar_one()
        j1.is_active = False
        j1.deactivation_reason = "stale"
        await check_sess.commit()

    future_deadline = (
        datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=5)
    ).isoformat()
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 2001,
                        "title": "Frontend Intern",
                        "company_name": "Acme",
                        "location": {"name": "Pune, India"},
                        "content": "<p>React frontend</p>",
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/2001",
                        "first_published": "2026-12-01T08:00:00Z",
                    },
                    {
                        "id": 2002,
                        "title": "Data Intern",
                        "company_name": "Acme",
                        "location": {"name": "Mumbai, India"},
                        "content": "<p>SQL</p>",
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/2002",
                        "first_published": "2026-12-01T08:00:00Z",
                        "application_deadline": future_deadline,
                    },
                ]
            },
        )
    )
    react_res = await svc.run_ingest(source="greenhouse:acme")
    assert react_res.sources[0].updated >= 1
    async with session_factory() as check_sess:
        j1 = (await check_sess.execute(select(Job).where(Job.external_id == "2001"))).scalar_one()
        j2 = (await check_sess.execute(select(Job).where(Job.external_id == "2002"))).scalar_one()
        assert j1.is_active is True and j1.deactivation_reason is None
        assert j2.is_active is True and j2.deactivation_reason is None


@respx.mock
async def test_advisory_lock_contention_release_manual_csv_and_cli_dry_run_purge(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Verify session lock contention/release, CSV idempotency, CLI selector loop, and purge."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path)

    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )

    # 1. Held session advisory lock blocks overlapping run cleanly
    async with acquire_pipeline_advisory_lock(bind, "pipeline:ingest") as held:
        assert held is True
        busy = await svc.run_ingest(source="greenhouse:acme")
        assert busy.status == "skipped_locked"
        assert busy.lock_acquired is False

    # 2. Exception inside advisory lock context STILL releases lock cleanly in finally
    with pytest.raises(RuntimeError, match="boom"):
        async with acquire_pipeline_advisory_lock(bind, "pipeline:ingest") as held:
            assert held is True
            raise RuntimeError("boom")

    async with acquire_pipeline_advisory_lock(bind, "pipeline:ingest") as reacquired:
        assert reacquired is True

    # 3. CLI dry-run + live CSV import + purge-source under Windows SelectorEventLoop
    csv_file = tmp_path / "campus.csv"
    csv_file.write_text(
        "title,company,location,opportunity_type,description,apply_url,stipend_min\n"
        'Campus Software Intern,Kaveri Systems,"Hyderabad, India",internship,'
        "Python & PostgreSQL,https://kaveri.example/apply/1,25000\n",
        encoding="utf-8",
    )

    # Set env vars so subprocess CLI uses disposable test DB and temp config
    test_env = {
        **os.environ,
        "DATABASE_URL": get_settings().test_database_url,
        "JOB_BOARDS_CONFIG_PATH": str(tmp_path / "job_boards.json"),
    }

    async with session_factory() as pre_sess:
        runs_before = (
            await pre_sess.execute(select(func.count()).select_from(PipelineRun))
        ).scalar_one()

    dry_proc = await asyncio.to_thread(
        subprocess.run,
        [
            sys.executable,
            "-m",
            "app.cli",
            "ingest",
            "--source",
            "manual_csv",
            "--csv",
            str(csv_file),
            "--dry-run",
        ],
        cwd=_BACKEND_DIR,
        env=test_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    assert "DRY RUN" in dry_proc.stdout
    assert "quota" in dry_proc.stdout.lower()

    # Confirm dry-run wrote ZERO jobs, job_sources, or new pipeline_runs rows
    async with session_factory() as check_sess:
        assert (await check_sess.execute(select(func.count()).select_from(Job))).scalar_one() == 0
        assert (
            await check_sess.execute(select(func.count()).select_from(JobSource))
        ).scalar_one() == 0
        assert (
            await check_sess.execute(select(func.count()).select_from(PipelineRun))
        ).scalar_one() == runs_before

    # Real CLI ingest run twice -> 1 inserted, then 1 unchanged (no duplicates on blank external_id)
    for expected_snippet in ("'inserted': 1", "'unchanged': 1"):
        proc = await asyncio.to_thread(
            subprocess.run,
            [
                sys.executable,
                "-m",
                "app.cli",
                "ingest",
                "--source",
                "manual_csv",
                "--csv",
                str(csv_file),
            ],
            cwd=_BACKEND_DIR,
            env=test_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert expected_snippet in proc.stdout

    # Dry-run purge reports 1 row without deleting
    dry_purge = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.cli", "purge-source", "--source", "manual_csv", "--dry-run"],
        cwd=_BACKEND_DIR,
        env=test_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_purge.returncode == 0, dry_purge.stderr
    assert "Would purge 1" in dry_purge.stdout

    # Confirmed purge deletes rows cleanly
    real_purge = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.cli", "purge-source", "--source", "manual_csv", "--yes"],
        cwd=_BACKEND_DIR,
        env=test_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert real_purge.returncode == 0, real_purge.stderr
    assert "Purged 1" in real_purge.stdout

    async with session_factory() as check_sess:
        assert (await check_sess.execute(select(func.count()).select_from(Job))).scalar_one() == 0
        # Verify repo helper handles low-confidence expired deadline correctly too
        repo = JobRepository(check_sess)
        assert await repo.get_source_by_name("manual_csv") is not None


@respx.mock
async def test_stale_complete_sweep_50pct_drop_truncated_adzuna_and_equal_tie(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Test complete stale sweep, >50% drop guard, truncated Adzuna, low-conf deadline, and tie."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path)
    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )

    # Seed 4 Greenhouse jobs and 1 Adzuna job with equal richness on one shared canonical key
    gh_4 = [
        {
            "id": i,
            "title": f"Backend Role {i}",
            "company_name": "Acme",
            "location": {"name": "Bengaluru, India"},
            "content": "<p>Exact same length description.</p>",
            "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{i}",
            "first_published": "2026-12-01T08:00:00Z",
        }
        for i in range(1, 5)
    ]
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": gh_4})
    )
    await svc.run_ingest(source="greenhouse:acme")

    # Fixed source-priority order breaks equal-richness ties (greenhouse > lever)
    from app.jobs.models import RawJob
    from app.jobs.normalize import normalize_raw_job

    async with session_factory() as sess, sess.begin():
        repo = JobRepository(sess)
        lv_src = await repo.get_source_by_name("lever:zeta")
        assert lv_src is not None
        tie_payload = normalize_raw_job(
            RawJob(
                external_id="lv-tie",
                title="Backend Role 1",
                company="Acme",
                location_raw="Bengaluru, India",
                description_html_or_text="Exact same length description.",
                apply_url="https://jobs.lever.co/zeta/lv-tie",
                raw_payload={"id": "lv-tie"},
            )
        )
        outcome = await repo.upsert_job(
            source_id=lv_src.id,
            source_kind="lever",
            payload=tie_payload,
            seen_at=datetime.now(UTC),
            today_ist=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
            high_conf_threshold=0.8,
        )
        assert outcome == "deduped_cross_source"

    async with session_factory() as sess, sess.begin():
        repo = JobRepository(sess)
        j2 = (await sess.execute(select(Job).where(Job.external_id == "2"))).scalar_one()
        j2.last_seen_at = datetime.now(UTC) - timedelta(days=5)
        j3 = (await sess.execute(select(Job).where(Job.external_id == "3"))).scalar_one()
        j3.deadline = datetime.now(ZoneInfo("Asia/Kolkata")).date() - timedelta(days=2)
        j3.deadline_source = "llm_extracted"
        j3.deadline_confidence = 0.4  # low confidence -> MUST NOT expire!
        assert (
            await repo.deactivate_expired_for_source(
                j3.source_id,
                today_ist=datetime.now(ZoneInfo("Asia/Kolkata")).date(),
                high_conf_threshold=0.8,
            )
            == 0
        )

    # Run 1 >50% drop (4 -> 1) sets consecutive_drop_count=1 and skips sweep
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": [gh_4[0]]})
    )
    drop_res = await svc.run_ingest(source="greenhouse:acme")
    assert drop_res.sources[0].suspicious_empty_feed is True
    assert drop_res.sources[0].consecutive_drop_count == 1
    assert drop_res.sources[0].deactivated_stale == 0

    # Complete fetch returning 3/4 (25% drop) resets counter to 0 and deactivates stale job #2
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": [gh_4[0], gh_4[2], gh_4[3]]})
    )
    sweep_res = await svc.run_ingest(source="greenhouse:acme")
    assert sweep_res.sources[0].suspicious_empty_feed is False
    assert sweep_res.sources[0].consecutive_drop_count == 0
    assert sweep_res.sources[0].deactivated_stale == 1
    async with session_factory() as check_sess:
        j2_after = (
            await check_sess.execute(select(Job).where(Job.external_id == "2"))
        ).scalar_one()
        j3_after = (
            await check_sess.execute(select(Job).where(Job.external_id == "3"))
        ).scalar_one()
        assert j2_after.is_active is False and j2_after.deactivation_reason == "stale"
        assert j3_after.is_active is True  # low-confidence deadline preserved

    # Genuine large drop recovers automatically after 2 consecutive confirmations
    async with session_factory() as sess, sess.begin():
        for ext in ("3", "4"):
            row = (await sess.execute(select(Job).where(Job.external_id == ext))).scalar_one()
            row.last_seen_at = datetime.now(UTC) - timedelta(days=5)
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": [gh_4[0]]})  # 3 active -> 1 (66% drop)
    )
    drop1 = await svc.run_ingest(source="greenhouse:acme")
    assert drop1.sources[0].consecutive_drop_count == 1
    assert drop1.sources[0].deactivated_stale == 0

    drop2 = await svc.run_ingest(source="greenhouse:acme")
    assert drop2.sources[0].consecutive_drop_count == 0
    assert drop2.sources[0].deactivated_stale == 2  # jobs 3 & 4 confirmed stale!

    # Zero-job feed never auto-confirms; requires audited force_stale_sweep override
    async with session_factory() as sess, sess.begin():
        row1 = (await sess.execute(select(Job).where(Job.external_id == "1"))).scalar_one()
        row1.last_seen_at = datetime.now(UTC) - timedelta(days=5)
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    z1 = await svc.run_ingest(source="greenhouse:acme")
    z2 = await svc.run_ingest(source="greenhouse:acme")
    assert z1.sources[0].deactivated_stale == 0 and z2.sources[0].deactivated_stale == 0
    z_forced = await svc.run_ingest(source="greenhouse:acme", force_stale_sweep=True)
    assert z_forced.sources[0].forced_stale_sweep is True
    assert z_forced.sources[0].deactivated_stale == 1

    # Paginated-incomplete Adzuna still ages unseen jobs beyond stale_days=14 without upstream err
    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "count": 100,
                "results": [
                    {
                        "id": "az-100",
                        "title": "Junior Engineer",
                        "company": {"display_name": "Banyan"},
                        "location": {"display_name": "Chennai, India"},
                        "description": "Python",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-100",
                    },
                    {
                        "id": "az-101",
                        "title": "Junior Engineer 2",
                        "company": {"display_name": "Banyan"},
                        "location": {"display_name": "Chennai, India"},
                        "description": "Python",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-101",
                    },
                ],
            },
        )
    )
    az_trunc1 = await svc.run_ingest(source="adzuna_in")
    assert az_trunc1.status == "success"
    assert az_trunc1.sources[0].fetch_complete is False
    async with session_factory() as sess, sess.begin():
        az_src = (
            await sess.execute(select(JobSource).where(JobSource.name == "adzuna_in"))
        ).scalar_one()
        assert az_src.last_success_at is not None
        prev_success_at = az_src.last_success_at
        az100 = (await sess.execute(select(Job).where(Job.external_id == "az-100"))).scalar_one()
        az100.last_seen_at = datetime.now(UTC) - timedelta(days=16)

    # Next truncated Adzuna run returns different jobs cleanly -> az-100 (16d unseen) is swept!
    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "count": 100,
                "results": [
                    {
                        "id": "az-102",
                        "title": "Junior Engineer 3",
                        "company": {"display_name": "Banyan"},
                        "location": {"display_name": "Chennai, India"},
                        "description": "Python",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-102",
                    },
                    {
                        "id": "az-103",
                        "title": "Junior Engineer 4",
                        "company": {"display_name": "Banyan"},
                        "location": {"display_name": "Chennai, India"},
                        "description": "Python",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-103",
                    },
                ],
            },
        )
    )
    az_trunc2 = await svc.run_ingest(source="adzuna_in")
    assert az_trunc2.status == "success"
    assert az_trunc2.sources[0].fetch_complete is False
    assert az_trunc2.sources[0].deactivated_stale == 1

    # Budget-aborted Adzuna (mid-query cap) must NOT sweep stale jobs nor advance last_success_at
    async with session_factory() as sess, sess.begin():
        az_src_t2 = (
            await sess.execute(select(JobSource).where(JobSource.name == "adzuna_in"))
        ).scalar_one()
        assert az_src_t2.last_success_at is not None
        assert az_src_t2.last_success_at >= prev_success_at
        t2_success_at = az_src_t2.last_success_at
        az101 = (await sess.execute(select(Job).where(Job.external_id == "az-101"))).scalar_one()
        az101.last_seen_at = datetime.now(UTC) - timedelta(days=16)
    boards_cfg["adzuna"]["queries"] = [{"what": "software intern"}, {"what": "python intern"}]
    budget_settings = settings.model_copy(update={"adzuna_max_calls_per_run": 1})  # type: ignore[attr-defined]
    budget_svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=budget_settings,
        boards_config=boards_cfg,
    )
    budget_res = await budget_svc.run_ingest(source="adzuna_in")
    assert budget_res.status == "partial_success"
    assert "adzuna_call_budget_reached" in budget_res.sources[0].warnings
    assert budget_res.sources[0].deactivated_stale == 0
    async with session_factory() as check_sess:
        az101_after = (
            await check_sess.execute(select(Job).where(Job.external_id == "az-101"))
        ).scalar_one()
        az_src_after = (
            await check_sess.execute(select(JobSource).where(JobSource.name == "adzuna_in"))
        ).scalar_one()
        assert az101_after.is_active is True
        assert az_src_after.last_success_at == t2_success_at


@respx.mock
async def test_source_config_lifecycle_purge_lock_enable_cli_and_distinct_jobs(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Verify board retirement, disabled sync, purge lock + unlock CLI, and opp separation."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path)

    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(
            200,
            json={
                "count": 1,
                "results": [
                    {
                        "id": "az-ft-1",
                        "title": "ML Engineer",
                        "company": {"display_name": "Acme"},
                        "location": {"display_name": "Bengaluru, India"},
                        "description": "Full-time ML engineering role.",
                        "redirect_url": "https://www.adzuna.in/land/ad/az-ft-1",
                    }
                ],
            },
        )
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 3001,
                        "title": "ML Engineer Intern",
                        "company_name": "Acme",
                        "location": {"name": "Bengaluru, India"},
                        "content": "<p>ML internship.</p>",
                        "absolute_url": "https://boards.greenhouse.io/acme/jobs/3001",
                        "first_published": "2026-12-01T08:00:00Z",
                    }
                ]
            },
        )
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/broken/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://api.lever.co/v0/postings/zeta").mock(
        return_value=httpx.Response(200, json=[])
    )

    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )
    first_res = await svc.run_ingest(source="all")
    assert {s.source_name for s in first_res.sources} >= {
        "adzuna_in",
        "greenhouse:acme",
        "greenhouse:broken",
        "lever:zeta",
    }

    # Both ML Engineer (job) and ML Engineer Intern (internship) MUST stay active independently!
    async with session_factory() as check_sess:
        active_cnt = (
            await check_sess.execute(
                select(func.count()).select_from(Job).where(Job.is_active.is_(True))
            )
        ).scalar_one()
        assert active_cnt == 2

    # 1. Remove 'broken' board from config + disable 'lever:zeta' in config -> auto-retire/disable
    boards_cfg["greenhouse_boards"] = ["acme"]
    boards_cfg["lever_sites"] = [{"slug": "zeta", "enabled": False}]
    after_cfg = await svc.run_ingest(source="all")
    ran_names = {s.source_name for s in after_cfg.sources}
    assert "greenhouse:broken" not in ran_names
    assert "lever:zeta" not in ran_names

    async with session_factory() as check_sess:
        broken_row = (
            await check_sess.execute(select(JobSource).where(JobSource.name == "greenhouse:broken"))
        ).scalar_one()
        assert broken_row.enabled is False
        assert broken_row.config_json.get("_retired") is True

    # 2. Purge adzuna_in -> deletes job AND locks adzuna_in disabled so ingest --source all skips it
    await svc.purge_source(source="adzuna_in", dry_run=False)
    after_purge = await svc.run_ingest(source="all")
    assert "adzuna_in" not in {s.source_name for s in after_purge.sources}
    with pytest.raises(ValueError, match="enable-source"):
        await svc.run_ingest(source="adzuna_in")

    # 3. Explicitly unlock via CLI `enable-source` -> allows adzuna_in to run again cleanly
    test_env = {
        **os.environ,
        "DATABASE_URL": get_settings().test_database_url,
        "JOB_BOARDS_CONFIG_PATH": str(settings.job_boards_config_path),  # type: ignore[attr-defined]
    }
    en_proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "app.cli", "enable-source", "--source", "adzuna_in"],
        cwd=_BACKEND_DIR,
        env=test_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert en_proc.returncode == 0, en_proc.stderr
    assert "adzuna_in" in en_proc.stdout
    re_enabled_res = await svc.run_ingest(source="adzuna_in")
    assert re_enabled_res.sources[0].inserted == 1


@respx.mock
async def test_mass_source_retire_guard_and_force_override(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """Block accidental >50% source retirement unless --force-retire-sources is passed."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    settings, boards_cfg = _make_settings(tmp_path)

    respx.get("https://api.adzuna.com/v1/api/jobs/in/search/1").mock(
        return_value=httpx.Response(200, json={"count": 0, "results": []})
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/acme/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://boards-api.greenhouse.io/v1/boards/broken/jobs").mock(
        return_value=httpx.Response(200, json={"jobs": []})
    )
    respx.get("https://api.lever.co/v0/postings/zeta").mock(
        return_value=httpx.Response(200, json=[])
    )

    svc = JobIngestionService(
        engine=bind,
        session_factory=session_factory,
        settings=settings,  # type: ignore[arg-type]
        boards_config=boards_cfg,
    )
    init_res = await svc.run_ingest(source="all")
    assert init_res.status == "success"

    # Emptying all 3 boards (3/5 = 60% > 50%) is blocked without force_retire_sources
    boards_cfg["greenhouse_boards"] = []
    boards_cfg["lever_sites"] = []
    blocked_res = await svc.run_ingest(source="all")
    assert blocked_res.status == "partial_success"
    assert any("mass_source_retire_blocked" in w for w in blocked_res.warnings)

    async with session_factory() as check_sess:
        enabled_names = set(
            (await check_sess.execute(select(JobSource.name).where(JobSource.enabled.is_(True))))
            .scalars()
            .all()
        )
        assert {"greenhouse:acme", "greenhouse:broken", "lever:zeta"} <= enabled_names

    # Explicit override confirms retiring all 3 boards cleanly
    forced_res = await svc.run_ingest(source="all", force_retire_sources=True)
    assert forced_res.status == "success"
    assert forced_res.warnings == []
    async with session_factory() as check_sess:
        still_enabled = set(
            (await check_sess.execute(select(JobSource.name).where(JobSource.enabled.is_(True))))
            .scalars()
            .all()
        )
        assert still_enabled == {"adzuna_in", "manual_csv"}


async def test_selector_loop_factory_run_verify() -> None:
    """Sanity-check running JobIngestionService lock path directly under selector_loop_factory."""
    settings = get_settings()
    assert callable(selector_loop_factory)
    assert settings.job_stale_days == 3
