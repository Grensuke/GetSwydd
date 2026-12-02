"""Async repository encapsulating user, auth_token, and audit_event SQL queries."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.user import AuditEvent, AuthToken, User


class UserRepository:
    """Repository for User, AuthToken, and AuditEvent persistence."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        """Fetch user by primary key UUID."""
        stmt = select(User).where(User.id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_email_ci(self, email: str) -> User | None:
        """Fetch user by case-insensitive normalized email."""
        normalized = email.strip().lower()
        stmt = select(User).where(func.lower(User.email) == normalized)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_user(self, user: User) -> User:
        """Persist a new User row and flush to populate generated defaults."""
        self.session.add(user)
        await self.session.flush()
        return user

    async def create_token(self, token: AuthToken) -> AuthToken:
        """Persist a hashed AuthToken row."""
        self.session.add(token)
        await self.session.flush()
        return token

    async def get_token_by_hash(self, token_hash: str, *, kind: str) -> AuthToken | None:
        """Fetch an AuthToken by SHA-256 hash and token kind."""
        stmt = select(AuthToken).where(
            AuthToken.token_hash == token_hash,
            AuthToken.kind == kind,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def invalidate_unused_tokens(self, user_id: UUID, *, kind: str, now: datetime) -> None:
        """Revoke all unused tokens of a given kind for a user."""
        stmt = (
            update(AuthToken)
            .where(
                AuthToken.user_id == user_id,
                AuthToken.kind == kind,
                AuthToken.used_at.is_(None),
                AuthToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await self.session.execute(stmt)

    async def revoke_refresh_family(self, family_id: UUID, *, now: datetime) -> None:
        """Revoke all tokens belonging to a compromised refresh token family."""
        stmt = (
            update(AuthToken)
            .where(
                AuthToken.family_id == family_id,
                AuthToken.kind == "refresh",
                AuthToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await self.session.execute(stmt)

    async def revoke_all_refresh_tokens(self, user_id: UUID, *, now: datetime) -> None:
        """Revoke every active refresh token owned by a user."""
        stmt = (
            update(AuthToken)
            .where(
                AuthToken.user_id == user_id,
                AuthToken.kind == "refresh",
                AuthToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await self.session.execute(stmt)

    async def is_family_revoked(self, family_id: UUID) -> bool:
        """Return True if any token in the refresh family has been explicitly revoked."""
        stmt = (
            select(AuthToken.id)
            .where(
                AuthToken.family_id == family_id,
                AuthToken.kind == "refresh",
                AuthToken.revoked_at.is_not(None),
            )
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def add_audit_event(
        self,
        *,
        user_id: UUID | None,
        event: str,
        meta_json: dict[str, Any] | None = None,
    ) -> None:
        """Record an append-only audit event without personal data."""
        row = AuditEvent(
            user_id=user_id,
            event=event,
            meta_json=meta_json or {},
        )
        self.session.add(row)
        await self.session.flush()
