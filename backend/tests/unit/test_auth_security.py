"""Unit tests for production startup guards, CSRF, trusted-proxy IP, and hashing."""

import pytest
from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError
from app.core.rate_limit import get_client_ip
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    require_csrf,
    verify_dummy_password,
    verify_password,
)
from app.db.session import validate_test_database_name
from pydantic import SecretStr, ValidationError
from starlette.requests import Request


def _make_request(
    *,
    method: str = "POST",
    client_host: str = "127.0.0.1",
    headers: list[tuple[bytes, bytes]] | None = None,
) -> Request:
    scope = {
        "type": "http",
        "method": method,
        "path": "/api/v1/auth/login",
        "headers": headers or [],
        "client": (client_host, 54321),
    }
    return Request(scope)


def test_production_guard_rejects_default_secret_or_insecure_cookie() -> None:
    """Production settings refuse startup if JWT_SECRET is default/short or COOKIE_SECURE=false."""
    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(app_env="production", cookie_secure=True)

    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(
            app_env="production",
            jwt_secret=SecretStr("too-short"),
            cookie_secure=True,
        )

    with pytest.raises(ValidationError, match="COOKIE_SECURE"):
        Settings(
            app_env="production",
            jwt_secret=SecretStr("x" * 40),
            cookie_secure=False,
        )

    ok = Settings(
        app_env="production",
        jwt_secret=SecretStr("y" * 48),
        cookie_secure=True,
    )
    assert ok.app_env == "production"


def test_trusted_proxy_ip_extraction(monkeypatch: pytest.MonkeyPatch) -> None:
    """X-Forwarded-For is ignored by default and honored only for configured TRUSTED_PROXY_IPS."""
    get_settings.cache_clear()
    try:
        default_req = _make_request(
            client_host="127.0.0.1",
            headers=[(b"x-forwarded-for", b"198.51.100.42")],
        )
        assert get_client_ip(default_req) == "127.0.0.1"

        monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1,::1")
        get_settings.cache_clear()

        proxied_req = _make_request(
            client_host="127.0.0.1",
            headers=[(b"x-forwarded-for", b"198.51.100.42, 127.0.0.1")],
        )
        assert get_client_ip(proxied_req) == "198.51.100.42"

        left_spoof_req = _make_request(
            client_host="127.0.0.1",
            headers=[(b"x-forwarded-for", b"1.1.1.1, 198.51.100.42, 127.0.0.1")],
        )
        assert get_client_ip(left_spoof_req) == "198.51.100.42"

        spoofed_req = _make_request(
            client_host="203.0.113.99",
            headers=[(b"x-forwarded-for", b"10.0.0.1")],
        )
        assert get_client_ip(spoofed_req) == "203.0.113.99"
    finally:
        monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)
        get_settings.cache_clear()


def test_ensure_safe_test_database_refuses_non_test_db() -> None:
    """Test harness refuses to run destructive drop_all unless DB name ends with _test."""
    assert (
        validate_test_database_name(
            "postgresql+psycopg://getswydd:getswydd@localhost:5432/getswydd_test"
        )
        == "getswydd_test"
    )
    with pytest.raises(RuntimeError, match="_test"):
        validate_test_database_name(
            "postgresql+psycopg://getswydd:getswydd@localhost:5432/getswydd"
        )


async def test_require_csrf_enforces_header_and_origin() -> None:
    """State-changing requests must pass X-Requested-With and valid Origin."""
    settings = Settings()

    missing_hdr = _make_request(method="POST", headers=[])
    with pytest.raises(ForbiddenError) as exc_info:
        await require_csrf(missing_hdr, settings)
    assert exc_info.value.code == "CSRF_FAILED"

    bad_origin = _make_request(
        method="POST",
        headers=[
            (b"x-requested-with", b"GetSwydd"),
            (b"origin", b"https://evil.example"),
        ],
    )
    with pytest.raises(ForbiddenError) as origin_exc:
        await require_csrf(bad_origin, settings)
    assert origin_exc.value.code == "CSRF_ORIGIN_REJECTED"

    valid_req = _make_request(
        method="POST",
        headers=[
            (b"x-requested-with", b"GetSwydd"),
            (b"origin", b"http://localhost:3000"),
        ],
    )
    await require_csrf(valid_req, settings)


def test_argon2_and_jwt_roundtrip() -> None:
    """Argon2id hashing and HS256 JWT roundtrip behave cleanly."""
    hashed = hash_password("StrongPass123!")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("wrong", hashed) is False
    verify_dummy_password("anything")

    settings = Settings()
    from uuid import uuid4

    uid = uuid4()
    token = create_access_token(uid, email_verified=False, settings=settings)
    assert decode_access_token(token, settings) == uid
