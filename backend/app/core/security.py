"""Password hashing, JWT signing, opaque token hashing, cookie helpers, and CSRF checks."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, Request, Response
from pwdlib import PasswordHash

from app.core.config import Settings, get_settings
from app.core.errors import ForbiddenError, UnauthorizedError

_password_hasher = PasswordHash.recommended()
# Precomputed valid Argon2id hash so unknown-email logins execute equivalent work
_DUMMY_ARGON2_HASH = _password_hasher.hash("dummy-timing-equalizer-password-!9")

ACCESS_COOKIE_NAME = "access_token"
REFRESH_COOKIE_NAME = "refresh_token"
SESSION_FLAG_COOKIE_NAME = "has_session"
CSRF_HEADER_NAME = "X-Requested-With"
CSRF_HEADER_VALUE = "GetSwydd"
EXTENSION_TOKEN_PREFIX = "gsw_ext_"
EXTENSION_PAIRING_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
EXTENSION_PAIRING_CODE_LEN = 8
EXTENSION_CAPTURE_SCOPE = "capture:write"
EXTENSION_APPLY_READ_SCOPE = "apply:read"
EXTENSION_APPLY_CONFIRM_SCOPE = "apply:confirm"
EXTENSION_ALL_SCOPES: tuple[str, ...] = (
    EXTENSION_CAPTURE_SCOPE,
    EXTENSION_APPLY_READ_SCOPE,
    EXTENSION_APPLY_CONFIRM_SCOPE,
)


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _password_hasher.verify(plain_password, password_hash)


def verify_dummy_password(plain_password: str) -> None:
    """Run constant-work Argon2id verification when an account does not exist."""
    _password_hasher.verify(plain_password, _DUMMY_ARGON2_HASH)


def generate_opaque_token() -> str:
    """Generate a cryptographically random URL-safe token."""
    return secrets.token_urlsafe(32)


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of an opaque token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_extension_token() -> tuple[str, str, str]:
    """Mint a prefixed opaque extension bearer token and return (raw, prefix, sha256)."""
    raw_token = f"{EXTENSION_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    return raw_token, raw_token[:16], hash_token(raw_token)


def normalize_extension_pairing_code(raw: str) -> str:
    """Strip hyphens/spaces and uppercase a candidate extension pairing code."""
    return "".join(ch for ch in raw.strip().upper() if ch.isalnum())


def generate_extension_pairing_code() -> tuple[str, str, str]:
    """Mint an 8-char unambiguous pairing code; return (display_code, norm_code, sha256)."""
    norm = "".join(
        secrets.choice(EXTENSION_PAIRING_ALPHABET) for _ in range(EXTENSION_PAIRING_CODE_LEN)
    )
    display = f"{norm[:4]}-{norm[4:]}"
    return display, norm, hash_token(norm)


def create_access_token(user_id: UUID, *, email_verified: bool, settings: Settings) -> str:
    """Sign a short-lived HS256 JWT access token."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "access",
        "email_verified": email_verified,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def decode_access_token(token: str, settings: Settings) -> UUID:
    """Decode and validate an access JWT, returning the authenticated user UUID."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired session. Please log in again.") from exc

    if payload.get("type") != "access" or not payload.get("sub"):
        raise UnauthorizedError("Invalid session token.")
    try:
        return UUID(str(payload["sub"]))
    except ValueError as exc:
        raise UnauthorizedError("Invalid session subject.") from exc


def create_unsubscribe_token(user_id: UUID, *, settings: Settings) -> str:
    """Sign a stateless HS256 JWT authorizing RFC 8058 email unsubscription."""
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": "email_unsubscribe",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=settings.unsubscribe_token_days)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret.get_secret_value(), algorithm="HS256")


def decode_unsubscribe_token(token: str, settings: Settings) -> UUID:
    """Verify signed RFC 8058 unsubscribe JWT and return target user UUID."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError(
            "This unsubscribe link is invalid or has expired.",
            code="INVALID_UNSUBSCRIBE_TOKEN",
        ) from exc

    if payload.get("type") != "email_unsubscribe" or not payload.get("sub"):
        raise UnauthorizedError(
            "This unsubscribe link is invalid or has expired.",
            code="INVALID_UNSUBSCRIBE_TOKEN",
        )
    try:
        return UUID(str(payload["sub"]))
    except ValueError as exc:
        raise UnauthorizedError(
            "This unsubscribe link is invalid or has expired.",
            code="INVALID_UNSUBSCRIBE_TOKEN",
        ) from exc


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str | None,
    settings: Settings,
) -> None:
    """Attach access, path-scoped refresh, and non-secret session flag cookies."""
    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
        max_age=settings.access_token_minutes * 60,
    )
    if refresh_token is not None:
        response.set_cookie(
            key=REFRESH_COOKIE_NAME,
            value=refresh_token,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/api/v1/auth",
            max_age=settings.refresh_token_days * 86400,
        )
    response.set_cookie(
        key=SESSION_FLAG_COOKIE_NAME,
        value="1",
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
        max_age=settings.refresh_token_days * 86400,
    )


def clear_auth_cookies(response: Response, *, settings: Settings) -> None:
    """Clear all auth cookies using matching paths."""
    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        secure=settings.cookie_secure,
        samesite="lax",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        secure=settings.cookie_secure,
        samesite="lax",
    )
    response.delete_cookie(
        key=SESSION_FLAG_COOKIE_NAME,
        path="/",
        secure=settings.cookie_secure,
        samesite="lax",
    )


async def require_csrf(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce custom-header and Origin allowlist CSRF protection on state-changing requests."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return

    header_val = request.headers.get(CSRF_HEADER_NAME)
    if header_val != CSRF_HEADER_VALUE:
        raise ForbiddenError(
            "Missing or invalid CSRF protection header.",
            code="CSRF_FAILED",
        )

    origin = request.headers.get("Origin")
    if origin is not None and origin not in settings.allowed_origins:
        raise ForbiddenError(
            "Request origin is not permitted.",
            code="CSRF_ORIGIN_REJECTED",
        )


async def require_extension_csrf_and_origin(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> None:
    """Enforce custom-header CSRF and exact chrome-extension Origin on extension routes."""
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        header_val = request.headers.get(CSRF_HEADER_NAME)
        if header_val != CSRF_HEADER_VALUE:
            raise ForbiddenError(
                "Missing or invalid CSRF protection header.",
                code="CSRF_FAILED",
            )

    origin = request.headers.get("Origin")
    if origin is not None:
        normalized_origin = origin.rstrip("/")
        if normalized_origin not in settings.extension_allowed_origins:
            raise ForbiddenError(
                "Extension request origin is not permitted.",
                code="EXTENSION_ORIGIN_REJECTED",
            )
