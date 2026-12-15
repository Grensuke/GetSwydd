"""SQLAlchemy ORM models for canonical skill taxonomy, candidate profiles, and LLM logs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SKILL_CATEGORY_CHECK = (
    "category IN ('language', 'framework', 'database', 'tool', 'cloud', "
    "'concept', 'soft_skill', 'other')"
)


class Skill(Base):
    """Canonical skill entry seeded from skills_taxonomy.json for normalization."""

    __tablename__ = "skills"
    __table_args__ = (
        CheckConstraint(SKILL_CATEGORY_CHECK, name="ck_skills_category"),
        Index("ix_skills_aliases_gin", "aliases", postgresql_using="gin"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    canonical_name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(String()),
        nullable=False,
        default=list,
        server_default=text("'{}'::text[]"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class Profile(Base):
    """Structured candidate profile parsed from an uploaded resume version."""

    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint("version_number >= 1", name="ck_profiles_version_positive"),
        CheckConstraint(
            "NOT is_active OR confirmed_by_user",
            name="ck_profiles_active_requires_confirmed",
        ),
        CheckConstraint(
            "embedding_dim IS NULL OR embedding_dim > 0",
            name="ck_profiles_embedding_dim_positive",
        ),
        UniqueConstraint("user_id", "version_number", name="uq_profiles_user_version"),
        UniqueConstraint("user_id", "generation_key", name="uq_profiles_user_generation_key"),
        Index(
            "uq_profiles_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("is_active = TRUE"),
        ),
        Index("ix_profiles_user_created", "user_id", "created_at"),
        Index("ix_profiles_resume_id", "resume_id"),
        Index(
            "ix_profiles_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    resume_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("resumes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    generation_key: Mapped[str] = mapped_column(String(128), nullable=False)
    profile_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    profile_text: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384), nullable=True)
    embedding_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    embedding_dim: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confirmed_by_user: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ProfileSkill(Base):
    """Normalized skill extracted from a resume with verified 200-char evidence snippet."""

    __tablename__ = "profile_skills"
    __table_args__ = (
        CheckConstraint(SKILL_CATEGORY_CHECK, name="ck_profile_skills_category"),
        CheckConstraint("source IN ('explicit', 'inferred')", name="ck_profile_skills_source"),
        CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0",
            name="ck_profile_skills_confidence_range",
        ),
        Index("ix_profile_skills_profile", "profile_id"),
        Index("ix_profile_skills_skill", "skill_id"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    profile_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("skills.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_name: Mapped[str] = mapped_column(String(128), nullable=False)
    normalized_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    evidence: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    user_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class LLMCall(Base):
    """Non-PII operational telemetry record for every LLM / embedding request."""

    __tablename__ = "llm_calls"
    __table_args__ = (
        Index("ix_llm_calls_created", "created_at"),
        Index("ix_llm_calls_purpose_created", "purpose", "created_at"),
        Index("ix_llm_calls_provider_created", "provider", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(96), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    latency_ms: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    success: Mapped[bool] = mapped_column(Boolean, nullable=False)
    error_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class LLMDailyBudget(Base):
    """Shared atomic daily spend + token reservation counter per (utc_day, provider)."""

    __tablename__ = "llm_daily_budgets"
    __table_args__ = (
        CheckConstraint("reserved_usd >= 0", name="ck_llm_daily_budgets_reserved_nonneg"),
        CheckConstraint("spent_usd >= 0", name="ck_llm_daily_budgets_spent_nonneg"),
        CheckConstraint("reserved_tokens >= 0", name="ck_llm_daily_budgets_res_tok_nonneg"),
        CheckConstraint("spent_tokens >= 0", name="ck_llm_daily_budgets_spent_tok_nonneg"),
    )

    utc_day: Mapped[date] = mapped_column(Date, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), primary_key=True)
    reserved_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    spent_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default=text("0")
    )
    reserved_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    spent_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class LLMBudgetReservation(Base):
    """Idempotent reservation ledger row reconciled to spent or released per request."""

    __tablename__ = "llm_budget_reservations"
    __table_args__ = (
        CheckConstraint("reserved_usd >= 0", name="ck_llm_resv_reserved_nonneg"),
        CheckConstraint(
            "actual_usd IS NULL OR actual_usd >= 0",
            name="ck_llm_resv_actual_nonneg",
        ),
        CheckConstraint("reserved_tokens >= 0", name="ck_llm_resv_tokens_nonneg"),
        CheckConstraint(
            "actual_tokens IS NULL OR actual_tokens >= 0",
            name="ck_llm_resv_actual_tokens_nonneg",
        ),
        CheckConstraint(
            "status IN ('reserved', 'settled', 'released')",
            name="ck_llm_resv_status",
        ),
        Index(
            "ix_llm_budget_reservations_day_prov_status",
            "utc_day",
            "provider",
            "status",
            "expires_at",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    utc_day: Mapped[date] = mapped_column(Date, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    actual_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    reserved_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    actual_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
