"""Single canonical job visibility scoping helper enforced across every job query."""

from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_

from app.db.models.job import Job


def visible_jobs_filter(user_id: UUID | None) -> ColumnElement[bool]:
    """Return SQL predicate restricting jobs to shared rows + optional owner's private rows."""
    if user_id is None:
        return Job.visibility == "shared"
    return or_(
        Job.visibility == "shared",
        and_(Job.visibility == "private", Job.owner_user_id == user_id),
    )


def is_job_visible_to_user(job: Job, user_id: UUID | None) -> bool:
    """In-memory companion check mirroring visible_jobs_filter for loaded Job objects."""
    if job.visibility == "shared":
        return True
    if user_id is None:
        return False
    return job.visibility == "private" and job.owner_user_id == user_id
