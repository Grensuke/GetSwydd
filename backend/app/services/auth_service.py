"""Authentication, consent, session rotation, and profile service logic."""

import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    RateLimitExceededError,
    UnauthorizedError,
    ValidationDomainError,
)
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_dummy_password,
    verify_password,
)
from app.db.models.user import AuthToken, User
from app.db.repositories.extension_token_repo import ExtensionTokenRepository
from app.db.repositories.user_repo import UserRepository
from app.schemas.auth import SignupRequest, UpdateMeRequest, UserPublic


class EmailResendLimiter:
    """In-process per-email cooldown and sliding-window limiter (hashed email key)."""

    def __init__(
        self,
        *,
        cooldown_message: str = "Please wait a minute before requesting another email.",
        window_message: str = "Too many email requests. Please try again later.",
    ) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._cooldown_message = cooldown_message
        self._window_message = window_message

    def check_and_record(
        self,
        email: str,
        *,
        cooldown_seconds: int,
        window_minutes: int,
        max_per_window: int,
    ) -> None:
        """Enforce cooldown and sliding-window quota per normalized email hash."""
        now = time.monotonic()
        key = hash_token(email.strip().lower())
        bucket = self._hits[key]
        cutoff = now - (window_minutes * 60)
        while bucket and bucket[0] < cutoff:
            bucket.popleft()

        if bucket and (now - bucket[-1]) < cooldown_seconds:
            raise RateLimitExceededError(self._cooldown_message)
        if len(bucket) >= max_per_window:
            raise RateLimitExceededError(self._window_message)
        bucket.append(now)

    def record_send(self, email: str) -> None:
        """Record an initial verification email send (e.g., at signup)."""
        key = hash_token(email.strip().lower())
        self._hits[key].append(time.monotonic())

    def reset(self) -> None:
        """Clear recorded hits (used in unit/integration tests)."""
        self._hits.clear()


resend_email_limiter = EmailResendLimiter(
    cooldown_message="Please wait a minute before requesting another verification email.",
    window_message="Too many verification emails requested. Please try again later.",
)
forgot_password_limiter = EmailResendLimiter(
    cooldown_message="Please wait a minute before requesting another password reset email.",
    window_message="Too many password reset requests. Please try again later.",
)


@dataclass(frozen=True)
class SessionTokens:
    """Issued access and optional rotated refresh tokens."""

    user: UserPublic
    access_token: str
    refresh_token: str | None


@dataclass(frozen=True)
class SignupResult:
    """Result of user signup including optional raw verification token to email."""

    user: UserPublic
    access_token: str
    refresh_token: str
    raw_verify_token: str


def _normalize_ui_language(raw: str | None) -> Literal["en", "te", "hi"]:
    if raw == "te":
        return "te"
    if raw == "hi":
        return "hi"
    return "en"


def _to_public(user: User) -> UserPublic:
    role_val: Literal["candidate", "admin"] = "admin" if user.role == "admin" else "candidate"
    return UserPublic(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        timezone=user.timezone,
        role=role_val,
        ui_language=_normalize_ui_language(user.ui_language),
        onboarding_completed_at=user.onboarding_completed_at,
        email_verified=user.email_verified,
        consent_version=user.consent_version,
        consent_at=user.consent_at,
        created_at=user.created_at,
    )


class AuthService:
    """Coordinates user signup, login, refresh rotation, verification, and resets."""

    def __init__(self, repo: UserRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings

    async def signup(self, payload: SignupRequest) -> SignupResult:
        """Register a student with explicit consent and issue session + verify token."""
        if not payload.consent_accepted:
            raise ValidationDomainError(
                "Please accept the privacy and data processing notice to sign up.",
                details={"field": "consent_accepted"},
            )

        normalized_email = str(payload.email).strip().lower()
        existing = await self.repo.get_by_email_ci(normalized_email)
        if existing is not None:
            raise ConflictError(
                "An account with this email already exists. "
                "Try logging in or resetting your password.",
                code="EMAIL_EXISTS",
            )

        now = datetime.now(UTC)
        user = User(
            email=normalized_email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name,
            timezone=payload.timezone,
            role="candidate",
            ui_language=_normalize_ui_language(payload.ui_language),
            email_verified=False,
            consent_version=self.settings.consent_version,
            consent_at=now,
            is_active=True,
        )
        await self.repo.create_user(user)

        raw_verify = generate_opaque_token()
        await self.repo.create_token(
            AuthToken(
                user_id=user.id,
                kind="verify_email",
                token_hash=hash_token(raw_verify),
                expires_at=now + timedelta(hours=self.settings.verify_token_hours),
            )
        )

        access_token, raw_refresh = await self._issue_session_pair(user, now=now)
        await self.repo.add_audit_event(
            user_id=user.id,
            event="signup",
            meta_json={"consent_version": self.settings.consent_version},
        )
        await self.repo.session.commit()
        resend_email_limiter.record_send(normalized_email)
        return SignupResult(
            user=_to_public(user),
            access_token=access_token,
            refresh_token=raw_refresh,
            raw_verify_token=raw_verify,
        )

    async def login(self, *, email: str, password: str) -> SessionTokens:
        """Authenticate user with constant-time dummy verification and lockout protection."""
        normalized_email = email.strip().lower()
        user = await self.repo.get_by_email_ci(normalized_email)
        now = datetime.now(UTC)

        if user is None or not user.is_active:
            verify_dummy_password(password)
            raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")

        if user.locked_until is not None and user.locked_until > now:
            raise RateLimitExceededError(
                "Too many failed login attempts. Please wait 15 minutes and try again."
            )

        if not verify_password(password, user.password_hash):
            user.failed_logins += 1
            if user.failed_logins >= self.settings.login_max_failures:
                user.locked_until = now + timedelta(minutes=self.settings.login_lockout_minutes)
            await self.repo.add_audit_event(
                user_id=user.id,
                event="login_failed",
                meta_json={"failures": user.failed_logins},
            )
            await self.repo.session.commit()
            if user.locked_until is not None and user.locked_until > now:
                raise RateLimitExceededError(
                    "Too many failed login attempts. Please wait 15 minutes and try again."
                )
            raise UnauthorizedError("Invalid email or password.", code="INVALID_CREDENTIALS")

        user.failed_logins = 0
        user.locked_until = None
        access_token, raw_refresh = await self._issue_session_pair(user, now=now)
        await self.repo.add_audit_event(user_id=user.id, event="login")
        await self.repo.session.commit()
        return SessionTokens(
            user=_to_public(user),
            access_token=access_token,
            refresh_token=raw_refresh,
        )

    async def refresh_session(self, raw_refresh_token: str | None) -> SessionTokens:
        """Rotate refresh token with a short grace window for concurrent tab refreshes."""
        if not raw_refresh_token:
            raise UnauthorizedError("Session expired. Please log in again.")

        token = await self.repo.get_token_by_hash(hash_token(raw_refresh_token), kind="refresh")
        now = datetime.now(UTC)

        if token is None or token.revoked_at is not None or token.expires_at <= now:
            raise UnauthorizedError("Session expired. Please log in again.")

        user = await self.repo.get_by_id(token.user_id)
        if user is None or not user.is_active:
            raise UnauthorizedError("Account is unavailable.")

        if token.used_at is not None:
            elapsed = (now - token.used_at).total_seconds()
            if (
                elapsed <= self.settings.refresh_grace_seconds
                and token.family_id is not None
                and not await self.repo.is_family_revoked(token.family_id)
            ):
                access = create_access_token(
                    user.id,
                    email_verified=user.email_verified,
                    settings=self.settings,
                )
                return SessionTokens(user=_to_public(user), access_token=access, refresh_token=None)

            # Replay detected outside grace window: revoke entire token family & user sessions
            if token.family_id is not None:
                await self.repo.revoke_refresh_family(token.family_id, now=now)
            else:
                await self.repo.revoke_all_refresh_tokens(user.id, now=now)
            await self.repo.add_audit_event(
                user_id=user.id,
                event="refresh_replay",
                meta_json={"elapsed_s": round(elapsed, 2)},
            )
            await self.repo.session.commit()
            raise UnauthorizedError("Session invalidated for security. Please log in again.")

        token.used_at = now
        access_token, next_refresh = await self._issue_session_pair(
            user,
            now=now,
            family_id=token.family_id or uuid4(),
        )
        await self.repo.session.commit()
        return SessionTokens(
            user=_to_public(user),
            access_token=access_token,
            refresh_token=next_refresh,
        )

    async def logout(self, raw_refresh_token: str | None, *, user_id: UUID | None) -> None:
        """Revoke the active refresh token family if present and record logout."""
        now = datetime.now(UTC)
        if raw_refresh_token:
            token = await self.repo.get_token_by_hash(hash_token(raw_refresh_token), kind="refresh")
            if token is not None:
                if token.family_id is not None:
                    await self.repo.revoke_refresh_family(token.family_id, now=now)
                else:
                    token.revoked_at = now
                user_id = token.user_id
        if user_id is not None:
            await self.repo.add_audit_event(user_id=user_id, event="logout")
        await self.repo.session.commit()

    async def verify_email(self, raw_token: str) -> None:
        """Consume a one-time email verification token."""
        token = await self.repo.get_token_by_hash(hash_token(raw_token), kind="verify_email")
        now = datetime.now(UTC)
        if (
            token is None
            or token.used_at is not None
            or token.revoked_at is not None
            or token.expires_at <= now
        ):
            raise ValidationDomainError(
                "That verification link is invalid or expired. Request a new one.",
                code="INVALID_TOKEN",
            )
        user = await self.repo.get_by_id(token.user_id)
        if user is None or not user.is_active:
            raise ValidationDomainError("Account is unavailable.", code="INVALID_TOKEN")

        token.used_at = now
        user.email_verified = True
        await self.repo.invalidate_unused_tokens(user.id, kind="verify_email", now=now)
        await self.repo.add_audit_event(user_id=user.id, event="verify_email")
        await self.repo.session.commit()

    async def prepare_resend_verification(
        self,
        *,
        target_email: str,
    ) -> tuple[User, str] | None:
        """Rate-limit per email and mint a fresh verification token if unverified user exists."""
        resend_email_limiter.check_and_record(
            target_email,
            cooldown_seconds=self.settings.resend_cooldown_seconds,
            window_minutes=self.settings.resend_window_minutes,
            max_per_window=self.settings.resend_max_per_window,
        )
        user = await self.repo.get_by_email_ci(target_email)
        if user is None or not user.is_active or user.email_verified:
            return None

        now = datetime.now(UTC)
        await self.repo.invalidate_unused_tokens(user.id, kind="verify_email", now=now)
        raw_verify = generate_opaque_token()
        await self.repo.create_token(
            AuthToken(
                user_id=user.id,
                kind="verify_email",
                token_hash=hash_token(raw_verify),
                expires_at=now + timedelta(hours=self.settings.verify_token_hours),
            )
        )
        await self.repo.add_audit_event(user_id=user.id, event="resend_verification")
        await self.repo.session.commit()
        return user, raw_verify

    async def prepare_forgot_password(self, *, email: str) -> tuple[User, str] | None:
        """Rate-limit per email and issue a reset token if active account exists."""
        forgot_password_limiter.check_and_record(
            email,
            cooldown_seconds=self.settings.resend_cooldown_seconds,
            window_minutes=self.settings.resend_window_minutes,
            max_per_window=self.settings.resend_max_per_window,
        )
        user = await self.repo.get_by_email_ci(email)
        if user is None or not user.is_active:
            return None

        now = datetime.now(UTC)
        await self.repo.invalidate_unused_tokens(user.id, kind="reset_password", now=now)
        raw_reset = generate_opaque_token()
        await self.repo.create_token(
            AuthToken(
                user_id=user.id,
                kind="reset_password",
                token_hash=hash_token(raw_reset),
                expires_at=now + timedelta(minutes=self.settings.reset_token_minutes),
            )
        )
        await self.repo.add_audit_event(user_id=user.id, event="forgot_password")
        await self.repo.session.commit()
        return user, raw_reset

    async def reset_password(self, *, raw_token: str, new_password: str) -> None:
        """Reset password from single-use token and revoke all existing sessions."""
        token = await self.repo.get_token_by_hash(hash_token(raw_token), kind="reset_password")
        now = datetime.now(UTC)
        if (
            token is None
            or token.used_at is not None
            or token.revoked_at is not None
            or token.expires_at <= now
        ):
            raise ValidationDomainError(
                "That password reset link is invalid or expired. Request a new one.",
                code="INVALID_TOKEN",
            )
        user = await self.repo.get_by_id(token.user_id)
        if user is None or not user.is_active:
            raise ValidationDomainError("Account is unavailable.", code="INVALID_TOKEN")

        token.used_at = now
        user.password_hash = hash_password(new_password)
        user.failed_logins = 0
        user.locked_until = None
        await self.repo.revoke_all_refresh_tokens(user.id, now=now)
        await ExtensionTokenRepository(self.repo.session).revoke_all_for_user(
            user.id, revoked_at=now
        )
        await self.repo.add_audit_event(user_id=user.id, event="reset_password")
        await self.repo.session.commit()

    async def update_me(self, user: User, payload: UpdateMeRequest) -> UserPublic:
        """Update authenticated user's full_name, timezone, ui_language, or onboarding status."""
        if payload.full_name is not None:
            user.full_name = payload.full_name
        if payload.timezone is not None:
            user.timezone = payload.timezone
        if payload.ui_language is not None:
            user.ui_language = _normalize_ui_language(payload.ui_language)
        if payload.onboarding_completed is True and user.onboarding_completed_at is None:
            user.onboarding_completed_at = datetime.now(UTC)
        elif payload.onboarding_completed is False:
            user.onboarding_completed_at = None
        await self.repo.add_audit_event(
            user_id=user.id,
            event="profile_update",
            meta_json={
                "ui_language": user.ui_language,
                "onboarding_completed": user.onboarding_completed_at is not None,
            },
        )
        await self.repo.session.commit()
        return _to_public(user)

    async def _issue_session_pair(
        self,
        user: User,
        *,
        now: datetime,
        family_id: UUID | None = None,
    ) -> tuple[str, str]:
        access_token = create_access_token(
            user.id,
            email_verified=user.email_verified,
            settings=self.settings,
        )
        raw_refresh = generate_opaque_token()
        await self.repo.create_token(
            AuthToken(
                user_id=user.id,
                family_id=family_id or uuid4(),
                kind="refresh",
                token_hash=hash_token(raw_refresh),
                expires_at=now + timedelta(days=self.settings.refresh_token_days),
            )
        )
        return access_token, raw_refresh
