"""PostgreSQL repository for full user data export and FK-safe account erasure."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.application import (
    Application,
    ApplicationAnswer,
    ApplicationApprovalLog,
    ApplicationEmailDispatch,
)
from app.db.models.job import Job
from app.db.models.match import Match, MatchRun, UserJobStatus
from app.db.models.notification import Notification
from app.db.models.preference import Preference
from app.db.models.profile import Profile, ProfileSkill
from app.db.models.resume import Resume
from app.db.models.search import SavedSearch
from app.db.models.tailoring import TailoredDocument
from app.db.models.tracker import ApplicationStageEvent, InterviewPrep
from app.db.models.user import (
    AuditEvent,
    AuthToken,
    ExtensionPairingCode,
    ExtensionToken,
    User,
)
from app.db.repositories.job_scope import visible_jobs_filter


@dataclass(frozen=True, slots=True)
class ExportedAccountRows:
    """Strongly typed bundle of all user-scoped records for JSON portability export."""

    user: User
    preference: Preference | None
    resumes: list[Resume]
    profiles: list[Profile]
    profile_skills_by_profile: dict[UUID, list[ProfileSkill]]
    job_statuses: list[tuple[UserJobStatus, Job]]
    matches: list[tuple[Match, Job]]
    notifications: list[Notification]
    captured_jobs: list[Job]
    application_answers: ApplicationAnswer | None
    applications: list[tuple[Application, Job]]
    approval_logs: list[ApplicationApprovalLog]
    email_dispatches: list[ApplicationEmailDispatch]
    saved_searches: list[SavedSearch]
    tailored_documents: list[TailoredDocument]
    stage_events: list[ApplicationStageEvent]
    interview_preps: list[InterviewPrep]


class AccountRepository:
    """User-scoped data portability and permanent deletion queries."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        """Fetch active User row by ID."""
        stmt = select(User).where(User.id == user_id)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def load_export_bundle(self, user_id: UUID) -> ExportedAccountRows | None:
        """Load every record owned by user_id (excludes token hashes & vector blobs)."""
        user = await self.get_user_by_id(user_id)
        if user is None:
            return None

        pref = (
            await self.session.execute(select(Preference).where(Preference.user_id == user_id))
        ).scalar_one_or_none()

        resumes = list(
            (
                await self.session.execute(
                    select(Resume)
                    .where(Resume.user_id == user_id)
                    .order_by(Resume.version_number.asc())
                )
            )
            .scalars()
            .all()
        )

        profiles = list(
            (
                await self.session.execute(
                    select(Profile)
                    .where(Profile.user_id == user_id)
                    .order_by(Profile.version_number.asc())
                )
            )
            .scalars()
            .all()
        )
        profile_ids = [p.id for p in profiles]
        skills_by_prof: dict[UUID, list[ProfileSkill]] = {pid: [] for pid in profile_ids}
        if profile_ids:
            skills = (
                (
                    await self.session.execute(
                        select(ProfileSkill)
                        .where(ProfileSkill.profile_id.in_(profile_ids))
                        .order_by(ProfileSkill.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            for sk in skills:
                skills_by_prof.setdefault(sk.profile_id, []).append(sk)

        status_rows = [
            (r[0], r[1])
            for r in (
                await self.session.execute(
                    select(UserJobStatus, Job)
                    .join(Job, Job.id == UserJobStatus.job_id)
                    .where(UserJobStatus.user_id == user_id, visible_jobs_filter(user_id))
                    .order_by(UserJobStatus.updated_at.desc())
                )
            ).all()
        ]

        match_rows = [
            (r[0], r[1])
            for r in (
                await self.session.execute(
                    select(Match, Job)
                    .join(Job, Job.id == Match.job_id)
                    .where(Match.user_id == user_id, visible_jobs_filter(user_id))
                    .order_by(Match.final_score.desc(), Match.created_at.desc())
                )
            ).all()
        ]

        captured_jobs = list(
            (
                await self.session.execute(
                    select(Job)
                    .where(Job.visibility == "private", Job.owner_user_id == user_id)
                    .order_by(Job.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

        notifications = list(
            (
                await self.session.execute(
                    select(Notification)
                    .where(Notification.user_id == user_id)
                    .order_by(Notification.created_at.desc())
                )
            )
            .scalars()
            .all()
        )

        app_answers = (
            await self.session.execute(
                select(ApplicationAnswer).where(ApplicationAnswer.user_id == user_id)
            )
        ).scalar_one_or_none()

        app_rows = [
            (r[0], r[1])
            for r in (
                await self.session.execute(
                    select(Application, Job)
                    .join(Job, Job.id == Application.job_id)
                    .where(Application.user_id == user_id, visible_jobs_filter(user_id))
                    .order_by(Application.updated_at.desc())
                )
            ).all()
        ]

        approval_logs = list(
            (
                await self.session.execute(
                    select(ApplicationApprovalLog)
                    .where(ApplicationApprovalLog.user_id == user_id)
                    .order_by(ApplicationApprovalLog.approved_at.desc())
                )
            )
            .scalars()
            .all()
        )
        email_dispatches = list(
            (
                await self.session.execute(
                    select(ApplicationEmailDispatch)
                    .where(ApplicationEmailDispatch.user_id == user_id)
                    .order_by(ApplicationEmailDispatch.updated_at.desc())
                )
            )
            .scalars()
            .all()
        )
        saved_searches = list(
            (
                await self.session.execute(
                    select(SavedSearch)
                    .where(SavedSearch.user_id == user_id)
                    .order_by(SavedSearch.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        tailored_documents = list(
            (
                await self.session.execute(
                    select(TailoredDocument)
                    .where(TailoredDocument.user_id == user_id)
                    .order_by(TailoredDocument.updated_at.desc())
                )
            )
            .scalars()
            .all()
        )
        stage_events = list(
            (
                await self.session.execute(
                    select(ApplicationStageEvent)
                    .where(ApplicationStageEvent.user_id == user_id)
                    .order_by(ApplicationStageEvent.at.desc())
                )
            )
            .scalars()
            .all()
        )
        interview_preps = list(
            (
                await self.session.execute(
                    select(InterviewPrep)
                    .where(InterviewPrep.user_id == user_id)
                    .order_by(InterviewPrep.updated_at.desc())
                )
            )
            .scalars()
            .all()
        )

        return ExportedAccountRows(
            user=user,
            preference=pref,
            resumes=resumes,
            profiles=profiles,
            profile_skills_by_profile=skills_by_prof,
            job_statuses=status_rows,
            matches=match_rows,
            notifications=notifications,
            captured_jobs=captured_jobs,
            application_answers=app_answers,
            applications=app_rows,
            approval_logs=approval_logs,
            email_dispatches=email_dispatches,
            saved_searches=saved_searches,
            tailored_documents=tailored_documents,
            stage_events=stage_events,
            interview_preps=interview_preps,
        )

    async def list_resume_storage_keys(self, user_id: UUID) -> list[str]:
        """Return every Resume.storage_key belonging to user_id."""
        stmt = select(Resume.storage_key).where(Resume.user_id == user_id)
        return [str(k) for k in (await self.session.execute(stmt)).scalars().all() if k]

    async def add_audit_event(
        self,
        *,
        user_id: UUID | None,
        event: str,
        meta_json: dict[str, int] | None = None,
    ) -> None:
        """Append non-PII lifecycle event row."""
        self.session.add(AuditEvent(user_id=user_id, event=event, meta_json=meta_json or {}))
        await self.session.flush()

    async def delete_user_cascade(self, user_id: UUID) -> None:
        """Delete user and all dependent rows in FK-safe order inside active transaction."""
        profile_ids_sq = select(Profile.id).where(Profile.user_id == user_id)
        await self.session.execute(
            text("SELECT set_config('getswydd.allow_erasure_cascade', 'on', true)")
        )
        await self.session.execute(
            delete(ApplicationApprovalLog).where(ApplicationApprovalLog.user_id == user_id)
        )
        await self.session.execute(
            delete(ApplicationEmailDispatch).where(ApplicationEmailDispatch.user_id == user_id)
        )
        await self.session.execute(delete(Application).where(Application.user_id == user_id))
        await self.session.execute(
            delete(ApplicationAnswer).where(ApplicationAnswer.user_id == user_id)
        )
        await self.session.execute(delete(Notification).where(Notification.user_id == user_id))
        await self.session.execute(delete(UserJobStatus).where(UserJobStatus.user_id == user_id))
        await self.session.execute(delete(Match).where(Match.user_id == user_id))
        await self.session.execute(delete(MatchRun).where(MatchRun.user_id == user_id))
        await self.session.execute(delete(Job).where(Job.owner_user_id == user_id))
        await self.session.execute(delete(SavedSearch).where(SavedSearch.user_id == user_id))
        await self.session.execute(
            delete(TailoredDocument).where(TailoredDocument.user_id == user_id)
        )
        await self.session.execute(delete(Preference).where(Preference.user_id == user_id))
        await self.session.execute(
            delete(ProfileSkill).where(ProfileSkill.profile_id.in_(profile_ids_sq))
        )
        # Profiles reference resumes with ON DELETE RESTRICT, so profiles MUST be deleted first.
        await self.session.execute(delete(Profile).where(Profile.user_id == user_id))
        await self.session.execute(delete(Resume).where(Resume.user_id == user_id))
        await self.session.execute(
            delete(ExtensionPairingCode).where(ExtensionPairingCode.user_id == user_id)
        )
        await self.session.execute(delete(ExtensionToken).where(ExtensionToken.user_id == user_id))
        await self.session.execute(delete(AuthToken).where(AuthToken.user_id == user_id))
        await self.session.execute(delete(User).where(User.id == user_id))
        await self.session.flush()
