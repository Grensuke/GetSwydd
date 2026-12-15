"""PostgreSQL integration tests for Alembic 0011, M7 APIs, isolation, caps, and IDOR."""

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.core.security import CSRF_HEADER_NAME
from app.db.models.job import Job, JobSource
from app.db.models.match import Match, MatchRun
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import User
from app.db.session import validate_test_database_name
from app.services.match_service import (
    MatchService,
    recover_stuck_match_runs_on_startup,
    wait_for_pending_match_tasks,
)
from httpx import AsyncClient
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

_BACKEND_DIR = Path(__file__).resolve().parents[2]


async def _register_and_login(
    client: AsyncClient, *, email: str, password: str = "StrongPass#123"
) -> str:
    reg = await client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": password,
            "full_name": "Test Student",
            "consent_accepted": True,
        },
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert reg.status_code == 201, reg.text
    return email


def _unit_vec(index: int, dim: int = 384) -> list[float]:
    vec = [0.0] * dim
    vec[index] = 1.0
    return vec


async def _seed_confirmed_student(
    session: AsyncSession,
    *,
    email: str,
    embedding: list[float] | None,
    skills: list[str],
    locations: list[str],
) -> tuple[UUID, UUID]:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one()
    resume = Resume(
        user_id=user.id,
        storage_key=f"resumes/{user.id}/test.pdf",
        original_filename="resume.pdf",
        mime_type="application/pdf",
        size_bytes=1024,
        file_sha256="0" * 64,
        version_number=1,
        status="confirmed",
        is_active=True,
    )
    session.add(resume)
    await session.flush()

    profile = Profile(
        user_id=user.id,
        resume_id=resume.id,
        version_number=1,
        generation_key="gen-1",
        profile_json={
            "inferred_seniority": "student",
            "graduation_year": 2027,
            "target_roles_suggested": ["Backend Intern", "Software Engineer"],
        },
        profile_text=f"Seniority: student\nSkills: {', '.join(skills)}",
        embedding=embedding,
        embedding_model="BAAI/bge-small-en-v1.5" if embedding is not None else None,
        embedding_dim=384 if embedding is not None else None,
        confirmed_by_user=True,
        confirmed_at=datetime.now(UTC),
        is_active=True,
    )
    session.add(profile)
    await session.flush()

    for sk in skills:
        session.add(
            ProfileSkill(
                profile_id=profile.id,
                raw_name=sk,
                normalized_name=sk,
                category="language",
                evidence=f"Built services with {sk}",
                source="explicit",
                confidence=1.0,
                user_confirmed=True,
            )
        )

    session.add(
        Preference(
            user_id=user.id,
            opportunity_types=["internship", "job"],
            desired_roles=["Software Engineer Intern", "Backend Developer"],
            locations=locations,
            remote_ok=True,
            graduation_year=2027,
        )
    )
    await session.commit()
    return user.id, profile.id


@pytest.mark.asyncio
async def test_alembic_0011_upgrade_downgrade_cycle_and_startup_recovery(
    db_session: AsyncSession,
) -> None:
    """Verify reversible Alembic 0011 cycle and stale match_runs recovery on startup."""
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    url_str = bind.url.render_as_string(hide_password=False)
    validate_test_database_name(url_str)

    # Create orphan queued/running match_run rows and recover them via startup sweep
    user = User(
        email="recovery@example.com",
        password_hash="argon2-hash",
        full_name="Recovery Student",
        consent_version="v1",
        consent_at=datetime.now(UTC),
        email_verified=True,
    )
    db_session.add(user)
    await db_session.flush()
    db_session.add_all(
        [
            MatchRun(user_id=user.id, trigger="manual_refresh", status="queued"),
            MatchRun(user_id=user.id, trigger="profile_confirm", status="running"),
        ]
    )
    await db_session.commit()

    factory = async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)
    recovered = await recover_stuck_match_runs_on_startup(factory)
    assert recovered == 2

    rows = (
        (await db_session.execute(select(MatchRun).where(MatchRun.user_id == user.id)))
        .scalars()
        .all()
    )
    assert all(r.status == "failed" and r.error_code == "MATCH_RUN_INTERRUPTED" for r in rows)

    test_db_url = get_settings().test_database_url
    validate_test_database_name(test_db_url)
    env = {**os.environ, "DATABASE_URL": test_db_url}
    await db_session.close()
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
        assert proc.returncode == 0, proc.stderr + proc.stdout

    _run_alembic("upgrade", "head")
    _run_alembic("downgrade", "0010_jobs_enrichment")
    _run_alembic("upgrade", "head")

    async with factory() as verify_sess:
        tbls = (
            (
                await verify_sess.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public' "
                        "AND table_name IN ('match_runs', 'matches', 'user_job_status')"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert set(tbls) == {"match_runs", "matches", "user_job_status"}


@pytest.mark.asyncio
async def test_m7_api_lifecycle_hybrid_isolation_saved_idor_and_cap_fallback(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Exercise async 202 refresh, hybrid NULL isolation, Tier ordering, /saved, cap, and IDOR."""
    email_a = await _register_and_login(pg_client, email="student_a@example.com")
    user_a_id, profile_a_id = await _seed_confirmed_student(
        db_session,
        email=email_a,
        embedding=_unit_vec(0),
        skills=["Python", "FastAPI", "PostgreSQL"],
        locations=["Bengaluru"],
    )

    src = JobSource(
        name="greenhouse:testm7",
        kind="greenhouse",
        base_url="https://boards-api.greenhouse.io/v1/boards/testm7/jobs",
    )
    db_session.add(src)
    await db_session.flush()

    now = datetime.now(UTC)
    good_emb_job = Job(
        source_id=src.id,
        external_id="j-good-emb",
        canonical_key="ck-good-emb",
        title="Backend Software Engineer Intern",
        company="GoodFinTech",
        location_raw="Bengaluru, India",
        location="Bengaluru",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text="0-1 years of experience building Python and FastAPI APIs.",
        apply_url="https://example.com/jobs/good",
        posted_at=now,
        first_seen_at=now,
        last_seen_at=now,
        required_skills=["Python", "FastAPI"],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        content_hash="h-good",
        embedding=_unit_vec(0),  # cosine = 1.0 -> calibrated 100
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dim=384,
        is_active=True,
    )
    isolated_no_emb = Job(
        source_id=src.id,
        external_id="j-no-emb",
        canonical_key="ck-no-emb",
        title="Python Intern (Unembedded)",
        company="NoEmbCorp",
        location_raw="Bengaluru, India",
        location="Bengaluru",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text="Python internship without embedding.",
        apply_url="https://example.com/jobs/noemb",
        posted_at=now,
        first_seen_at=now,
        last_seen_at=now,
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        content_hash="h-noemb",
        embedding=None,
        is_active=True,
    )
    excluded_3yr = Job(
        source_id=src.id,
        external_id="j-3yr",
        canonical_key="ck-3yr",
        title="Backend Developer",
        company="Elastic",
        location_raw="Bengaluru, India",
        location="Bengaluru",
        country="India",
        is_remote=False,
        opportunity_type="job",
        description_text="Requires 3+ yrs of backend experience.",
        apply_url="https://example.com/jobs/3yr",
        posted_at=now,
        first_seen_at=now,
        last_seen_at=now,
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        preferred_skills=[],
        eligibility_json={"min_experience_years": 3},
        raw_json={},
        content_hash="h-3yr",
        embedding=_unit_vec(0),
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dim=384,
        is_active=True,
    )
    db_session.add_all([good_emb_job, isolated_no_emb, excluded_3yr])
    await db_session.commit()

    # 1. Async 202 refresh returns immediately and polls to completion
    ref_resp = await pg_client.post(
        "/api/v1/matches/refresh",
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert ref_resp.status_code == 202, ref_resp.text
    run_id = ref_resp.json()["run_id"]
    await wait_for_pending_match_tasks()

    status_resp = await pg_client.get(f"/api/v1/matches/refresh/{run_id}")
    assert status_resp.status_code == 200
    run_data = status_resp.json()
    assert run_data["status"] == "success"
    assert run_data["unembedded_isolated_count"] == 1
    assert run_data["reranked_count"] == 1

    # 2. Match feed excludes 3+ yr role and isolates unembedded job cleanly
    feed_resp = await pg_client.get("/api/v1/matches")
    assert feed_resp.status_code == 200
    feed = feed_resp.json()
    assert feed["scoring_mode"] == "hybrid"
    assert feed["unembedded_isolated_count"] == 1
    assert [item["job_id"] for item in feed["items"]] == [str(good_emb_job.id)]
    assert feed["items"][0]["llm_reranked"] is True

    # 3. Save job -> deactivate job -> re-refresh prunes matches; /saved still holds status row
    save_resp = await pg_client.put(
        f"/api/v1/jobs/{good_emb_job.id}/status",
        json={"status": "saved"},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert save_resp.status_code == 200 and save_resp.json()["status"] == "saved"

    good_emb_job.is_active = False
    good_emb_job.deactivation_reason = "expired"
    await db_session.commit()

    ref_resp2 = await pg_client.post(
        "/api/v1/matches/refresh", headers={CSRF_HEADER_NAME: "GetSwydd"}
    )
    assert ref_resp2.status_code == 202
    await wait_for_pending_match_tasks()

    # Active matches empty, but /saved still shows it via user_job_status JOIN jobs!
    assert (await pg_client.get("/api/v1/matches")).json()["total"] == 0
    saved_resp = await pg_client.get("/api/v1/jobs/saved")
    assert saved_resp.status_code == 200
    assert [it["job"]["id"] for it in saved_resp.json()["items"]] == [str(good_emb_job.id)]

    # Re-activate and add second embedded job to verify daily rerank cap Tier-2 fallback
    good_emb_job.is_active = True
    good_emb_job.deactivation_reason = None
    second_job = Job(
        source_id=src.id,
        external_id="j-second",
        canonical_key="ck-second",
        title="API Engineer Intern",
        company="StartupTwo",
        location_raw="Bengaluru, India",
        location="Bengaluru",
        country="India",
        is_remote=False,
        opportunity_type="internship",
        description_text="Python developer intern.",
        apply_url="https://example.com/jobs/second",
        posted_at=now - timedelta(hours=1),
        first_seen_at=now,
        last_seen_at=now,
        required_skills=["Python", "FastAPI", "PostgreSQL"],
        preferred_skills=[],
        eligibility_json={},
        raw_json={},
        content_hash="h-sec",
        embedding=_unit_vec(1),
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dim=384,
        is_active=True,
    )
    db_session.add(second_job)
    # Simulate user daily cap hit cleanly via match_runs usage
    db_session.add(
        MatchRun(
            user_id=user_a_id,
            profile_id=profile_a_id,
            trigger="manual_refresh",
            status="success",
            reranked_count=10,
            llm_tokens_used=15000,
        )
    )
    await db_session.commit()

    # Clear Match cache rows so refresh runs deterministic Tier-2 with cap notice
    await db_session.execute(delete(Match).where(Match.profile_id == profile_a_id))
    await db_session.commit()

    ref_cap = await pg_client.post(
        "/api/v1/matches/refresh", headers={CSRF_HEADER_NAME: "GetSwydd"}
    )
    assert ref_cap.status_code == 202
    await wait_for_pending_match_tasks()
    capped_feed = (await pg_client.get("/api/v1/matches")).json()
    assert capped_feed["total"] == 2
    assert capped_feed["llm_unavailable_reason"] == "AI explanation available tomorrow"
    for item in capped_feed["items"]:
        assert item["llm_reranked"] is False
        assert item["llm_unavailable_reason"] == "AI explanation available tomorrow"
        assert len(item["reasons"]) >= 2

    # 4. IDOR verification: User B cannot view User A's run_id or matches/saved items
    await _register_and_login(pg_client, email="student_b@example.com")
    assert (await pg_client.get(f"/api/v1/matches/refresh/{run_id}")).status_code == 404
    assert (await pg_client.get("/api/v1/matches")).json()["total"] == 0
    assert (await pg_client.get("/api/v1/jobs/saved")).json()["total"] == 0

    # 5. Service class smoke check
    assert MatchService is not None
