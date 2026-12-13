"""Integration tests for P2-M1: migration 0013, policy enforcement, and user_capture safety."""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from app.core.config import Settings, get_settings
from app.core.errors import PolicyViolationError
from app.db.models.job import Job, JobSource, PipelineRun
from app.db.models.preference import Preference
from app.db.repositories.job_repo import JobRepository
from app.db.session import validate_test_database_name
from app.jobs.models import NormalizedJob
from app.jobs.policy import SourcePolicy
from app.matching.filters import evaluate_job_filters, resolve_job_experience
from app.matching.scoring import score_candidate_job
from app.services.job_ingestion_service import JobIngestionService
from app.services.match_service import _to_job_summary
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

BACKEND_DIR = Path(__file__).resolve().parents[2]


def _make_settings(*, disabled_sources: str = "") -> Settings:
    return get_settings().model_copy(
        update={
            "adzuna_app_id": "id-secret",
            "adzuna_app_key": SecretStr("key-secret"),
            "source_policy_disabled_sources": disabled_sources,
        }
    )


def _dummy_boards_config(*, include_greenhouse: bool = True) -> dict[str, object]:
    return {
        "defaults": {
            "stale_days": 3,
            "require_india_or_apac_eligible": True,
            "enable_seniority_prefilter": True,
            "requests_per_second": 100.0,
        },
        "adzuna": {
            "name": "adzuna_in",
            "enabled": True,
            "country": "in",
            "stale_days": 14,
            "require_india_or_apac_eligible": False,
            "queries": [{"what": "software intern"}],
        },
        "manual_csv": {
            "name": "manual_csv",
            "enabled": True,
            "stale_days": None,
            "require_india_or_apac_eligible": False,
            "enable_seniority_prefilter": False,
        },
        "greenhouse_boards": ["stripe"] if include_greenhouse else [],
        "lever_sites": [],
    }


def _mock_transport(*, recorded_urls: list[str] | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if recorded_urls is not None:
            recorded_urls.append(url)
        if "api.adzuna.com" in url:
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "results": [
                        {
                            "id": "adz-1",
                            "title": "Software Intern",
                            "company": {"display_name": "Acme India"},
                            "location": {"display_name": "Bengaluru, Karnataka"},
                            "description": "Python FastAPI intern in Bengaluru.",
                            "redirect_url": "https://www.adzuna.in/details/1",
                            "created": "2026-12-01T10:00:00Z",
                            "salary_min": 300000,
                            "salary_max": 300000,
                            "salary_is_predicted": "0",
                        }
                    ],
                },
            )
        if "boards-api.greenhouse.io/v1/boards/stripe/jobs" in url:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 9001,
                            "title": "Software Engineering Intern",
                            "company_name": "Stripe",
                            "location": {"name": "Bengaluru, India"},
                            "content": "<p>Build backend systems in Python and PostgreSQL.</p>",
                            "first_published": "2026-12-02T09:00:00Z",
                            "absolute_url": "https://boards.greenhouse.io/stripe/jobs/9001",
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_alembic_0013_upgrade_backfill_downgrade_upgrade_cycle(
    db_session: AsyncSession,
) -> None:
    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    await db_session.close()
    async with bind.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))

    def _run_alembic(*args: str) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{args} failed:\n{proc.stdout}\n{proc.stderr}"

    _run_alembic("upgrade", "0012_m8_notifications_table")

    async with bind.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO job_sources (id, name, kind, base_url, enabled)
                VALUES
                  ('11111111-1111-1111-1111-111111111101', 'adzuna_in',
                   'adzuna', 'https://api.adzuna.com', TRUE),
                  ('11111111-1111-1111-1111-111111111102', 'greenhouse:stripe',
                   'greenhouse', 'https://boards-api.greenhouse.io', TRUE),
                  ('11111111-1111-1111-1111-111111111103', 'manual_csv',
                   'manual_csv', 'local://manual_csv', TRUE)
                """
            )
        )
        await conn.execute(
            text(
                """
                INSERT INTO jobs (
                  id, source_id, external_id, canonical_key, title, company,
                  location_raw, opportunity_type, description_text, apply_url,
                  source_attribution, content_hash
                )
                VALUES
                  ('22222222-2222-2222-2222-222222222201',
                   '11111111-1111-1111-1111-111111111101', 'a1', 'k1',
                   'Intern A', 'AdzunaCo', 'Bengaluru', 'internship', 'desc',
                   'https://www.adzuna.in/1', 'Jobs by Adzuna', 'h1'),
                  ('22222222-2222-2222-2222-222222222202',
                   '11111111-1111-1111-1111-111111111102', 'g1', 'k2',
                   'Intern G', 'Stripe', 'Bengaluru', 'internship', 'desc',
                   'https://boards.greenhouse.io/stripe/1', 'Stripe', 'h2'),
                  ('22222222-2222-2222-2222-222222222203',
                   '11111111-1111-1111-1111-111111111103', 'm1', 'k3',
                   'Intern M', 'Campus', 'Bengaluru', 'internship', 'desc',
                   'https://campus.example.edu/1', 'Placement Cell', 'h3')
                """
            )
        )

    _run_alembic("upgrade", "0013_p2_m1_source_policy_origin")

    async with bind.begin() as conn:
        rows = (
            await conn.execute(
                text("SELECT id::text, origin, source_label FROM jobs ORDER BY external_id ASC")
            )
        ).all()
        by_id = {r[0]: (r[1], r[2]) for r in rows}
        assert by_id["22222222-2222-2222-2222-222222222201"] == (
            "official_api",
            "Jobs by Adzuna",
        )
        assert by_id["22222222-2222-2222-2222-222222222202"] == ("official_api", None)
        assert by_id["22222222-2222-2222-2222-222222222203"] == ("manual_csv", None)

        await conn.execute(
            text(
                """
                INSERT INTO job_sources (id, name, kind, base_url, enabled)
                VALUES (
                  '11111111-1111-1111-1111-111111111104',
                  'user_capture', 'user_capture', 'local://user_capture', TRUE
                )
                """
            )
        )
        await conn.execute(text("DELETE FROM job_sources WHERE name = 'user_capture'"))

    _run_alembic("downgrade", "0012_m8_notifications_table")
    _run_alembic("upgrade", "head")


@pytest.mark.asyncio
async def test_ingest_kill_switch_records_policy_violation_and_keeps_other_sources_running(
    db_session: AsyncSession,
) -> None:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    await db_session.close()

    settings = _make_settings(disabled_sources="adzuna")
    recorded_urls: list[str] = []
    async with httpx.AsyncClient(transport=_mock_transport(recorded_urls=recorded_urls)) as client:
        service = JobIngestionService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            http_client=client,
            boards_config=_dummy_boards_config(include_greenhouse=True),
        )
        result = await service.run_ingest(source="all")

    assert result.status == "partial_success"
    assert len(result.policy_violations) == 1
    assert result.policy_violations[0]["kind"] == "adzuna"
    assert "kill_switch" in str(result.policy_violations[0]["reason"])
    assert not any("api.adzuna.com" in u for u in recorded_urls)
    assert any("boards-api.greenhouse.io" in u for u in recorded_urls)

    async with session_factory() as session:
        run_row = (
            await session.execute(
                select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(1)
            )
        ).scalar_one()
        assert run_row.status == "partial_success"
        pvs = run_row.stats_json.get("policy_violations", [])
        assert len(pvs) == 1
        assert pvs[0]["kind"] == "adzuna"

        gh_jobs = list(
            (await session.execute(select(Job).where(Job.company == "Stripe"))).scalars().all()
        )
        assert len(gh_jobs) == 1
        assert gh_jobs[0].origin == "official_api"
        assert gh_jobs[0].source_label is None


@pytest.mark.asyncio
@pytest.mark.parametrize("disallowed_target", ["unstop", "internshala", "naukri", "linkedin"])
async def test_explicit_disallowed_source_raises_and_records_pipeline_violation(
    db_session: AsyncSession,
    disallowed_target: str,
) -> None:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    await db_session.close()

    settings = _make_settings()
    recorded_urls: list[str] = []
    async with httpx.AsyncClient(transport=_mock_transport(recorded_urls=recorded_urls)) as client:
        service = JobIngestionService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            http_client=client,
            boards_config=_dummy_boards_config(include_greenhouse=True),
        )
        with pytest.raises(PolicyViolationError):
            await service.run_ingest(source=disallowed_target)

    assert recorded_urls == []
    async with session_factory() as session:
        run_row = (
            await session.execute(
                select(PipelineRun).order_by(PipelineRun.started_at.desc()).limit(1)
            )
        ).scalar_one()
        assert run_row.status == "failed"
        assert len(run_row.stats_json.get("policy_violations", [])) == 1


@pytest.mark.asyncio
async def test_user_capture_source_row_never_fetches_or_stale_sweeps_in_ingest_all(
    db_session: AsyncSession,
) -> None:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    await db_session.close()

    settings = _make_settings()
    old_seen_at = datetime.now(UTC) - timedelta(days=30)

    # Seed a user_capture job_sources row and an old captured listing (Unstop URL)
    async with session_factory() as session, session.begin():
        repo = JobRepository(session)
        src = await repo.ensure_job_source(
            name="user_capture",
            kind="user_capture",
            base_url="local://user_capture",
            enabled=True,
        )
        await repo.upsert_job(
            source_id=src.id,
            source_kind="user_capture",
            payload=NormalizedJob(
                external_id="cap-unstop-1",
                canonical_key="cap-ck-1",
                title="Product Intern",
                company="Unstop Startup",
                location="Bengaluru",
                location_raw="Bengaluru",
                country="India",
                is_remote=False,
                india_eligible=True,
                opportunity_type="internship",
                description_text="Captured from student browser tab.",
                description_truncated=False,
                apply_url="https://unstop.com/internships/product-intern-999",
                source_attribution=None,
                origin="user_capture",
                source_label="Source: Unstop",
                posted_at=old_seen_at,
                deadline=None,
                deadline_source="none",
                deadline_confidence=None,
                stipend_min=20000,
                stipend_max=25000,
                salary_min=None,
                salary_max=None,
                currency="INR",
                compensation_period="monthly",
                is_estimated=False,
                raw_json={},
                content_hash="cap-hash-1",
            ),
            seen_at=old_seen_at,
            today_ist=datetime.now(UTC).date(),
            high_conf_threshold=0.80,
        )
        stale_deactivated = await repo.deactivate_stale_for_source(
            src.id, datetime.now(UTC) - timedelta(days=1)
        )
        assert stale_deactivated == 0

    recorded_urls: list[str] = []
    async with httpx.AsyncClient(transport=_mock_transport(recorded_urls=recorded_urls)) as client:
        service = JobIngestionService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            http_client=client,
            boards_config=_dummy_boards_config(include_greenhouse=True),
        )
        result = await service.run_ingest(source="all")

    assert result.status == "success"
    assert not any("unstop.com" in u for u in recorded_urls)
    assert all(s.kind != "user_capture" for s in result.sources)

    async with session_factory() as session:
        cap_source = (
            await session.execute(select(JobSource).where(JobSource.name == "user_capture"))
        ).scalar_one()
        assert cap_source.enabled is True
        cap_job = (
            await session.execute(select(Job).where(Job.external_id == "cap-unstop-1"))
        ).scalar_one()
        assert cap_job.is_active is True
        assert cap_job.deactivation_reason is None
        assert cap_job.origin == "user_capture"
        assert cap_job.source_label == "Source: Unstop"

        summary = _to_job_summary(cap_job)
        assert summary.origin == "user_capture"
        assert summary.source_label == "Source: Unstop"


@pytest.mark.asyncio
async def test_manual_csv_behavior_and_phase1_matching_regression_unchanged(
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    session_factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    await db_session.close()

    csv_file = tmp_path / "campus.csv"
    csv_file.write_text(
        "external_id,title,company,location,opportunity_type,description_text,"
        "apply_url,stipend_min,stipend_max,currency,compensation_period,source_attribution\n"
        "m-1,Backend Intern,CampusTech,Bengaluru,internship,"
        '"Python FastAPI PostgreSQL role in Bengaluru.",https://campus.example.edu/jobs/1,'
        "25000,30000,INR,monthly,Placement Cell\n",
        encoding="utf-8",
    )
    settings = _make_settings()
    async with httpx.AsyncClient(transport=_mock_transport()) as client:
        service = JobIngestionService(
            engine=bind,
            session_factory=session_factory,
            settings=settings,
            http_client=client,
            boards_config=_dummy_boards_config(include_greenhouse=False),
            source_policy=SourcePolicy.load(settings),
        )
        res = await service.run_ingest(source="manual_csv", csv_path=csv_file)

    assert res.status == "success"
    async with session_factory() as session:
        count_m = (
            await session.execute(
                select(func.count()).select_from(Job).where(Job.external_id == "m-1")
            )
        ).scalar_one()
        assert count_m == 1
        job = (await session.execute(select(Job).where(Job.external_id == "m-1"))).scalar_one()
        assert job.origin == "manual_csv"
        assert job.source_label is None
        assert job.source_attribution == "Placement Cell"
        job.required_skills = ["Python", "FastAPI", "PostgreSQL"]

        pref = Preference(
            opportunity_types=["internship", "job"],
            desired_roles=["backend engineer"],
            locations=["Bengaluru"],
            remote_ok=True,
            min_stipend_inr=20000,
        )
        today_ist = datetime(2026, 12, 13, tzinfo=UTC).date()
        f_decision = evaluate_job_filters(
            job,
            profile_json={"seniority_level": "student"},
            preference=pref,
            today_ist=today_ist,
        )
        assert f_decision.passed is True
        score = score_candidate_job(
            job=job,
            profile_skills=[],
            profile_skill_names=["Python", "FastAPI", "PostgreSQL"],
            profile_embedding=None,
            preference=pref,
            experience=resolve_job_experience(job),
            settings=settings,
            today_ist=today_ist,
            hybrid_mode=False,
        )
        assert score.skill_overlap_score == pytest.approx(100.0)
        assert score.candidate_score == pytest.approx(100.0)
