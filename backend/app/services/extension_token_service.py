"""Business logic for browser extension token lifecycle and extension status."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, RateLimitExceededError
from app.core.security import (
    EXTENSION_APPLY_CONFIRM_SCOPE,
    EXTENSION_APPLY_READ_SCOPE,
    EXTENSION_CAPTURE_SCOPE,
    generate_extension_token,
)
from app.db.models.user import ExtensionToken
from app.db.repositories.extension_token_repo import ExtensionTokenRepository
from app.db.repositories.job_repo import JobRepository
from app.schemas.extension import (
    ExtensionStatusResponse,
    ExtensionTokenCreateResponse,
    ExtensionTokenListResponse,
    ExtensionTokenPublic,
)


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

    async def create_token(
        self,
        *,
        user_id: UUID,
        name: str,
        scopes: list[str] | None = None,
        expires_days: int | None = None,
    ) -> ExtensionTokenCreateResponse:
        """Mint one scoped extension token with least-privilege default expiry."""
        requested_scopes = list(dict.fromkeys(scopes or [EXTENSION_CAPTURE_SCOPE]))
        if not requested_scopes:
            requested_scopes = [EXTENSION_CAPTURE_SCOPE]
        has_apply_scope = any(
            s in {EXTENSION_APPLY_READ_SCOPE, EXTENSION_APPLY_CONFIRM_SCOPE}
            for s in requested_scopes
        )
        default_days = (
            self.settings.extension_apply_token_days
            if has_apply_scope
            else self.settings.extension_token_days
        )
        effective_days = max(1, expires_days if expires_days is not None else default_days)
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
