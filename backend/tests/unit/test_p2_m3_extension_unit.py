"""Unit tests for P2-M3 extension token hashing, origin allowlist, and prod fail-closed checks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from app.api.deps import get_extension_capture_auth
from app.core.config import DEV_EXTENSION_ORIGIN, Settings, get_settings
from app.core.errors import ForbiddenError
from app.core.security import EXTENSION_TOKEN_PREFIX, generate_extension_token, hash_token
from pydantic import ValidationError
from starlette.requests import Request


def test_generate_extension_token_prefix_and_sha256_hash() -> None:
    raw, prefix, digest = generate_extension_token()
    assert raw.startswith(EXTENSION_TOKEN_PREFIX)
    assert len(raw) > 30
    assert prefix == raw[:16]
    assert len(digest) == 64
    assert digest == hash_token(raw)
    assert raw not in digest


def test_extension_allowed_origins_exact_and_fail_closed_in_production() -> None:
    dev_settings = get_settings().model_copy(
        update={
            "app_env": "development",
            "extension_allowed_origins_raw": "",
        }
    )
    assert dev_settings.extension_allowed_origins == [DEV_EXTENSION_ORIGIN]

    prod_no_origin = Settings(
        app_env="production",
        jwt_secret="super-secure-production-jwt-secret-min-32-chars",
        cookie_secure=True,
        extension_allowed_origins_raw="",
    )
    assert prod_no_origin.extension_allowed_origins == []

    prod_explicit = Settings(
        app_env="production",
        jwt_secret="super-secure-production-jwt-secret-min-32-chars",
        cookie_secure=True,
        extension_allowed_origins_raw="chrome-extension://abcdefghijklmnopabcdefghijklmnop/",
    )
    assert prod_explicit.extension_allowed_origins == [
        "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
    ]

    # Wildcard or non-extension origins fail closed in production (P2-M7).
    with pytest.raises(ValidationError):
        Settings(
            app_env="production",
            jwt_secret="super-secure-production-jwt-secret-min-32-chars",
            cookie_secure=True,
            extension_allowed_origins_raw="chrome-extension://*,https://evil.example",
        )


@pytest.mark.asyncio
async def test_extension_scope_denied_when_capture_write_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    raw, prefix, digest = generate_extension_token()
    fake_token = SimpleNamespace(
        id=uuid.uuid4(),
        token_prefix=prefix,
        token_hash=digest,
        scopes=["profile:read"],
        revoked_at=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
        last_used_at=None,
    )
    fake_user = SimpleNamespace(id=uuid.uuid4(), is_active=True)

    async def _fake_lookup(
        self: object, *, token_hash: str
    ) -> tuple[SimpleNamespace, SimpleNamespace]:
        del self
        assert token_hash == digest
        return fake_token, fake_user

    monkeypatch.setattr(
        "app.db.repositories.extension_token_repo.ExtensionTokenRepository.get_active_token_and_user_by_hash",
        _fake_lookup,
    )

    class _NoopSession:
        async def commit(self) -> None:
            return None

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/extension/captures/status",
        "headers": [(b"authorization", f"Bearer {raw}".encode())],
    }
    req = Request(scope)
    with pytest.raises(ForbiddenError) as exc_info:
        await get_extension_capture_auth(request=req, session=_NoopSession())
    assert exc_info.value.code == "EXTENSION_SCOPE_DENIED"
