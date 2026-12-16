"""Business logic for browser extension token lifecycle, pairing flow, and status."""

import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import (
    NotFoundError,
    RateLimitExceededError,
    UnauthorizedError,
    ValidationDomainError,
)
from app.core.security import (
    EXTENSION_APPLY_CONFIRM_SCOPE,
    EXTENSION_APPLY_READ_SCOPE,
    EXTENSION_CAPTURE_SCOPE,
    generate_extension_pairing_code,
    generate_extension_token,
    hash_token,
    normalize_extension_pairing_code,
)
from app.db.models.user import ExtensionToken
from app.db.repositories.extension_token_repo import ExtensionTokenRepository
from app.db.repositories.job_repo import JobRepository
from app.schemas.extension import (
    ExtensionPairingCreateResponse,
    ExtensionStatusResponse,
    ExtensionTokenCreateResponse,
    ExtensionTokenListResponse,
    ExtensionTokenPublic,
)


class PairingExchangeLimiter:
    """Strict failed-attempt window lockout per client IP for 8-char pairing exchange."""

    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, *, now: float, window_seconds: int = 900) -> deque[float]:
        bucket = self._failures[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        return bucket

    def assert_not_locked(self, client_ip: str, *, max_attempts: int) -> None:
        """Raise 429 if client_ip exceeded failed pairing attempts within 15 minutes."""
        key = hash_token(client_ip.strip() or "unknown")
        bucket = self._prune(key, now=time.monotonic())
        if len(bucket) >= max_attempts:
            raise RateLimitExceededError(
                "Too many incorrect pairing code attempts. Wait 15 minutes before trying again."
            )

    def record_failure(self, client_ip: str) -> None:
        """Record one failed pairing code attempt."""
        key = hash_token(client_ip.strip() or "unknown")
        now = time.monotonic()
        bucket = self._prune(key, now=now)
        bucket.append(now)

    def clear(self, client_ip: str) -> None:
        """Clear failed counter after successful pairing exchange."""
        key = hash_token(client_ip.strip() or "unknown")
        self._failures.pop(key, None)

    def reset(self) -> None:
        """Reset all failure buckets (used in tests)."""
        self._failures.clear()


pairing_exchange_limiter = PairingExchangeLimiter()


def _to_public(row: ExtensionToken, *, now_utc: datetime) -> ExtensionTokenPublic:
    is_active = row.revoked_at is None and row.expires_at > now_utc
    return ExtensionTokenPublic(
        id=row.id,
        name=row.name,
        token_prefix=row.token_prefix,
        scopes=list(row.scopes),
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
        is_active=is_active,
    )


class ExtensionTokenService:
    """Create, list, revoke, and report quota for scoped extension tokens."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self.session_factory = session_factory
        self.settings = settings

    async def list_tokens(self, *, user_id: UUID) -> ExtensionTokenListResponse:
        """List extension tokens owned by user_id."""
        now_utc = datetime.now(UTC)
        async with self.session_factory() as db:
            rows = await ExtensionTokenRepository(db).list_for_user(user_id)
            return ExtensionTokenListResponse(
                items=[_to_public(row, now_utc=now_utc) for row in rows],
                max_active_tokens=self.settings.extension_max_active_tokens,
            )

    def _resolve_scope_days(
        self,
        scopes: list[str] | None,
        requested_days: int | None,
    ) -> tuple[list[str], int]:
        requested_scopes = list(dict.fromkeys(scopes or [EXTENSION_CAPTURE_SCOPE]))
        if not requested_scopes:
            requested_scopes = [EXTENSION_CAPTURE_SCOPE]
        has_apply_scope = any(
            s in {EXTENSION_APPLY_READ_SCOPE, EXTENSION_APPLY_CONFIRM_SCOPE}
            for s in requested_scopes
        )
        max_days = (
            self.settings.extension_apply_token_days
            if has_apply_scope
            else self.settings.extension_token_days
        )
        effective_days = max(1, requested_days if requested_days is not None else max_days)
        if effective_days > max_days:
            raise ValidationDomainError(
                f"Maximum lifetime for selected extension scopes is {max_days} days.",
                code="EXTENSION_SCOPE_TTL_EXCEEDED",
            )
        return requested_scopes, effective_days

    async def create_token(
        self,
        *,
        user_id: UUID,
        name: str,
        scopes: list[str] | None = None,
        expires_days: int | None = None,
    ) -> ExtensionTokenCreateResponse:
        """Mint one scoped extension token with tightened P2-M7 expiry limits."""
        requested_scopes, effective_days = self._resolve_scope_days(scopes, expires_days)
        now_utc = datetime.now(UTC)
        expires_at = now_utc + timedelta(days=effective_days)
        async with self.session_factory() as db, db.begin():
            repo = ExtensionTokenRepository(db)
            active_count = await repo.count_active_for_user(user_id, now_utc=now_utc)
            if active_count >= self.settings.extension_max_active_tokens:
                raise RateLimitExceededError(
                    f"You already have {self.settings.extension_max_active_tokens} active "
                    "extension tokens. Revoke an unused token before creating a new one."
                )

            raw_token, prefix, token_hash = generate_extension_token()
            row = await repo.create_token(
                user_id=user_id,
                name=name,
                token_prefix=prefix,
                token_hash=token_hash,
                scopes=requested_scopes,
                expires_at=expires_at,
            )
            await repo.add_audit_event(
                user_id=user_id,
                event="extension_token_created",
                meta_json={
                    "token_id": str(row.id),
                    "scopes": ",".join(requested_scopes),
                    "expires_days": effective_days,
                },
            )
            return ExtensionTokenCreateResponse(
                token=_to_public(row, now_utc=now_utc),
                raw_token=raw_token,
            )

    async def create_pairing_code(
        self,
        *,
        user_id: UUID,
        name: str,
        scopes: list[str] | None = None,
    ) -> ExtensionPairingCreateResponse:
        """Mint a single-use 8-character short-TTL pairing code for Settings."""
        requested_scopes, token_days = self._resolve_scope_days(scopes, None)
        ttl_seconds = max(60, self.settings.extension_pairing_code_ttl_seconds)
        now_utc = datetime.now(UTC)
        expires_at = now_utc + timedelta(seconds=ttl_seconds)
        async with self.session_factory() as db, db.begin():
            repo = ExtensionTokenRepository(db)
            active_count = await repo.count_active_for_user(user_id, now_utc=now_utc)
            if active_count >= self.settings.extension_max_active_tokens:
                raise RateLimitExceededError(
                    f"You already have {self.settings.extension_max_active_tokens} active "
                    "extension tokens. Revoke an unused token before pairing a new device."
                )

            await repo.invalidate_unused_pairing_codes(user_id, revoked_at=now_utc)
            display_code, _norm_code, code_hash = generate_extension_pairing_code()
            await repo.create_pairing_code(
                user_id=user_id,
                code_hash=code_hash,
                name=name,
                scopes=requested_scopes,
                expires_days=token_days,
                expires_at=expires_at,
            )
            await repo.add_audit_event(
                user_id=user_id,
                event="extension_pairing_created",
                meta_json={"scopes": ",".join(requested_scopes), "expires_days": token_days},
            )
            return ExtensionPairingCreateResponse(
                pairing_code=display_code,
                expires_at=expires_at,
                expires_in_seconds=ttl_seconds,
                scopes=requested_scopes,
                token_expires_days=token_days,
            )

    async def exchange_pairing_code(
        self,
        *,
        raw_code: str,
        client_ip: str,
    ) -> ExtensionTokenCreateResponse:
        """Validate 8-char single-use pairing code with lockout and issue extension token."""
        pairing_exchange_limiter.assert_not_locked(
            client_ip,
            max_attempts=self.settings.extension_pairing_max_attempts,
        )
        norm_code = normalize_extension_pairing_code(raw_code)
        if len(norm_code) != 8:
            pairing_exchange_limiter.record_failure(client_ip)
            raise UnauthorizedError(
                "Invalid or expired pairing code. Mint a new code in Settings.",
                code="INVALID_PAIRING_CODE",
            )

        code_hash = hash_token(norm_code)
        now_utc = datetime.now(UTC)
        async with self.session_factory() as db, db.begin():
            repo = ExtensionTokenRepository(db)
            found = await repo.get_pairing_code_and_user_by_hash(code_hash=code_hash)
            if found is None:
                pairing_exchange_limiter.record_failure(client_ip)
                raise UnauthorizedError(
                    "Invalid or expired pairing code. Mint a new code in Settings.",
                    code="INVALID_PAIRING_CODE",
                )
            pairing, user = found
            if (
                pairing.used_at is not None
                or pairing.revoked_at is not None
                or pairing.expires_at <= now_utc
                or not user.is_active
            ):
                pairing_exchange_limiter.record_failure(client_ip)
                raise UnauthorizedError(
                    "Invalid or expired pairing code. Mint a new code in Settings.",
                    code="INVALID_PAIRING_CODE",
                )

            active_count = await repo.count_active_for_user(user.id, now_utc=now_utc)
            if active_count >= self.settings.extension_max_active_tokens:
                cap = self.settings.extension_max_active_tokens
                raise RateLimitExceededError(
                    f"Maximum active extension tokens ({cap}) reached. "
                    "Revoke an unused token in Settings."
                )

            pairing.used_at = now_utc
            raw_token, prefix, token_hash = generate_extension_token()
            token_expires = now_utc + timedelta(days=pairing.expires_days)
            tok_row = await repo.create_token(
                user_id=user.id,
                name=pairing.name,
                token_prefix=prefix,
                token_hash=token_hash,
                scopes=list(pairing.scopes),
                expires_at=token_expires,
            )
            await repo.add_audit_event(
                user_id=user.id,
                event="extension_pairing_exchanged",
                meta_json={"token_id": str(tok_row.id), "expires_days": pairing.expires_days},
            )
            pairing_exchange_limiter.clear(client_ip)
            return ExtensionTokenCreateResponse(
                token=_to_public(tok_row, now_utc=now_utc),
                raw_token=raw_token,
            )

    async def revoke_token(self, *, user_id: UUID, token_id: UUID) -> ExtensionTokenPublic:
        """Revoke an owner's extension token (404 when absent or owned by another user)."""
        now_utc = datetime.now(UTC)
        async with self.session_factory() as db, db.begin():
            repo = ExtensionTokenRepository(db)
            row = await repo.revoke_token(user_id=user_id, token_id=token_id, revoked_at=now_utc)
            if row is None:
                raise NotFoundError(
                    "Extension token not found.",
                    code="EXTENSION_TOKEN_NOT_FOUND",
                )
            await repo.add_audit_event(
                user_id=user_id,
                event="extension_token_revoked",
                meta_json={"token_id": str(row.id)},
            )
            return _to_public(row, now_utc=now_utc)

    async def get_capture_status(
        self,
        *,
        user_id: UUID,
        user_display_name: str,
        token: ExtensionToken,
    ) -> ExtensionStatusResponse:
        """Return non-PII user display label and today's remaining capture quotas."""
        since_24h = datetime.now(UTC) - timedelta(hours=24)
        async with self.session_factory() as db:
            j_repo = JobRepository(db)
            previews_used = await j_repo.count_user_audit_events_since(
                user_id=user_id,
                event="capture_preview",
                since_utc=since_24h,
            )
            captures_used = await j_repo.count_user_audit_events_since(
                user_id=user_id,
                event="capture_confirm",
                since_utc=since_24h,
            )
        return ExtensionStatusResponse(
            connected=True,
            user_display_name=user_display_name,
            scopes=list(token.scopes),
            token_prefix=token.token_prefix,
            expires_at=token.expires_at,
            preview_remaining_today=max(
                0, self.settings.capture_preview_daily_user_limit - previews_used
            ),
            captures_remaining_today=max(0, self.settings.capture_daily_user_limit - captures_used),
        )
