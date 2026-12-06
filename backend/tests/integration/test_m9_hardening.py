"""PostgreSQL integration tests for M9 privacy, deletion, RFC 8058, retention, and security."""

import io
import zipfile
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

from app.core.config import get_settings
from app.core.security import CSRF_HEADER_NAME, create_unsubscribe_token
from app.db.models.job import Job, JobSource
from app.db.models.match import Match, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile
from app.db.models.resume import Resume
from app.db.models.user import AuditEvent, AuthToken, User
from app.db.repositories.match_repo import MatchRepository
from app.notifications.channels.email import EmailChannel
from app.notifications.rules import run_notification_rules
from app.services.retention_service import RetentionService
from app.storage.local import LocalDiskStorage
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from tests.fixtures.resume_builders import build_single_column_pdf


def _factory_for(db_session: AsyncSession) -> tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    bind = db_session.bind
    assert isinstance(bind, AsyncEngine)
    return bind, async_sessionmaker(bind=bind, expire_on_commit=False, autoflush=False)


async def _signup_user(
    client: AsyncClient, *, email: str, password: str = "StrongPass#123"
) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/signup",
        json={
            "email": email,
            "password": password,
            "full_name": "Hero Student",
            "consent_accepted": True,
        },
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert resp.status_code == 201, resp.text
    return cast(dict[str, str], resp.json()["user"])


async def _login_user(client: AsyncClient, *, email: str, password: str = "StrongPass#123") -> None:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert resp.status_code == 200, resp.text


async def test_export_and_delete_me_with_password_reauth_and_rate_limit(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    """Verify /me/export completeness/redaction and /me DELETE re-auth, cascade, and limit."""
    _, db_factory = _factory_for(db_session)
    email = f"m9-acct-{uuid4().hex[:6]}@gmail.com"
    user_data = await _signup_user(pg_client, email=email)
    user_id = UUID(user_data["id"])

    # Upload real fixture PDF so storage file + resume row exist
    pdf_bytes = build_single_column_pdf()
    up = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("hero_cv.pdf", pdf_bytes, "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert up.status_code == 201, up.text

    # Seed confirmed profile, preference, job, match, status, notification
    async with db_factory() as db, db.begin():
        resume = (await db.execute(select(Resume).where(Resume.user_id == user_id))).scalar_one()
        storage_key = resume.storage_key
        storage_file = tmp_path / "storage" / storage_key
        assert storage_file.exists()

        prof = (
            await db.execute(select(Profile).where(Profile.user_id == user_id))
        ).scalar_one_or_none()
        if prof is None:
            prof = Profile(
                user_id=user_id,
                resume_id=resume.id,
                version_number=1,
                generation_key=f"gen-{uuid4()}",
                profile_json={"skills": ["Python"], "graduation_year": 2028},
                profile_text="B.Tech CS student skilled in Python.",
                confirmed_by_user=True,
                confirmed_at=datetime.now(UTC),
                is_active=True,
            )
            db.add(prof)
            await db.flush()
        else:
            prof.confirmed_by_user = True
            prof.confirmed_at = datetime.now(UTC)
            prof.is_active = True
        db.add(Preference(user_id=user_id, desired_roles=["Backend Intern"]))

        src = JobSource(
            name=f"m9-src-{uuid4().hex[:6]}",
            kind="greenhouse",
            base_url="https://boards.example.com",
            enabled=True,
        )
        db.add(src)
        await db.flush()
        job = Job(
            source_id=src.id,
            external_id="j-m9-1",
            canonical_key=f"ck-{uuid4()}",
            title="Software Engineer Intern",
            company="Acme",
            opportunity_type="internship",
            description_text="Detailed role description " * 30,
            apply_url="https://boards.example.com/jobs/1",
            content_hash="h-m9-1",
        )
        db.add(job)
        await db.flush()

        db.add(
            Match(
                user_id=user_id,
                profile_id=prof.id,
                job_id=job.id,
                skill_overlap_score=80.0,
                candidate_score=80.0,
                final_score=80.0,
                priority="good_fit",
            )
        )
        db.add(UserJobStatus(user_id=user_id, job_id=job.id, status="saved"))
        db.add(
            Notification(
                user_id=user_id,
                job_id=job.id,
                kind="new_strong_match",
                channel="inapp",
                dedupe_key=f"m9-exp-{uuid4()}",
                status="sent",
                sent_at=datetime.now(UTC),
            )
        )

    # 1. GET /api/v1/me/export
    exp = await pg_client.get("/api/v1/me/export")
    assert exp.status_code == 200, exp.text
    assert 'attachment; filename="getswydd-export-' in exp.headers.get("Content-Disposition", "")
    assert "no-store" in exp.headers.get("Cache-Control", "")
    exported = exp.json()
    assert exported["user"]["email"] == email
    assert "password_hash" not in exported["user"]
    assert "failed_logins" not in exported["user"]
    assert len(exported["resumes"]) == 1
    assert "storage_key" not in exported["resumes"][0]
    assert len(exported["profiles"]) == 1
    assert len(exported["job_statuses"]) == 1
    assert len(exported["matches"]) == 1
    assert len(exported["notifications"]) == 1

    # 2. DELETE /api/v1/me with wrong confirmation rejected cleanly
    bad_conf = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "StrongPass#123", "confirmation": "nope"},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert bad_conf.status_code == 422

    # 3. DELETE /api/v1/me with wrong password rejected cleanly and preserves data
    wrong_pw = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "WrongPassword999", "confirmation": "DELETE"},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert wrong_pw.status_code == 401
    assert wrong_pw.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert storage_file.exists()

    still_there = await pg_client.get("/api/v1/me")
    assert still_there.status_code == 200

    # 4. Valid DELETE /api/v1/me cascades DB + removes disk binary + clears cookies
    ok_del = await pg_client.request(
        "DELETE",
        "/api/v1/me",
        json={"password": "StrongPass#123", "confirmation": "DELETE"},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert ok_del.status_code == 200, ok_del.text
    assert not storage_file.exists()

    after_me = await pg_client.get("/api/v1/me")
    assert after_me.status_code == 401

    async with db_factory() as db:
        assert (
            await db.execute(select(User).where(User.id == user_id))
        ).scalar_one_or_none() is None
        assert (await db.execute(select(Resume).where(Resume.user_id == user_id))).first() is None
        assert (await db.execute(select(Profile).where(Profile.user_id == user_id))).first() is None
        assert (await db.execute(select(Match).where(Match.user_id == user_id))).first() is None
        assert (
            await db.execute(select(UserJobStatus).where(UserJobStatus.user_id == user_id))
        ).first() is None
        assert (
            await db.execute(select(Notification).where(Notification.user_id == user_id))
        ).first() is None
        assert (
            await db.execute(select(AuthToken).where(AuthToken.user_id == user_id))
        ).first() is None
        del_audit = (
            await db.execute(select(AuditEvent).where(AuditEvent.event == "account_deleted"))
        ).scalar_one_or_none()
        assert del_audit is not None
        assert del_audit.user_id is None


async def test_delete_me_rate_limit_enforced(pg_client: AsyncClient) -> None:
    """Repeated wrong-password DELETE /api/v1/me hits 5/15m rate limit."""
    email = f"m9-rl-{uuid4().hex[:6]}@gmail.com"
    await _signup_user(pg_client, email=email)
    statuses: list[int] = []
    for _ in range(6):
        resp = await pg_client.request(
            "DELETE",
            "/api/v1/me",
            json={"password": "WrongPassword", "confirmation": "DELETE"},
            headers={CSRF_HEADER_NAME: "GetSwydd"},
        )
        statuses.append(resp.status_code)
    assert statuses[:5] == [401, 401, 401, 401, 401]
    assert statuses[5] == 429


async def test_cross_user_idor_matrix(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Prove User B cannot access User A's resume, profile, prefs, matches, saved, or notifs."""
    _, db_factory = _factory_for(db_session)
    email_a = f"m9-idor-a-{uuid4().hex[:6]}@gmail.com"
    u_a = await _signup_user(pg_client, email=email_a)
    uid_a = UUID(u_a["id"])
    pdf_bytes = build_single_column_pdf()
    up_a = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("hero_cv.pdf", pdf_bytes, "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert up_a.status_code == 201
    resume_a_id = up_a.json()["id"]

    await pg_client.put(
        "/api/v1/preferences",
        json={"desired_roles": ["SecretRoleA"], "locations": ["Pune"]},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )

    async with db_factory() as db, db.begin():
        prof_a = (await db.execute(select(Profile).where(Profile.user_id == uid_a))).scalar_one()
        prof_a.confirmed_by_user = True
        prof_a.confirmed_at = datetime.now(UTC)
        prof_a.is_active = True
        src = JobSource(
            name=f"idor-src-{uuid4().hex[:6]}",
            kind="greenhouse",
            base_url="https://boards.example.com",
            enabled=True,
        )
        db.add(src)
        await db.flush()
        job = Job(
            source_id=src.id,
            external_id="idor-j-1",
            canonical_key=f"idor-ck-{uuid4()}",
            title="IDOR Test Role",
            company="PrivateCorp",
            opportunity_type="internship",
            description_text="Detailed role description " * 30,
            apply_url="https://boards.example.com/jobs/1",
            content_hash="h-idor-1",
        )
        db.add(job)
        await db.flush()
        db.add(
            Match(
                user_id=uid_a,
                profile_id=prof_a.id,
                job_id=job.id,
                skill_overlap_score=78.0,
                candidate_score=78.0,
                final_score=78.0,
                priority="good_fit",
            )
        )
        db.add(UserJobStatus(user_id=uid_a, job_id=job.id, status="saved"))
        notif_a = Notification(
            user_id=uid_a,
            job_id=job.id,
            kind="new_strong_match",
            channel="inapp",
            dedupe_key=f"idor-notif-{uuid4()}",
            status="sent",
            sent_at=datetime.now(UTC),
        )
        db.add(notif_a)
        await db.flush()
        notif_a_id = notif_a.id

    run_a = await pg_client.post(
        "/api/v1/matches/refresh",
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert run_a.status_code == 202
    run_a_id = run_a.json()["run_id"]

    # Sign up & switch session to User B
    email_b = f"m9-idor-b-{uuid4().hex[:6]}@gmail.com"
    await _signup_user(pg_client, email=email_b)

    # 1. Resumes IDOR
    for method, url in (
        ("GET", f"/api/v1/resumes/{resume_a_id}"),
        ("POST", f"/api/v1/resumes/{resume_a_id}/activate"),
        ("DELETE", f"/api/v1/resumes/{resume_a_id}"),
    ):
        resp = await pg_client.request(method, url, headers={CSRF_HEADER_NAME: "GetSwydd"})
        assert resp.status_code == 404

    # 2. Profile isolation
    assert (await pg_client.get("/api/v1/profile")).status_code == 404
    assert (await pg_client.get("/api/v1/profile/versions")).json() == []

    # 3. Preferences isolation
    pref_b = await pg_client.get("/api/v1/preferences")
    assert pref_b.status_code == 200
    assert "SecretRoleA" not in pref_b.json()["desired_roles"]

    # 4. Match run & match feed isolation
    assert (await pg_client.get(f"/api/v1/matches/refresh/{run_a_id}")).status_code == 404
    assert (await pg_client.get("/api/v1/matches")).json()["items"] == []

    # 5. Saved job & job detail status isolation
    assert (await pg_client.get("/api/v1/jobs/saved")).json()["items"] == []
    detail_b = await pg_client.get(f"/api/v1/jobs/{job.id}")
    assert detail_b.status_code == 200
    assert detail_b.json()["user_status"] == "new"
    assert detail_b.json()["match"] is None

    # 6. Notifications IDOR
    assert (await pg_client.get("/api/v1/notifications")).json()["items"] == []
    assert (
        await pg_client.post(
            f"/api/v1/notifications/{notif_a_id}/read",
            headers={CSRF_HEADER_NAME: "GetSwydd"},
        )
    ).status_code == 404

    # 7. Export isolation
    exp_b = await pg_client.get("/api/v1/me/export")
    assert exp_b.status_code == 200
    assert exp_b.json()["user"]["email"] == email_b
    assert exp_b.json()["resumes"] == []
    assert exp_b.json()["matches"] == []
    assert exp_b.json()["notifications"] == []


async def test_upload_abuse_suite(pg_client: AsyncClient) -> None:
    """Reject spoofed magic bytes, polyglot, traversal, zip-bomb DOCX, empty & oversized files."""
    email = f"m9-up-{uuid4().hex[:6]}@gmail.com"
    await _signup_user(pg_client, email=email)
    pdf_bytes = build_single_column_pdf()

    # 1. Path traversal filename sanitized cleanly on valid upload
    trav = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("../../etc/passwd/../../hero.pdf", pdf_bytes, "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert trav.status_code == 201
    assert "/" not in trav.json()["original_filename"]
    assert "\\" not in trav.json()["original_filename"]

    # 2. Fake PDF magic bytes (PE/MZ executable header)
    fake_pdf = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("evil.pdf", b"MZ\x90\x00not-a-pdf", "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert fake_pdf.status_code == 422

    # 3. Polyglot HTML/JS disguised as PDF + mismatched image/png MIME
    polyglot = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("poly.pdf", b"<html><script>alert(1)</script></html>", "image/png")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert polyglot.status_code == 422

    # 4. Disallowed extension (.sh)
    bad_ext = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("script.sh", b"#!/bin/sh\nrm -rf /", "text/plain")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert bad_ext.status_code == 422

    # 5. Corrupt ZIP disguised as .docx
    bad_docx = await pg_client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "fake.docx",
                b"PK\x03\x04corrupt-zip-payload",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert bad_docx.status_code == 422

    # 6. ZIP-bomb .docx (small compressed payload expanding >25 MB uncompressed limit)
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("word/document.xml", "<w:document/>")
        zf.writestr("word/padding.txt", "A" * (26 * 1024 * 1024))
    zip_bomb = await pg_client.post(
        "/api/v1/resumes",
        files={
            "file": (
                "bomb.docx",
                bomb_buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert zip_bomb.status_code == 422
    assert zip_bomb.json()["error"]["code"] == "RESUME_CORRUPT"

    # 7. Empty 0-byte upload
    empty_up = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("empty.pdf", b"", "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert empty_up.status_code == 422

    # 8. Oversized upload exceeding max_upload_mb (5 MB) rejected with 413
    oversized = await pg_client.post(
        "/api/v1/resumes",
        files={"file": ("huge.pdf", b"%PDF-1.4\n" + (b"X" * (6 * 1024 * 1024)), "application/pdf")},
        headers={CSRF_HEADER_NAME: "GetSwydd"},
    )
    assert oversized.status_code == 413


async def test_rfc8058_get_safe_and_post_unsubscribes(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    _stub_smtp_delivery: list[dict[str, Any]],
) -> None:
    """GET unsubscribe renders confirmation without mutating; POST disables email only."""
    _, db_factory = _factory_for(db_session)
    settings = get_settings()
    email = f"m9-unsub-{uuid4().hex[:6]}@gmail.com"
    u = await _signup_user(pg_client, email=email)
    uid = UUID(u["id"])

    async with db_factory() as db, db.begin():
        user = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        user.email_verified = True
        sample_notif = Notification(
            user_id=uid,
            job_id=None,
            kind="daily_digest",
            channel="email",
            dedupe_key=f"m9-unsub-eml-{uuid4()}",
            payload_json={"digest_date": date.today().isoformat(), "matches": [], "deadlines": []},
            status="pending",
        )
        res = await EmailChannel(settings).send(sample_notif, user)
        assert res.status == "sent"

    assert len(_stub_smtp_delivery) >= 1
    last_msg = cast(EmailMessage, _stub_smtp_delivery[-1]["message"])
    assert "List-Unsubscribe-Post" in last_msg
    assert last_msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "/api/v1/notifications/unsubscribe?token=" in str(last_msg["List-Unsubscribe"])

    token = create_unsubscribe_token(uid, settings=settings)

    # 1. GET must NEVER change state (prefetch/scanner safety)
    get_resp = await pg_client.get(f"/api/v1/notifications/unsubscribe?token={token}")
    assert get_resp.status_code == 200
    assert "method='post'" in get_resp.text.lower() or 'method="post"' in get_resp.text.lower()

    async with db_factory() as db:
        pref = (
            await db.execute(select(Preference).where(Preference.user_id == uid))
        ).scalar_one_or_none()
        assert pref is None  # Nothing created or mutated on GET

    # 2. Tampered token rejected
    bad_post = await pg_client.post(
        f"/api/v1/notifications/unsubscribe?token={token[:-3]}zzz",
        data={"List-Unsubscribe": "One-Click"},
    )
    assert bad_post.status_code == 401

    # 3. Valid RFC 8058 POST without X-Requested-With or cookies succeeds cleanly
    post_resp = await pg_client.post(
        f"/api/v1/notifications/unsubscribe?token={token}",
        data={"List-Unsubscribe": "One-Click"},
    )
    assert post_resp.status_code == 200

    async with db_factory() as db:
        pref = (await db.execute(select(Preference).where(Preference.user_id == uid))).scalar_one()
        assert pref.notification_channels == ["inapp"]
        assert "email" not in pref.notification_channels
        ev = (
            await db.execute(
                select(AuditEvent).where(
                    AuditEvent.user_id == uid, AuditEvent.event == "email_unsubscribed"
                )
            )
        ).scalar_one_or_none()
        assert ev is not None


async def test_sparse_listing_never_creates_strong_match_notification(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Even if a sparse match reaches notification rules, no strong-match alert is created."""
    _, db_factory = _factory_for(db_session)
    settings = get_settings()
    email = f"m9-sparse-n-{uuid4().hex[:6]}@gmail.com"
    u = await _signup_user(pg_client, email=email)
    uid = UUID(u["id"])
    now_utc = datetime.now(UTC)

    async with db_factory() as db, db.begin():
        user = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        user.email_verified = True
        user.notification_baseline_at = now_utc - timedelta(hours=2)

        r = Resume(
            user_id=uid,
            storage_key=f"sp/{uid}.pdf",
            original_filename="r.pdf",
            mime_type="application/pdf",
            size_bytes=200,
            file_sha256=uuid4().hex.ljust(64, "0")[:64],
            version_number=1,
            is_active=True,
            status="confirmed",
        )
        db.add(r)
        await db.flush()
        p = Profile(
            user_id=uid,
            resume_id=r.id,
            version_number=1,
            generation_key=f"sp-{uuid4()}",
            profile_json={"skills": ["Python"]},
            profile_text="Python",
            confirmed_by_user=True,
            confirmed_at=now_utc - timedelta(hours=3),
            is_active=True,
        )
        db.add(p)
        src = JobSource(
            name=f"sp-src-{uuid4().hex[:6]}",
            kind="adzuna",
            base_url="https://api.adzuna.com",
            enabled=True,
        )
        db.add(src)
        await db.flush()

        sparse_job = Job(
            source_id=src.id,
            external_id="sp-1",
            canonical_key=f"sp-{uuid4()}",
            title="Python Intern",
            company="TinyAdzuna",
            opportunity_type="internship",
            description_text="Brief snippet only…",
            source_attribution="Jobs by Adzuna",
            required_skills=["Python"],
            preferred_skills=[],
            apply_url="https://example.com/sp-1",
            content_hash="sp-h-1",
        )
        db.add(sparse_job)
        await db.flush()

        # Deliberately mark good_fit=62 to prove rules also exclude sparse listings.
        m = Match(
            user_id=uid,
            profile_id=p.id,
            job_id=sparse_job.id,
            skill_overlap_score=62.0,
            candidate_score=62.0,
            final_score=62.0,
            priority="good_fit",
            created_at=now_utc - timedelta(minutes=5),
        )
        db.add(m)

    summary = await run_notification_rules(
        db_factory,
        settings=settings,
        user_id=uid,
        now_utc=now_utc,
    )
    assert summary.queued_total == 0
    async with db_factory() as db:
        rows = (await db.execute(select(Notification).where(Notification.user_id == uid))).all()
        assert rows == []


async def test_retention_cleanup_and_test_email_domain_skip(
    pg_client: AsyncClient,
    db_session: AsyncSession,
    tmp_path: Path,
) -> None:
    """Verify 30d/90d retention preservation rules and non-prod synthetic domain skip."""
    _, db_factory = _factory_for(db_session)
    settings = get_settings().model_copy(update={"storage_path": str(tmp_path / "storage")})
    storage = LocalDiskStorage(tmp_path / "storage")

    real_email = f"m9-real-{uuid4().hex[:6]}@gmail.com"
    edu_email = f"m9-edu-{uuid4().hex[:6]}@example.edu"
    com_email = f"m9-com-{uuid4().hex[:6]}@example.com"
    await _signup_user(pg_client, email=real_email)
    await _signup_user(pg_client, email=edu_email)
    await _signup_user(pg_client, email=com_email)

    now_utc = datetime.now(UTC)
    old_35d = now_utc - timedelta(days=35)
    old_95d = now_utc - timedelta(days=95)
    expired_key = "ret/expired.pdf"
    kept_key = "ret/active.pdf"
    await storage.save(expired_key, b"%PDF-1.4\nexpired")
    await storage.save(kept_key, b"%PDF-1.4\nactive")

    async with db_factory() as db, db.begin():
        real_u = (await db.execute(select(User).where(User.email == real_email))).scalar_one()
        edu_u = (await db.execute(select(User).where(User.email == edu_email))).scalar_one()
        com_u = (await db.execute(select(User).where(User.email == com_email))).scalar_one()

        src = JobSource(
            name=f"ret-src-{uuid4().hex[:6]}",
            kind="greenhouse",
            base_url="https://boards.example.com",
            enabled=True,
        )
        db.add(src)
        await db.flush()
        j_saved = Job(
            source_id=src.id,
            external_id="r-saved",
            canonical_key=f"r1-{uuid4()}",
            title="Saved Job",
            company="CorpA",
            opportunity_type="internship",
            description_text="Description " * 50,
            apply_url="https://example.com/saved",
            content_hash="h-s",
        )
        j_old = Job(
            source_id=src.id,
            external_id="r-old",
            canonical_key=f"r2-{uuid4()}",
            title="Old Match Job",
            company="CorpB",
            opportunity_type="internship",
            description_text="Description " * 50,
            apply_url="https://example.com/old",
            content_hash="h-o",
        )
        db.add_all([j_saved, j_old])
        await db.flush()

        # Confirmed active resumes for all 3 users (for skip-domain check)
        confirmed_map: dict[UUID, Profile] = {}
        for idx, u in enumerate((real_u, edu_u, com_u)):
            r = Resume(
                user_id=u.id,
                storage_key=kept_key if idx == 0 else f"ret/u{idx}.pdf",
                original_filename="active.pdf",
                mime_type="application/pdf",
                size_bytes=120,
                file_sha256=uuid4().hex.ljust(64, "0")[:64],
                version_number=1,
                is_active=True,
                status="confirmed",
            )
            db.add(r)
            await db.flush()
            p = Profile(
                user_id=u.id,
                resume_id=r.id,
                version_number=1,
                generation_key=f"act-{u.id}",
                profile_json={"skills": ["Python"]},
                profile_text="Python",
                confirmed_by_user=True,
                confirmed_at=now_utc,
                is_active=True,
            )
            db.add(p)
            confirmed_map[u.id] = p

        # Unconfirmed 35d-old inactive resume + draft profile for real_u (must purge cleanly)
        stale_res = Resume(
            user_id=real_u.id,
            storage_key=expired_key,
            original_filename="stale.pdf",
            mime_type="application/pdf",
            size_bytes=120,
            file_sha256=uuid4().hex.ljust(64, "0")[:64],
            version_number=2,
            is_active=False,
            status="parsed",
            uploaded_at=old_35d,
            updated_at=old_35d,
        )
        db.add(stale_res)
        await db.flush()
        db.add(
            Profile(
                user_id=real_u.id,
                resume_id=stale_res.id,
                version_number=2,
                generation_key=f"draft-{uuid4()}",
                profile_json={},
                profile_text="Draft",
                confirmed_by_user=False,
                is_active=False,
                created_at=old_35d,
                updated_at=old_35d,
            )
        )

        # Two 95d-old matches: one saved (preserve), one unsaved (purge)
        db.add(
            Match(
                user_id=real_u.id,
                profile_id=confirmed_map[real_u.id].id,
                job_id=j_saved.id,
                skill_overlap_score=70.0,
                candidate_score=70.0,
                final_score=70.0,
                priority="good_fit",
                created_at=old_95d,
                updated_at=old_95d,
            )
        )
        db.add(
            Match(
                user_id=real_u.id,
                profile_id=confirmed_map[real_u.id].id,
                job_id=j_old.id,
                skill_overlap_score=65.0,
                candidate_score=65.0,
                final_score=65.0,
                priority="good_fit",
                created_at=old_95d,
                updated_at=old_95d,
            )
        )
        db.add(UserJobStatus(user_id=real_u.id, job_id=j_saved.id, status="saved"))
        db.add(
            Notification(
                user_id=real_u.id,
                job_id=j_old.id,
                kind="new_strong_match",
                channel="email",
                dedupe_key=f"ret-notif-{uuid4()}",
                status="sent",
                sent_at=old_95d,
                created_at=old_95d,
            )
        )

    # 1. Verify synthetic domain skip filter
    async with db_factory() as db:
        repo = MatchRepository(db)
        filtered = await repo.list_active_confirmed_user_ids(
            skip_email_domains=settings.match_skip_test_email_domains
        )
        all_users = await repo.list_active_confirmed_user_ids(skip_email_domains=None)
        assert real_u.id in filtered
        assert edu_u.id not in filtered
        assert com_u.id not in filtered
        assert {real_u.id, edu_u.id, com_u.id}.issubset(set(all_users))

    # 2. Verify RetentionService purge
    ret_summary = await RetentionService(
        session_factory=db_factory,
        settings=settings,
        storage=storage,
    ).cleanup_retention(now_utc=now_utc)
    assert ret_summary.unconfirmed_resumes_deleted == 1
    assert ret_summary.unconfirmed_files_removed == 1
    assert ret_summary.old_matches_deleted == 1
    assert ret_summary.old_notifications_deleted == 1
    assert not await storage.exists(expired_key)
    assert await storage.exists(kept_key)

    async with db_factory() as db:
        remaining_matches = (
            (await db.execute(select(Match.job_id).where(Match.user_id == real_u.id)))
            .scalars()
            .all()
        )
        assert remaining_matches == [j_saved.id]
