"""PostgreSQL integration tests for M4 profile review, confirm, versioning, cascade, and prefs."""

import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent
from app.db.repositories.skill_repo import SkillRepository
from app.db.session import validate_test_database_name
from app.resume.evidence import MANUAL_SKILL_EVIDENCE_DEFAULT
from app.resume.taxonomy_seed import load_taxonomy_entries
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from tests.fixtures.resume_builders import build_single_column_pdf

CSRF = {"X-Requested-With": "GetSwydd"}
_BACKEND_DIR = Path(__file__).resolve().parents[2]


async def _signup(client: AsyncClient, email: str, name: str = "Aarav Sharma") -> UUID:
    res = await client.post(
        "/api/v1/auth/signup",
        headers=CSRF,
        json={
            "email": email,
            "password": "StrongPassword123!",
            "full_name": name,
            "consent_accepted": True,
        },
    )
    assert res.status_code == 201
    return UUID(res.json()["user"]["id"])


async def test_alembic_0007_upgrade_downgrade_upgrade_cycle(
    db_session: AsyncSession,
) -> None:
    """Verify migration 0007 upgrades and downgrades cleanly against disposable test DB."""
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
        assert (
            await conn.execute(text("SELECT to_regclass('public.preferences')"))
        ).scalar_one() is not None

    _run_alembic("downgrade", "0006_llm_daily_budgets")
    async with bind.connect() as conn:
        assert (
            await conn.execute(text("SELECT to_regclass('public.preferences')"))
        ).scalar_one() is None

    _run_alembic("upgrade", "head")
    async with bind.connect() as conn:
        assert (
            await conn.execute(text("SELECT to_regclass('public.preferences')"))
        ).scalar_one() is not None


async def test_m4_profile_edit_confirm_skill_semantics_versioning_and_discard(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify M4 edit, warnings, spans, selective confirm, version sync, IDOR, and discard."""
    await SkillRepository(db_session).upsert_taxonomy(load_taxonomy_entries())
    await db_session.commit()

    await _signup(pg_client, "aarav.m4@example.edu", "Aarav Sharma")

    # Upload resume v1 -> draft profile v1 created by FakeLLMClient
    up1 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("aarav_v1.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up1.status_code == 201
    resume_v1_id = up1.json()["id"]

    state1 = await pg_client.get("/api/v1/profile/state")
    assert state1.status_code == 200
    assert state1.json()["active"] is None
    draft1 = state1.json()["draft"]
    assert draft1 is not None
    assert draft1["version_number"] == 1
    assert draft1["confirmed_by_user"] is False
    assert draft1["is_active"] is False

    # Server-verified evidence spans populated
    assert any(sk["evidence_found"] and sk["evidence_start"] is not None for sk in draft1["skills"])
    assert all(sk["user_confirmed"] is False for sk in draft1["skills"])

    first_skill = draft1["skills"][0]
    second_skill = draft1["skills"][1]

    # Edit draft in place via PUT /api/v1/profile:
    # - accept first skill (user_confirmed=True)
    # - leave second skill unaccepted (user_confirmed=False)
    # - add manual taxonomy alias skill "JS" (zero LLM call) + custom unmapped skill
    # - add valid https links and attempt unsafe javascript link + DOB PII
    edit_payload = {
        "profile_id": draft1["id"],
        "expected_updated_at": draft1["updated_at"],
        "contact": {
            **draft1["profile"]["contact"],
            "links": {
                **draft1["profile"]["contact"]["links"],
                "portfolio": "https://aaravsharma.dev",
                "bad": "javascript:alert(1)",
            },
        },
        "summary": "Backend engineer DOB: 2003-04-12 building FastAPI services.",
        "education": draft1["profile"]["education"],
        "experience": draft1["profile"]["experience"],
        "projects": [
            {
                "name": "GetSwydd Demo",
                "description": "Job radar app",
                "tech": ["FastAPI", "PostgreSQL"],
                "links": ["https://github.com/aarav/getswydd-demo", "http://bad.example.com"],
            }
        ],
        "skills": [
            {
                "id": first_skill["id"],
                "name": first_skill["raw_name"],
                "category": first_skill["category"],
                "evidence": first_skill["evidence"],
                "source": first_skill["source"],
                "confidence": first_skill["confidence"],
                "user_confirmed": True,
            },
            {
                "id": second_skill["id"],
                "name": second_skill["raw_name"],
                "category": second_skill["category"],
                "evidence": second_skill["evidence"],
                "source": second_skill["source"],
                "confidence": second_skill["confidence"],
                "user_confirmed": False,
            },
            {
                "name": "JS",
                "category": "language",
                "source": "explicit",
                "confidence": 1.0,
                "user_confirmed": True,
            },
            {
                "name": "InternalWorkflowDSL",
                "category": "other",
                "source": "explicit",
                "confidence": 1.0,
                "user_confirmed": True,
            },
        ],
        "certifications": draft1["profile"]["certifications"],
        "achievements": draft1["profile"]["achievements"],
        "languages_spoken": draft1["profile"]["languages_spoken"],
        "inferred_seniority": "student",
        "target_roles_suggested": ["Backend Intern", "Software Engineer Intern"],
    }

    # Stale timestamp check fails cleanly with 409
    stale_res = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={**edit_payload, "expected_updated_at": "2020-01-01T00:00:00Z"},
    )
    assert stale_res.status_code == 409
    assert stale_res.json()["error"]["code"] == "PROFILE_STALE_DRAFT"

    edit_res = await pg_client.put("/api/v1/profile", headers=CSRF, json=edit_payload)
    assert edit_res.status_code == 200
    edit_body = edit_res.json()
    updated_v1 = edit_body["profile"]
    assert updated_v1["version_number"] == 1  # Edited draft in place without bumping version
    assert updated_v1["confirmed_by_user"] is False
    assert updated_v1["profile"]["contact"]["links"]["portfolio"] == "https://aaravsharma.dev"
    assert "bad" not in updated_v1["profile"]["contact"]["links"]
    assert updated_v1["profile"]["projects"][0]["links"] == [
        "https://github.com/aarav/getswydd-demo"
    ]
    assert "[REDACTED]" in updated_v1["profile"]["summary"]
    assert len(edit_body["warnings"]) >= 2

    skills_by_raw = {s["raw_name"]: s for s in updated_v1["skills"]}
    assert skills_by_raw["JS"]["normalized_name"] == "JavaScript"
    assert skills_by_raw["JS"]["skill_id"] is not None
    assert skills_by_raw["JS"]["evidence"] == MANUAL_SKILL_EVIDENCE_DEFAULT
    assert skills_by_raw["JS"]["evidence_found"] is False
    assert skills_by_raw["JS"]["user_confirmed"] is True
    assert skills_by_raw["InternalWorkflowDSL"]["skill_id"] is None
    assert skills_by_raw["InternalWorkflowDSL"]["user_confirmed"] is True
    assert skills_by_raw[second_skill["raw_name"]]["user_confirmed"] is False

    # Confirm draft v1 -> must NOT blanket-set user_confirmed on second_skill!
    confirm_res = await pg_client.post(
        "/api/v1/profile/confirm",
        headers=CSRF,
        json={"profile_id": updated_v1["id"]},
    )
    assert confirm_res.status_code == 200
    confirmed_v1 = confirm_res.json()["profile"]
    assert confirmed_v1["confirmed_by_user"] is True
    assert confirmed_v1["is_active"] is True
    confirmed_by_raw = {s["raw_name"]: s for s in confirmed_v1["skills"]}
    assert confirmed_by_raw[first_skill["raw_name"]]["user_confirmed"] is True
    assert confirmed_by_raw["JS"]["user_confirmed"] is True
    assert confirmed_by_raw[second_skill["raw_name"]]["user_confirmed"] is False

    # Linked resume v1 transitioned to confirmed and active
    r1_detail = await pg_client.get(f"/api/v1/resumes/{resume_v1_id}")
    assert r1_detail.json()["status"] == "confirmed"
    assert r1_detail.json()["is_active"] is True

    # Cannot discard confirmed/active profile
    discard_confirmed = await pg_client.delete(
        f"/api/v1/profile/{confirmed_v1['id']}",
        headers=CSRF,
    )
    assert discard_confirmed.status_code == 409
    assert discard_confirmed.json()["error"]["code"] == "PROFILE_CANNOT_DISCARD_CONFIRMED"

    # Editing an already-confirmed profile forks draft v2 while keeping active v1 intact
    fork_res = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={
            **edit_payload,
            "profile_id": confirmed_v1["id"],
            "expected_updated_at": None,
            "summary": "Edited summary for pending draft v2",
        },
    )
    assert fork_res.status_code == 200
    draft_v2 = fork_res.json()["profile"]
    assert draft_v2["version_number"] == 2
    assert draft_v2["confirmed_by_user"] is False
    assert draft_v2["is_active"] is False

    # Discard draft v2 cleanly -> active v1 remains intact
    discard_v2 = await pg_client.delete(f"/api/v1/profile/{draft_v2['id']}", headers=CSRF)
    assert discard_v2.status_code == 200
    assert discard_v2.json()["deleted"] is True

    state_after_discard = await pg_client.get("/api/v1/profile/state")
    assert state_after_discard.json()["active"]["id"] == confirmed_v1["id"]
    assert state_after_discard.json()["draft"] is None

    # Upload resume v2 -> generates draft v3 -> confirm v3 -> then switch back to old confirmed v1
    pdf_v2 = build_single_column_pdf().replace(b"Aarav Sharma", b"Aarav K Sharma")
    up2 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("aarav_v2.pdf", pdf_v2, "application/pdf")},
    )
    assert up2.status_code == 201
    resume_v2_id = up2.json()["id"]

    draft_v3 = (await pg_client.get("/api/v1/profile/draft")).json()
    confirm_v3 = await pg_client.post(
        "/api/v1/profile/confirm",
        headers=CSRF,
        json={
            "profile_id": draft_v3["id"],
            "accepted_skill_ids": [draft_v3["skills"][0]["id"]],
        },
    )
    assert confirm_v3.status_code == 200
    v3_skills = confirm_v3.json()["profile"]["skills"]
    assert v3_skills[0]["user_confirmed"] is True
    if len(v3_skills) > 1:
        assert v3_skills[1]["user_confirmed"] is False

    # Both Profile v3 and Resume v2 are active
    assert (await pg_client.get(f"/api/v1/resumes/{resume_v2_id}")).json()["is_active"] is True
    assert (await pg_client.get(f"/api/v1/resumes/{resume_v1_id}")).json()["is_active"] is False

    # Reactivating old Profile v1 must atomically switch resumes.is_active back to Resume v1!
    reactivate_v1 = await pg_client.post(
        "/api/v1/profile/confirm",
        headers=CSRF,
        json={"profile_id": confirmed_v1["id"]},
    )
    assert reactivate_v1.status_code == 200
    assert reactivate_v1.json()["profile"]["is_active"] is True
    assert (await pg_client.get(f"/api/v1/resumes/{resume_v1_id}")).json()["is_active"] is True
    assert (await pg_client.get(f"/api/v1/resumes/{resume_v2_id}")).json()["is_active"] is False

    # Version history lists v3 and v1 ordered newest first
    versions = (await pg_client.get("/api/v1/profile/versions")).json()
    assert [v["version_number"] for v in versions] == [draft_v3["version_number"], 1]
    assert versions[1]["is_active"] is True
    assert versions[1]["resume_filename"] == "aarav_v1.pdf"

    # IDOR & CSRF check from User B
    await _signup(pg_client, "intruder.m4@example.edu", "Intruder")
    assert (
        await pg_client.post(
            "/api/v1/profile/confirm",
            headers=CSRF,
            json={"profile_id": confirmed_v1["id"]},
        )
    ).status_code == 404
    assert (
        await pg_client.delete(f"/api/v1/profile/{confirmed_v1['id']}", headers=CSRF)
    ).status_code == 404
    assert (
        await pg_client.post("/api/v1/profile/confirm", json={})  # Missing CSRF header
    ).status_code == 403


async def test_sql_user_delete_cascades_with_confirmed_profile_while_resume_delete_is_blocked(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify SQL DELETE FROM users cascades cleanly while DELETE FROM resumes is blocked."""
    await SkillRepository(db_session).upsert_taxonomy(load_taxonomy_entries())
    await db_session.commit()

    user_id = await _signup(pg_client, "cascade.sql@example.edu", "Cascade User")
    up = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("cascade.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up.status_code == 201
    resume_id = UUID(up.json()["id"])

    confirm_res = await pg_client.post("/api/v1/profile/confirm", headers=CSRF, json={})
    assert confirm_res.status_code == 200
    profile_id = UUID(confirm_res.json()["profile"]["id"])

    pref_res = await pg_client.put(
        "/api/v1/preferences",
        headers=CSRF,
        json={"opportunity_types": ["internship"], "locations": ["Bangalore"]},
    )
    assert pref_res.status_code == 200

    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)

    # 1. Direct resume deletion at SQL level MUST fail due to confirmed profile FK
    async with bind.begin() as conn:
        with pytest.raises(IntegrityError):
            await conn.execute(text("DELETE FROM resumes WHERE id = :rid"), {"rid": resume_id})

    # 2. Deleting User at SQL level cascades user, resumes, profiles, skills, prefs cleanly
    async with bind.begin() as conn:
        await conn.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": user_id})

    db_session.expire_all()
    assert (
        await db_session.execute(select(func.count(Resume.id)).where(Resume.user_id == user_id))
    ).scalar_one() == 0
    assert (
        await db_session.execute(select(func.count(Profile.id)).where(Profile.user_id == user_id))
    ).scalar_one() == 0
    assert (
        await db_session.execute(
            select(func.count(ProfileSkill.id)).where(ProfileSkill.profile_id == profile_id)
        )
    ).scalar_one() == 0
    assert (
        await db_session.execute(
            select(func.count(Preference.id)).where(Preference.user_id == user_id)
        )
    ).scalar_one() == 0


async def test_preferences_pure_read_defaults_city_normalization_and_idor(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify GET /preferences writes zero rows, PUT normalizes cities, and IDOR holds."""
    user_a = await _signup(pg_client, "prefs.a@example.edu", "Prefs A")

    # Initial GET returns defaults without inserting any DB row
    get1 = await pg_client.get("/api/v1/preferences")
    assert get1.status_code == 200
    body1 = get1.json()
    assert body1["is_saved"] is False
    assert body1["opportunity_types"] == ["internship", "job"]
    assert body1["deadline_reminder_days"] == [3, 1]
    assert body1["digest_time_local"] == "08:00"

    row_count = (
        await db_session.execute(
            select(func.count(Preference.id)).where(Preference.user_id == user_a)
        )
    ).scalar_one()
    assert row_count == 0

    # PUT upserts and normalizes Indian city aliases cleanly
    put1 = await pg_client.put(
        "/api/v1/preferences",
        headers=CSRF,
        json={
            "opportunity_types": ["internship"],
            "desired_roles": ["Software Engineer Intern", "Backend Developer"],
            "locations": ["Bangalore", "blr", "Bombay", "New Delhi", "Surampalem"],
            "remote_ok": True,
            "min_stipend_inr": 25000,
            "min_salary_inr": None,
            "graduation_year": 2029,
            "notification_channels": ["inapp", "email"],
            "digest_time_local": "07:30",
            "deadline_reminder_days": [5, 3, 1],
            "quiet_hours_start": "22:30",
            "quiet_hours_end": "07:00",
        },
    )
    assert put1.status_code == 200
    saved = put1.json()
    assert saved["is_saved"] is True
    assert saved["locations"] == ["Bengaluru", "Mumbai", "Delhi NCR", "Surampalem"]
    assert saved["min_stipend_inr"] == 25000
    assert saved["graduation_year"] == 2029
    assert saved["digest_time_local"] == "07:30"
    assert saved["quiet_hours_start"] == "22:30"

    # Subsequent GET reflects saved state
    get2 = await pg_client.get("/api/v1/preferences")
    assert get2.status_code == 200
    assert get2.json()["is_saved"] is True
    assert get2.json()["locations"] == ["Bengaluru", "Mumbai", "Delhi NCR", "Surampalem"]

    # Audit event logged
    audit_count = (
        await db_session.execute(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.user_id == user_a,
                AuditEvent.event == "preferences_update",
            )
        )
    ).scalar_one()
    assert audit_count == 1

    # User B has clean isolated defaults
    await _signup(pg_client, "prefs.b@example.edu", "Prefs B")
    get_b = await pg_client.get("/api/v1/preferences")
    assert get_b.status_code == 200
    assert get_b.json()["is_saved"] is False
    assert get_b.json()["locations"] == []
