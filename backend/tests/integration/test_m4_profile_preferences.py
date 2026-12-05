"""PostgreSQL integration tests for M4 profile review, confirm, versioning, cascade, and prefs."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from uuid import UUID

import pytest
from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent
from app.db.repositories.skill_repo import SkillRepository
from app.db.session import validate_test_database_name
from app.resume.evidence import MANUAL_SKILL_EVIDENCE_DEFAULT
from app.resume.pii_mask import compute_verhoeff_check_digit
from app.resume.sanitizer import scrub_narrative_text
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

    # Missing expected_updated_at rejected cleanly (422)
    missing_ts_payload = {k: v for k, v in edit_payload.items() if k != "expected_updated_at"}
    assert (
        await pg_client.put("/api/v1/profile", headers=CSRF, json=missing_ts_payload)
    ).status_code == 422

    # Tamper-guard on unchanged skill: client cannot forge evidence/source/confidence
    tampered_payload = {
        **edit_payload,
        "skills": [
            {
                **edit_payload["skills"][0],
                "evidence": "FORGED_EVIDENCE_SHOULD_BE_IGNORED",
                "confidence": 0.99,
            },
            *edit_payload["skills"][1:],
        ],
    }

    # Stale timestamp check fails cleanly with 409
    stale_res = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={**tampered_payload, "expected_updated_at": "2020-01-01T00:00:00Z"},
    )
    assert stale_res.status_code == 409
    assert stale_res.json()["error"]["code"] == "PROFILE_STALE_DRAFT"

    edit_res = await pg_client.put("/api/v1/profile", headers=CSRF, json=tampered_payload)
    assert edit_res.status_code == 200
    edit_body = edit_res.json()
    updated_v1 = edit_body["profile"]
    assert updated_v1["version_number"] == 1  # Edited draft in place without bumping version
    assert updated_v1["confirmed_by_user"] is False
    # Changing profile text clears stale embedding without calling embedder on draft save
    assert updated_v1["has_embedding"] is False
    assert updated_v1["profile"]["contact"]["links"]["portfolio"] == "https://aaravsharma.dev"
    assert "bad" not in updated_v1["profile"]["contact"]["links"]
    assert updated_v1["profile"]["projects"][0]["links"] == [
        "https://github.com/aarav/getswydd-demo"
    ]
    assert "[REDACTED]" in updated_v1["profile"]["summary"]
    assert len(edit_body["warnings"]) >= 2

    skills_by_raw = {s["raw_name"]: s for s in updated_v1["skills"]}
    assert skills_by_raw[first_skill["raw_name"]]["evidence"] == first_skill["evidence"]
    assert skills_by_raw[first_skill["raw_name"]]["confidence"] == first_skill["confidence"]
    assert skills_by_raw[first_skill["raw_name"]]["source"] == first_skill["source"]
    assert skills_by_raw["JS"]["normalized_name"] == "JavaScript"
    assert skills_by_raw["JS"]["skill_id"] is not None
    assert skills_by_raw["JS"]["evidence"] == MANUAL_SKILL_EVIDENCE_DEFAULT
    assert skills_by_raw["JS"]["evidence_found"] is False
    assert skills_by_raw["JS"]["user_confirmed"] is True
    assert skills_by_raw["InternalWorkflowDSL"]["skill_id"] is None
    assert skills_by_raw["InternalWorkflowDSL"]["user_confirmed"] is True
    assert skills_by_raw[second_skill["raw_name"]]["user_confirmed"] is False

    # Confirm draft v1 -> computes embedding on confirm and must NOT blanket-set user_confirmed!
    confirm_res = await pg_client.post(
        "/api/v1/profile/confirm",
        headers=CSRF,
        json={"profile_id": updated_v1["id"]},
    )
    assert confirm_res.status_code == 200
    confirmed_v1 = confirm_res.json()["profile"]
    assert confirmed_v1["confirmed_by_user"] is True
    assert confirmed_v1["is_active"] is True
    assert confirmed_v1["has_embedding"] is True
    confirmed_by_raw = {s["raw_name"]: s for s in confirmed_v1["skills"]}
    assert confirmed_by_raw[first_skill["raw_name"]]["user_confirmed"] is True
    assert confirmed_by_raw["JS"]["user_confirmed"] is True
    assert confirmed_by_raw[second_skill["raw_name"]]["user_confirmed"] is False

    # Linked resume v1 transitioned to confirmed and active
    r1_detail = await pg_client.get(f"/api/v1/resumes/{resume_v1_id}")
    assert r1_detail.json()["status"] == "confirmed"
    assert r1_detail.json()["is_active"] is True

    # Active profile cannot be deleted
    delete_active = await pg_client.delete(
        f"/api/v1/profile/{confirmed_v1['id']}",
        headers=CSRF,
    )
    assert delete_active.status_code == 409
    assert delete_active.json()["error"]["code"] == "PROFILE_CANNOT_DELETE_ACTIVE"

    # Editing an already-confirmed profile forks draft v2 while keeping active v1 intact
    confirmed_skills_payload = [
        {
            "id": sk["id"],
            "name": sk["raw_name"],
            "category": sk["category"],
            "evidence": sk["evidence"],
            "source": sk["source"],
            "confidence": sk["confidence"],
            "user_confirmed": sk["user_confirmed"],
        }
        for sk in confirmed_v1["skills"]
    ]
    # Changing the first skill forces source='explicit' and confidence=1.0
    confirmed_skills_payload[0] = {
        **confirmed_skills_payload[0],
        "name": f"{confirmed_skills_payload[0]['name']} 3",
    }
    fork_res = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={
            **edit_payload,
            "profile_id": confirmed_v1["id"],
            "expected_updated_at": confirmed_v1["updated_at"],
            "summary": "Edited summary for pending draft v2",
            "skills": confirmed_skills_payload,
        },
    )
    assert fork_res.status_code == 200
    draft_v2 = fork_res.json()["profile"]
    assert draft_v2["version_number"] == 2
    assert draft_v2["confirmed_by_user"] is False
    assert draft_v2["is_active"] is False
    assert draft_v2["has_embedding"] is False
    renamed_skill = next(
        s for s in draft_v2["skills"] if s["raw_name"] == confirmed_skills_payload[0]["name"]
    )
    assert renamed_skill["source"] == "explicit"
    assert renamed_skill["confidence"] == 1.0
    assert renamed_skill["user_confirmed"] is True

    # Pending draft already exists -> attempting to edit confirmed v1 directly must return 409
    competing_fork = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={
            **edit_payload,
            "profile_id": confirmed_v1["id"],
            "expected_updated_at": confirmed_v1["updated_at"],
            "skills": [
                {
                    "name": "Docker",
                    "category": "tool",
                    "source": "explicit",
                    "confidence": 1.0,
                    "user_confirmed": True,
                }
            ],
        },
    )
    assert competing_fork.status_code == 409
    assert competing_fork.json()["error"]["code"] == "PROFILE_DRAFT_EXISTS"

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

    # Delete non-active archived confirmed version v3 -> cleans skills, preserves Resume v2
    del_archived = await pg_client.delete(
        f"/api/v1/profile/{draft_v3['id']}",
        headers=CSRF,
    )
    assert del_archived.status_code == 200
    assert del_archived.json()["deleted"] is True

    # Dependent ProfileSkill rows deleted cleanly while Resume v2 & extracted text remain preserved
    assert (
        await db_session.execute(
            select(func.count(ProfileSkill.id)).where(
                ProfileSkill.profile_id == UUID(draft_v3["id"])
            )
        )
    ).scalar_one() == 0
    r2_after = await pg_client.get(f"/api/v1/resumes/{resume_v2_id}")
    assert r2_after.status_code == 200
    assert r2_after.json()["status"] == "parsed"
    assert len(r2_after.json()["extracted_text"]) > 20

    # Active profile stays untouched and deleting again returns 404
    versions_after = (await pg_client.get("/api/v1/profile/versions")).json()
    assert [v["version_number"] for v in versions_after] == [1]
    assert versions_after[0]["is_active"] is True
    assert (
        await pg_client.delete(f"/api/v1/profile/{draft_v3['id']}", headers=CSRF)
    ).status_code == 404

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

    # Reject "remote" inside locations (students must toggle remote_ok instead)
    bad_remote = await pg_client.put(
        "/api/v1/preferences",
        headers=CSRF,
        json={"opportunity_types": ["internship"], "locations": ["Bengaluru", "Remote"]},
    )
    assert bad_remote.status_code == 422


async def test_put_profile_scrubs_dpdp_attributes_and_concurrent_confirm_rate_limits(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Verify DPDP PII stripping on PUT /profile, concurrent confirm safety, and per-user 429."""
    await SkillRepository(db_session).upsert_taxonomy(load_taxonomy_entries())
    await db_session.commit()

    aadhaar_digits = "23412341234" + compute_verhoeff_check_digit("23412341234")
    aadhaar_formatted = f"{aadhaar_digits[:4]} {aadhaar_digits[4:8]} {aadhaar_digits[8:]}"

    user_a = await _signup(pg_client, "security.m4@example.edu", "Security Test")
    up1 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("sec_v1.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up1.status_code == 201

    pdf_v2 = build_single_column_pdf().replace(b"Aarav Sharma", b"Security Test v2")
    up2 = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("sec_v2.pdf", pdf_v2, "application/pdf")},
    )
    assert up2.status_code == 201

    versions = (await pg_client.get("/api/v1/profile/versions")).json()
    assert len(versions) == 2
    p_v2_id, p_v1_id = versions[0]["id"], versions[1]["id"]
    draft_v2 = (await pg_client.get("/api/v1/profile/draft")).json()

    # Inject DOB, caste, Aadhaar across narrative/education/experience/projects/skills
    injected = {
        "profile_id": draft_v2["id"],
        "expected_updated_at": draft_v2["updated_at"],
        "contact": {
            "full_name": "Security Test",
            "email": "security.m4@example.edu",
            "phone": "+919876543210",
            "location": "Bengaluru",
            "links": {},
        },
        "summary": f"DOB: 2002-05-01 | Caste: OBC | Aadhaar {aadhaar_formatted}",
        "education": [
            {
                "institution": "NIT Bengaluru Caste: General",
                "degree": "B.Tech DOB: 2002-05-01",
                "field_of_study": "CSE",
                "start_year": 2022,
                "end_year": 2026,
                "grade": f"CGPA 8.9 Aadhaar {aadhaar_formatted}",
            }
        ],
        "experience": [
            {
                "company": "Acme India",
                "role": "Intern Caste: SC",
                "start": "2025-05",
                "end": "2025-07",
                "summary": [f"Handled systems Aadhaar {aadhaar_formatted} DOB: 2002-05-01"],
                "skills_used": ["Python"],
            }
        ],
        "projects": [
            {
                "name": "ProjX",
                "description": f"Built FastAPI tool DOB: 2002-05-01 Aadhaar {aadhaar_formatted}",
                "tech": ["FastAPI"],
                "links": [],
            }
        ],
        "skills": [
            {
                "name": "Python",
                "category": "language",
                "evidence": f"Used Python Aadhaar {aadhaar_formatted} Caste: OBC",
                "source": "explicit",
                "confidence": 1.0,
                "user_confirmed": True,
            }
        ],
        "certifications": [f"AWS Cert Caste: EWS {aadhaar_formatted}"],
        "achievements": ["Winner SIH DOB: 2002-05-01"],
        "languages_spoken": ["English"],
        "inferred_seniority": "student",
        "target_roles_suggested": ["Backend Intern"],
    }
    put_res = await pg_client.put("/api/v1/profile", headers=CSRF, json=injected)
    assert put_res.status_code == 200
    assert put_res.json()["warnings"]

    persisted_row = (
        await db_session.execute(select(Profile).where(Profile.id == UUID(draft_v2["id"])))
    ).scalar_one()
    persisted_skills = (
        (
            await db_session.execute(
                select(ProfileSkill.evidence).where(ProfileSkill.profile_id == UUID(draft_v2["id"]))
            )
        )
        .scalars()
        .all()
    )
    combined_blob = (
        f"{persisted_row.profile_json} {persisted_row.profile_text} {' '.join(persisted_skills)}"
    )
    assert "2002-05-01" not in combined_blob
    assert "OBC" not in combined_blob
    assert "Caste: SC" not in combined_blob
    assert aadhaar_digits not in combined_blob
    assert aadhaar_formatted not in combined_blob

    # Concurrent POST /profile/confirm never violates uq_profiles_one_active_per_user
    c1, c2 = await asyncio.gather(
        pg_client.post("/api/v1/profile/confirm", headers=CSRF, json={"profile_id": p_v1_id}),
        pg_client.post("/api/v1/profile/confirm", headers=CSRF, json={"profile_id": p_v2_id}),
    )
    assert c1.status_code == 200
    assert c2.status_code == 200

    db_session.expire_all()
    active_profiles = (
        (
            await db_session.execute(
                select(Profile).where(Profile.user_id == user_a, Profile.is_active.is_(True))
            )
        )
        .scalars()
        .all()
    )
    active_resumes = (
        (
            await db_session.execute(
                select(Resume).where(Resume.user_id == user_a, Resume.is_active.is_(True))
            )
        )
        .scalars()
        .all()
    )
    assert len(active_profiles) == 1
    assert len(active_resumes) == 1
    assert active_profiles[0].resume_id == active_resumes[0].id

    # Per-user rate limit: User A used 2/10 confirm calls; 9 more hit 429 on 11th total
    hit_429 = False
    for _ in range(10):
        resp = await pg_client.post(
            "/api/v1/profile/confirm",
            headers=CSRF,
            json={"profile_id": str(active_profiles[0].id)},
        )
        if resp.status_code == 429:
            hit_429 = True
            assert resp.json()["error"]["code"] == "RATE_LIMITED"
            break
        assert resp.status_code == 200
    assert hit_429

    # User B on the exact same client IP MUST NOT be blocked by User A's per-user limit
    await _signup(pg_client, "ratelimit.b@example.edu", "Rate Limit B")
    up_b = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("user_b.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up_b.status_code == 201
    confirm_b = await pg_client.post("/api/v1/profile/confirm", headers=CSRF, json={})
    assert confirm_b.status_code == 200
    limiter.reset()


async def test_put_profile_rejects_3mb_and_oversized_fields_with_linear_sanitizer(
    pg_client: AsyncClient,
) -> None:
    """Reject 3 MB PUT /profile cleanly pre-parse, enforce field bounds, and stay O(n) at 80 KB."""
    limiter.reset()
    # 1. Pathological 80 KB sanitizer inputs must run in linear sub-second time (previously ~23s!)
    for sample in (
        ("user.name.domain." * 4800)[:80_000],
        ("a@" * 40_000)[:80_000],
        ("1-" * 40_000)[:80_000],
    ):
        t0 = time.perf_counter()
        scrub_narrative_text(sample)
        assert (time.perf_counter() - t0) < 0.50

    await _signup(pg_client, "dos.guard@example.edu", "DoS Guard")
    up = await pg_client.post(
        "/api/v1/resumes",
        headers=CSRF,
        files={"file": ("dos.pdf", build_single_column_pdf(), "application/pdf")},
    )
    assert up.status_code == 201
    draft = (await pg_client.get("/api/v1/profile")).json()

    # 2. ~3 MB PUT /api/v1/profile payload must be rejected immediately with 413 pre-parse!
    huge_body = json.dumps(
        {
            "profile_id": draft["id"],
            "expected_updated_at": draft["updated_at"],
            "contact": draft["profile"]["contact"],
            "summary": "a" * (3 * 1024 * 1024),
        }
    ).encode("utf-8")
    t_http0 = time.perf_counter()
    res_413 = await pg_client.put(
        "/api/v1/profile",
        headers={**CSRF, "Content-Type": "application/json"},
        content=huge_body,
    )
    assert res_413.status_code == 413
    assert res_413.json()["error"]["code"] == "PROFILE_PAYLOAD_TOO_LARGE"
    assert (time.perf_counter() - t_http0) < 1.0

    # 3. Under 256 KB but exceeding field or list bounds returns clean 422 Pydantic error
    res_422_str = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={
            "profile_id": draft["id"],
            "expected_updated_at": draft["updated_at"],
            "contact": draft["profile"]["contact"],
            "summary": "x" * 5000,
        },
    )
    assert res_422_str.status_code == 422

    res_422_list = await pg_client.put(
        "/api/v1/profile",
        headers=CSRF,
        json={
            "profile_id": draft["id"],
            "expected_updated_at": draft["updated_at"],
            "contact": draft["profile"]["contact"],
            "certifications": [f"Cert {i}" for i in range(35)],
        },
    )
    assert res_422_list.status_code == 422
    limiter.reset()
