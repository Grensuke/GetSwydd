"""SQLAlchemy ORM model for candidate job & notification preferences."""

from datetime import time
from uuid import UUID

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Integer,
    Text,
    Time,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UUIDMixin


class Preference(UUIDMixin, TimestampMixin, Base):
    """Per-user opportunity filtering, notification channel, and digest timing settings."""

    __tablename__ = "preferences"
    __table_args__ = (
        CheckConstraint(
            "cardinality(opportunity_types) >= 1 AND "
            "opportunity_types <@ ARRAY['internship', 'job']::text[]",
            name="ck_preferences_opportunity_types",
        ),
        CheckConstraint(
            "notification_channels <@ ARRAY['inapp', 'email']::text[]",
            name="ck_preferences_notification_channels",
        ),
        CheckConstraint(
            "min_stipend_inr IS NULL OR min_stipend_inr >= 0",
            name="ck_preferences_min_stipend",
        ),
        CheckConstraint(
            "min_salary_inr IS NULL OR min_salary_inr >= 0",
            name="ck_preferences_min_salary",
        ),
        CheckConstraint(
            "graduation_year IS NULL OR (graduation_year >= 2000 AND graduation_year <= 2045)",
            name="ck_preferences_grad_year",
        ),
        CheckConstraint(
            "deadline_reminder_days <@ ARRAY[1, 2, 3, 5, 7]::integer[]",
            name="ck_preferences_reminder_days",
        ),
        CheckConstraint(
            "(quiet_hours_start IS NULL) = (quiet_hours_end IS NULL)",
            name="ck_preferences_quiet_hours_pair",
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    opportunity_types: Mapped[list[str]] = mapped_column(
        ARRAY(Text()),
        nullable=False,
        default=lambda: ["internship", "job"],
        server_default=text("'{internship,job}'::text[]"),
    )
    desired_roles: Mapped[list[str]] = mapped_column(
        ARRAY(Text()),
        nullable=False,
        default=list,
        server_default=text("'{}'::text[]"),
    )
    locations: Mapped[list[str]] = mapped_column(
        ARRAY(Text()),
        nullable=False,
        default=list,
        server_default=text("'{}'::text[]"),
    )
    remote_ok: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("TRUE"),
    )
    min_stipend_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    min_salary_inr: Mapped[int | None] = mapped_column(Integer, nullable=True)
    graduation_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notification_channels: Mapped[list[str]] = mapped_column(
        ARRAY(Text()),
        nullable=False,
        default=lambda: ["inapp", "email"],
        server_default=text("'{inapp,email}'::text[]"),
    )
    digest_time_local: Mapped[time] = mapped_column(
        Time,
        nullable=False,
        default=lambda: time(8, 0),
        server_default=text("'08:00:00'::time"),
    )
    deadline_reminder_days: Mapped[list[int]] = mapped_column(
        ARRAY(Integer()),
        nullable=False,
        default=lambda: [3, 1],
        server_default=text("'{3,1}'::integer[]"),
    )
    quiet_hours_start: Mapped[time | None] = mapped_column(Time, nullable=True)
    quiet_hours_end: Mapped[time | None] = mapped_column(Time, nullable=True)
