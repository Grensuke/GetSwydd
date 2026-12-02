"""Backend-resolved privacy context and GEMINI_TIER=free enforcement gate."""

from dataclasses import dataclass

from app.core.config import Settings
from app.core.errors import PrivacyGateError


@dataclass(frozen=True)
class LLMPrivacyContext:
    """Trusted server-side privacy classification for an LLM or embedding request."""

    is_real_user_data: bool = True
    is_owner_dev: bool = False


def resolve_privacy_context(
    user_email: str | None,
    *,
    is_synthetic: bool = False,
    settings: Settings,
) -> LLMPrivacyContext:
    """Resolve owner/synthetic status strictly on the backend from DB user email and Settings."""
    is_real_user_data = not is_synthetic
    if settings.app_env == "production":
        is_owner_dev = False
    else:
        normalized = (user_email or "").strip().lower()
        is_owner_dev = bool(normalized and normalized in settings.owner_user_emails)
    return LLMPrivacyContext(
        is_real_user_data=is_real_user_data,
        is_owner_dev=is_owner_dev,
    )


def assert_gemini_privacy_allowed(
    privacy_ctx: LLMPrivacyContext,
    settings: Settings,
) -> None:
    """Fail closed when GEMINI_TIER=free would otherwise receive non-owner real user data."""
    if (
        settings.gemini_tier == "free"
        and privacy_ctx.is_real_user_data
        and not privacy_ctx.is_owner_dev
    ):
        raise PrivacyGateError(
            "Gemini free-tier processing is blocked for non-owner real user data."
        )
