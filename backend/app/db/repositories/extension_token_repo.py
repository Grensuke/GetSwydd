"""Repository for scoped extension bearer tokens."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import AuditEvent, ExtensionToken, User


class ExtensionTokenRepository:
    """User-scoped CRUD and hash lookup for extension_tokens."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_user(self, user_id: UUID) -> list[ExtensionToken]:
        """List tokens created by user_id, newest first."""
        stmt = (
            select(ExtensionToken)
            .where(ExtensionToken.user_id == user_id)
            .order_by(ExtensionToken.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def count_active_for_user(self, user_id: UUID, *, now_utc: datetime) -> int:
        """Return count of unrevoked, non-expired extension tokens for user_id."""
        stmt = (
            select(func.count())
            .select_from(ExtensionToken)
            .where(
                ExtensionToken.user_id == user_id,
                ExtensionToken.revoked_at.is_(None),
                ExtensionToken.expires_at > now_utc,
            )
        )
        return int((await self.session.execute(stmt)).scalar_one() or 0)

    async def create_token(
        self,
        *,
        user_id: UUID,
        name: str,
        token_prefix: str,
        token_hash: str,
        scopes: list[str],
        expires_at: datetime,
    ) -> ExtensionToken:
        """Persist a new hashed ExtensionToken row."""
        row = ExtensionToken(
            user_id=user_id,
            name=name,
            token_prefix=token_prefix,
            token_hash=token_hash,
            scopes=list(scopes),
            expires_at=expires_at,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def revoke_token(
        self,
        *,
        user_id: UUID,
        token_id: UUID,
        revoked_at: datetime,
    ) -> ExtensionToken | None:
        """Revoke an owner's token idempotently; returns None on missing/IDOR."""
        stmt = select(ExtensionToken).where(
            ExtensionToken.id == token_id,
            ExtensionToken.user_id == user_id,
        )
        row = (await self.session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        if row.revoked_at is None:
            row.revoked_at = revoked_at
            await self.session.flush()
        return row

    async def get_active_token_and_user_by_hash(
        self, *, token_hash: str
    ) -> tuple[ExtensionToken, User] | None:
        """Look up ExtensionToken and owning User by exact SHA-256 hash."""
        stmt = (
            select(ExtensionToken, User)
            .join(User, User.id == ExtensionToken.user_id)
            .where(ExtensionToken.token_hash == token_hash)
        )
        row = (await self.session.execute(stmt)).first()
        if row is None:
            return None
        return row[0], row[1]

    async def add_audit_event(
        self,
        *,
        user_id: UUID,
        event: str,
        meta_json: dict[str, str | int] | None = None,
    ) -> None:
        """Record non-PII extension token lifecycle audit event."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()
