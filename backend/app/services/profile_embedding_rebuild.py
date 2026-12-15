"""Task 1.3 privacy-safe RETRIEVAL_QUERY profile embedding rebuild utility."""

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models.profile import Profile
from app.db.models.user import User
from app.llm.privacy import resolve_privacy_context
from app.llm.rate_limit import llm_run_scope
from app.llm.router import LLMRouter, build_default_clients
from app.resume.embedder import generate_profile_embedding

logger = get_logger(__name__)


@dataclass(slots=True)
class ProfileEmbeddingRebuildSummary:
    """Summary metrics from rebuilding profile embeddings under RETRIEVAL_QUERY."""

    candidates: int = 0
    rebuilt: int = 0
    skipped_privacy: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


async def rebuild_profile_embeddings(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings,
    user_id: UUID | None = None,
    dry_run: bool = False,
    router_override: LLMRouter | None = None,
) -> ProfileEmbeddingRebuildSummary:
    """Re-embed active confirmed profiles under RETRIEVAL_QUERY honoring GEMINI_TIER privacy."""
    summary = ProfileEmbeddingRebuildSummary()
    async with session_factory() as db:
        stmt = (
            select(Profile, User.email)
            .join(User, User.id == Profile.user_id)
            .where(Profile.is_active.is_(True), Profile.confirmed_by_user.is_(True))
            .order_by(Profile.updated_at.desc())
        )
        if user_id is not None:
            stmt = stmt.where(Profile.user_id == user_id)
        rows = (await db.execute(stmt)).all()

    summary.candidates = len(rows)
    if dry_run or not rows:
        for _, email in rows:
            p_ctx = resolve_privacy_context(user_email=email, settings=settings)
            if (
                settings.embedding_provider == "gemini"
                and settings.gemini_tier == "free"
                and not (p_ctx.is_owner_dev or not p_ctx.is_real_user_data)
            ):
                summary.skipped_privacy += 1
        return summary

    if router_override is not None:
        router = router_override
    else:
        primary, fallback = build_default_clients(settings)
        router = LLMRouter(settings, primary=primary, fallback=fallback)

    async with llm_run_scope():
        for profile, email in rows:
            p_ctx = resolve_privacy_context(user_email=email, settings=settings)
            outcome = await generate_profile_embedding(
                profile.profile_text,
                router=router,
                privacy_ctx=p_ctx,
                settings=settings,
            )
            if outcome.vector is None:
                if outcome.skipped_reason == "gemini_free_tier_privacy_gate":
                    summary.skipped_privacy += 1
                else:
                    summary.failed += 1
                    summary.errors.append(f"{profile.id}: {outcome.skipped_reason}")
                continue

            async with session_factory() as db, db.begin():
                row = (
                    await db.execute(select(Profile).where(Profile.id == profile.id))
                ).scalar_one()
                row.embedding = outcome.vector
                row.embedding_model = outcome.model
                row.embedding_dim = outcome.dim
            summary.rebuilt += 1

    logger.info(
        "Profile embedding rebuild completed",
        extra={
            "extra_fields": {
                "candidates": summary.candidates,
                "rebuilt": summary.rebuilt,
                "skipped_privacy": summary.skipped_privacy,
                "failed": summary.failed,
            }
        },
    )
    return summary
