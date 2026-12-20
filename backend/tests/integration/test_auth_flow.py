"""PostgreSQL integration tests for auth, consent, cookies, grace rotation, and /me."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID

from app.core.security import hash_token
from app.db.models.user import AuthToken, User
from app.services.email_service import EmailService
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

CSRF = {"X-Requested-With": "GetSwydd"}


def _parse_set_cookies(res: Response) -> dict[str, str]:
    """Extract raw Set-Cookie header strings keyed by cookie name."""
    out: dict[str, str] = {}
    for raw in res.headers.get_list("set-cookie"):
        name = raw.split("=", 1)[0].strip()
        out[name] = raw
    return out


async def test_signup_consent_cookies_and_duplicate_409(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Signup requires consent, sets path-scoped refresh cookie, and rejects duplicates."""
    bad = await pg_client.post(
        "/api/v1/auth/signup",
        headers=CSRF,
        json={
            "email": "aarav@pesu.edu",
            "password": "Password123!",
            "full_name": "Aarav Sharma",
            "consent_accepted": False,
        },
    )
    assert bad.status_code == 422

    # SMTP failure in BackgroundTasks must NOT fail signup
    with patch("aiosmtplib.send", new=AsyncMock(side_effect=ConnectionRefusedError("down"))):
        res = await pg_client.post(
            "/api/v1/auth/signup",
            headers=CSRF,
            json={
                "email": "Aarav@pesu.edu",
                "password": "Password123!",
                "full_name": "Aarav Sharma",
                "consent_accepted": True,
            },
        )
    assert res.status_code == 201
    data = res.json()
    assert data["user"]["email"] == "aarav@pesu.edu"
    assert data["user"]["email_verified"] is False
    assert data["user"]["consent_version"] == "2026-12-15-v3"

    cookies = _parse_set_cookies(res)
    assert "HttpOnly" in cookies["access_token"]
    assert "Path=/" in cookies["access_token"]
    assert "HttpOnly" in cookies["refresh_token"]
    assert "Path=/api/v1/auth" in cookies["refresh_token"]
    assert cookies["has_session"].startswith("has_session=1;")

    dup = await pg_client.post(
        "/api/v1/auth/signup",
        headers=CSRF,
        json={
            "email": "aarav@pesu.edu",
            "password": "Password123!",
            "full_name": "Aarav Duplicate",
            "consent_accepted": True,
        },
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "EMAIL_EXISTS"

    user_row = (
        await db_session.execute(select(User).where(User.email == "aarav@pesu.edu"))
    ).scalar_one()
    assert user_row.consent_at is not None


async def test_csrf_rejected_on_auth_mutations(pg_client: AsyncClient) -> None:
    """Login, signup, forgot-password, and reset-password require X-Requested-With."""
    for path, body in [
        ("/api/v1/auth/login", {"email": "a@b.com", "password": "Password123!"}),
        (
            "/api/v1/auth/signup",
            {
                "email": "a@b.com",
                "password": "Password123!",
                "full_name": "A B",
                "consent_accepted": True,
            },
        ),
        ("/api/v1/auth/forgot-password", {"email": "a@b.com"}),
        ("/api/v1/auth/reset-password", {"token": "x" * 24, "new_password": "Password123!"}),
    ]:
        res = await pg_client.post(path, json=body)
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "CSRF_FAILED"


async def test_login_uniform_error_and_lockout(pg_client: AsyncClient) -> None:
    """Unknown email and wrong password return same 401; 5 failures lock account."""
    with patch("aiosmtplib.send", new=AsyncMock()):
        await pg_client.post(
            "/api/v1/auth/signup",
            headers=CSRF,
            json={
                "email": "neha@college.ac.in",
                "password": "ValidPassword99!",
                "full_name": "Neha Verma",
                "consent_accepted": True,
            },
        )

    unknown_res = await pg_client.post(
        "/api/v1/auth/login",
        headers=CSRF,
        json={"email": "nobody@college.ac.in", "password": "WrongPassword1!"},
    )
    assert unknown_res.status_code == 401
    assert unknown_res.json()["error"] == {
        "code": "INVALID_CREDENTIALS",
        "message": "Invalid email or password.",
        "details": None,
    }

    for i in range(4):
        bad = await pg_client.post(
            "/api/v1/auth/login",
            headers=CSRF,
            json={"email": "neha@college.ac.in", "password": f"Wrong{i}Pass!"},
        )
        assert bad.status_code == 401
        assert bad.json()["error"] == unknown_res.json()["error"]

    fifth = await pg_client.post(
        "/api/v1/auth/login",
        headers=CSRF,
        json={"email": "neha@college.ac.in", "password": "Wrong5Pass!"},
    )
    assert fifth.status_code == 429

    # Even valid password is blocked during lockout window
    locked_ok = await pg_client.post(
        "/api/v1/auth/login",
        headers=CSRF,
        json={"email": "neha@college.ac.in", "password": "ValidPassword99!"},
    )
    assert locked_ok.status_code == 429


async def test_refresh_rotation_grace_window_and_replay_revocation(
    pg_client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Concurrent refresh inside 15s grace succeeds; replay outside 15s revokes family."""
    with patch("aiosmtplib.send", new=AsyncMock()):
        signup_res = await pg_client.post(
            "/api/v1/auth/signup",
            headers=CSRF,
            json={
                "email": "rohan@iitb.ac.in",
                "password": "Password123!",
                "full_name": "Rohan Kulkarni",
                "consent_accepted": True,
            },
        )
    assert signup_res.status_code == 201
    t1_cookie = _parse_set_cookies(signup_res)["refresh_token"].split("=", 1)[1].split(";", 1)[0]

    # First refresh rotates T1 -> T2
    r1 = await pg_client.post(
        "/api/v1/auth/refresh",
        headers=CSRF,
        cookies={"refresh_token": t1_cookie},
    )
    assert r1.status_code == 200
    t2_cookie = _parse_set_cookies(r1)["refresh_token"].split("=", 1)[1].split(";", 1)[0]
    assert t2_cookie != t1_cookie

    # Concurrent second tab reusing T1 within 15s grace succeeds without revoking T2
    r_grace = await pg_client.post(
        "/api/v1/auth/refresh",
        headers=CSRF,
        cookies={"refresh_token": t1_cookie},
    )
    assert r_grace.status_code == 200
    assert "access_token" in _parse_set_cookies(r_grace)
    assert "refresh_token" not in _parse_set_cookies(r_grace)

    # Backdate T1.used_at past 15s grace window and replay T1 -> triggers family revocation
    t1_row = (
        await db_session.execute(
            select(AuthToken).where(AuthToken.token_hash == hash_token(t1_cookie))
        )
    ).scalar_one()
    t1_row.used_at = datetime.now(UTC) - timedelta(seconds=30)
    await db_session.commit()

    replay = await pg_client.post(
        "/api/v1/auth/refresh",
        headers=CSRF,
        cookies={"refresh_token": t1_cookie},
    )
    assert replay.status_code == 401

    # T2 in the same family must now be revoked too
    t2_after = await pg_client.post(
        "/api/v1/auth/refresh",
        headers=CSRF,
        cookies={"refresh_token": t2_cookie},
    )
    assert t2_after.status_code == 401


async def test_verify_resend_reset_and_me_endpoints(pg_client: AsyncClient) -> None:
    """Verify email, resend limits, password reset, and /me profile updates work end-to-end."""
    captured_tokens: list[str] = []

    async def _fake_send_verify(
        self: EmailService,
        *,
        user_id: UUID,
        to_email: str,
        full_name: str,
        raw_token: str,
        ui_language: str = "en",
    ) -> None:
        del self, user_id, to_email, full_name, ui_language
        captured_tokens.append(raw_token)

    async def _fake_send_reset(
        self: EmailService,
        *,
        user_id: UUID,
        to_email: str,
        full_name: str,
        raw_token: str,
        ui_language: str = "en",
    ) -> None:
        del self, user_id, to_email, full_name, ui_language
        captured_tokens.append(raw_token)

    with patch(
        "app.services.email_service.EmailService.send_verification_email",
        _fake_send_verify,
    ):
        signup = await pg_client.post(
            "/api/v1/auth/signup",
            headers=CSRF,
            json={
                "email": "meera@nitk.edu.in",
                "password": "OldPassword123!",
                "full_name": "Meera Nair",
                "consent_accepted": True,
            },
        )
    assert signup.status_code == 201
    assert len(captured_tokens) == 1

    # Immediate resend hits per-email cooldown (429)
    with patch(
        "app.services.email_service.EmailService.send_verification_email",
        _fake_send_verify,
    ):
        resend_fast = await pg_client.post(
            "/api/v1/auth/resend-verification",
            headers=CSRF,
            json={"email": "meera@nitk.edu.in"},
        )
    assert resend_fast.status_code == 429

    # Verify email consumes token once
    verify = await pg_client.post(
        "/api/v1/auth/verify-email",
        headers=CSRF,
        json={"token": captured_tokens[0]},
    )
    assert verify.status_code == 200

    reuse_verify = await pg_client.post(
        "/api/v1/auth/verify-email",
        headers=CSRF,
        json={"token": captured_tokens[0]},
    )
    assert reuse_verify.status_code == 422

    # Forgot + reset password
    with patch(
        "app.services.email_service.EmailService.send_password_reset_email",
        _fake_send_reset,
    ):
        forgot = await pg_client.post(
            "/api/v1/auth/forgot-password",
            headers=CSRF,
            json={"email": "meera@nitk.edu.in"},
        )
    assert forgot.status_code == 200
    assert len(captured_tokens) == 2

    # Immediate second forgot-password request hits per-email cooldown (429)
    forgot_fast = await pg_client.post(
        "/api/v1/auth/forgot-password",
        headers=CSRF,
        json={"email": "meera@nitk.edu.in"},
    )
    assert forgot_fast.status_code == 429

    reset = await pg_client.post(
        "/api/v1/auth/reset-password",
        headers=CSRF,
        json={"token": captured_tokens[1], "new_password": "NewPassword456!"},
    )
    assert reset.status_code == 200

    # Login with new password & test /me
    login = await pg_client.post(
        "/api/v1/auth/login",
        headers=CSRF,
        json={"email": "meera@nitk.edu.in", "password": "NewPassword456!"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["email_verified"] is True

    me_res = await pg_client.get("/api/v1/me")
    assert me_res.status_code == 200
    assert me_res.json()["full_name"] == "Meera Nair"

    patch_res = await pg_client.patch(
        "/api/v1/me",
        headers=CSRF,
        json={"full_name": "Meera K. Nair", "timezone": "UTC"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["full_name"] == "Meera K. Nair"
    assert patch_res.json()["timezone"] == "UTC"

    unauth_me = await pg_client.post("/api/v1/auth/logout", headers=CSRF)
    assert unauth_me.status_code == 200
    after_logout = await pg_client.get("/api/v1/me")
    assert after_logout.status_code == 401
