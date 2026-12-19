"""Service layer for HW-R3 Kanban tracker, source analytics, and grounded interview prep."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, ValidationDomainError
from app.db.models.tracker import ApplicationStageEvent, InterviewPrep
from app.db.repositories.profile_repo import ProfileRepository
from app.db.repositories.tracker_repo import (
    VALID_REMINDER_DAYS,
    VALID_TRACKER_STAGES,
    TrackerRepository,
)
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import resolve_privacy_context
from app.llm.prompts.interview_prep_v1 import PROMPT_VERSION
from app.llm.rate_limit import PostgresDailyBudgetStore
from app.llm.router import LLMRouter
from app.schemas.tailoring import TailoringFactPublic
from app.schemas.tracker import (
    InterviewPrepResponse,
    InterviewQuestionPublic,
    SourceAnalyticsRow,
    StageHistoryItemPublic,
    TrackerAnalyticsResponse,
    TrackerBoardResponse,
    TrackerCardPublic,
    TrackerColumnSummary,
    TrackerMoveRequest,
    TrackerStage,
)
from app.tailoring.facts import compute_job_hash, extract_confirmed_facts
from app.tracker.prep_generator import generate_interview_prep
from app.tracker.question_bank import build_question_bank_prep

_COLUMN_DEFS: tuple[tuple[TrackerStage, str], ...] = (
    ("saved", "Saved"),
    ("applied", "Applied"),
    ("interview", "Interview"),
    ("offer", "Offer"),
    ("rejected", "Rejected"),
)

_SOURCE_BUCKETS: tuple[tuple[str, str], ...] = (
    ("greenhouse", "Greenhouse"),
    ("lever", "Lever"),
    ("adzuna", "Adzuna"),
    ("unstop_capture", "Unstop capture"),
    ("manual_csv", "Manual CSV"),
)

_RESPONSE_STAGES = frozenset({"interview", "offer", "rejected"})


def classify_analytics_source(source_kind: str | None, source_label: str | None) -> tuple[str, str]:
    """Map job_sources.kind + Job.source_label to canonical analytics bucket."""
    kind = (source_kind or "").strip().lower()
    label = (source_label or "").strip().lower()
    if kind == "greenhouse":
        return "greenhouse", "Greenhouse"
    if kind == "lever":
        return "lever", "Lever"
    if kind == "adzuna":
        return "adzuna", "Adzuna"
    if kind == "manual_csv":
        return "manual_csv", "Manual CSV"
    if kind == "user_capture":
        if "unstop" in label:
            return "unstop_capture", "Unstop capture"
        return "user_capture", "Student capture"
    return (kind or "other"), (source_label or "Other")


class TrackerService:
    """Coordinates Kanban board state, stage history, reminders, analytics, and interview prep."""

    def __init__(
        self,
        *,
        engine: AsyncEngine,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        router_override: LLMRouter | None = None,
        budget_store_override: PostgresDailyBudgetStore | None = None,
    ) -> None:
        self.engine = engine
        self.session_factory = session_factory
        self.settings = settings
        self._router_override = router_override
        self._budget_store_override = budget_store_override

    def _uses_dev_fake_mode(self) -> bool:
        return (
            self._router_override is None
            and self.settings.app_env != "production"
            and self.settings.interview_prep_use_fake_in_dev
        )

    def _resolve_budget_store(self) -> PostgresDailyBudgetStore | None:
        if self._budget_store_override is not None:
            return self._budget_store_override
        if self._uses_dev_fake_mode():
            return None
        return PostgresDailyBudgetStore(lambda: self.session_factory)

    def _resolve_router(self, db: AsyncSession) -> LLMRouter:
        if self._router_override is not None:
            return self._router_override
        if self._uses_dev_fake_mode():
            fake_settings = self.settings.model_copy(
                update={"llm_primary_provider": "fake", "llm_fallback_provider": ""}
            )
            return LLMRouter(
                fake_settings,
                primary=FakeLLMClient(fake_settings),
                disable_fallback=True,
            )
        return LLMRouter(
            self.settings,
            disable_fallback=True,
            profile_repo=ProfileRepository(db),
        )

    async def get_board(
        self, *, user_id: UUID, now_utc: datetime | None = None
    ) -> TrackerBoardResponse:
        """Return 5-column Kanban board cards, derived No-Reply badges, and history."""
        now = now_utc or datetime.now(UTC)
        no_reply_days = max(1, int(self.settings.tracker_no_reply_days))

        async with self.session_factory() as db:
            repo = TrackerRepository(db)
            rows = await repo.list_tracker_cards(user_id=user_id)
            events_map = await repo.list_stage_events_map(user_id=user_id)
            cached_prep_ids = await repo.list_cached_prep_job_ids(user_id=user_id)

        counts: dict[TrackerStage, int] = {k: 0 for k, _ in _COLUMN_DEFS}
        cards: list[TrackerCardPublic] = []

        for item in rows:
            srow = item.status_row
            job = item.job
            stage_raw = srow.tracker_stage or (
                srow.status if srow.status in VALID_TRACKER_STAGES else "saved"
            )
            stage: TrackerStage = stage_raw  # type: ignore[assignment]
            counts[stage] = counts.get(stage, 0) + 1

            ev_list: list[ApplicationStageEvent] = events_map.get(job.id, [])
            history_out = [
                StageHistoryItemPublic(
                    id=ev.id,
                    from_stage=ev.from_stage,
                    to_stage=ev.to_stage,
                    at=ev.at,
                )
                for ev in ev_list
            ]

            applied_ev = next(
                (ev for ev in reversed(ev_list) if ev.to_stage == "applied"),
                None,
            )
            applied_at = (
                applied_ev.at
                if applied_ev is not None
                else (
                    (srow.tracker_updated_at or srow.updated_at)
                    if stage in {"applied", "interview", "offer", "rejected"}
                    else None
                )
            )
            stage_updated_at = (
                ev_list[-1].at if ev_list else (srow.tracker_updated_at or srow.updated_at)
            )

            days_since_applied: int | None = None
            no_reply_badge = False
            if stage == "applied" and applied_at is not None:
                days_since_applied = max(0, (now - applied_at).days)
                if (now - applied_at) > timedelta(days=no_reply_days):
                    no_reply_badge = True

            reminder_days = (
                int(srow.reminder_interval_days)
                if srow.reminder_interval_days in VALID_REMINDER_DAYS
                else None
            )
            next_reminder_at: datetime | None = None
            if (
                stage == "applied"
                and reminder_days is not None
                and applied_at is not None
                and (srow.last_reminded_at is None or srow.last_reminded_at < applied_at)
            ):
                next_reminder_at = applied_at + timedelta(days=reminder_days)

            _, src_label = classify_analytics_source(item.source_kind, job.source_label)
            cards.append(
                TrackerCardPublic(
                    job_id=job.id,
                    title=job.title,
                    company=job.company,
                    location=job.location,
                    is_remote=bool(job.is_remote),
                    opportunity_type=job.opportunity_type,
                    apply_url=job.apply_url,
                    source_kind=item.source_kind,
                    source_label=job.source_label or src_label,
                    deadline=job.deadline,
                    is_active=bool(job.is_active),
                    stage=stage,
                    no_reply_badge=no_reply_badge,
                    days_since_applied=days_since_applied,
                    applied_at=applied_at,
                    stage_updated_at=stage_updated_at,
                    reminder_interval_days=reminder_days,
                    last_reminded_at=srow.last_reminded_at,
                    next_reminder_at=next_reminder_at,
                    has_cached_interview_prep=job.id in cached_prep_ids,
                    history=history_out,
                )
            )

        columns = [
            TrackerColumnSummary(stage=st, label=lbl, count=counts[st]) for st, lbl in _COLUMN_DEFS
        ]
        return TrackerBoardResponse(
            columns=columns,
            cards=cards,
            no_reply_threshold_days=no_reply_days,
        )

    async def move_card(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        payload: TrackerMoveRequest,
    ) -> TrackerCardPublic:
        """Validate & apply a Kanban stage transition and/or reminder cadence change."""
        if payload.stage is None and not payload.update_reminder:
            raise ValidationDomainError(
                "Provide a target stage or reminder setting to update.",
                code="TRACKER_NO_CHANGES",
            )
        if (
            payload.update_reminder
            and payload.reminder_interval_days is not None
            and payload.reminder_interval_days not in VALID_REMINDER_DAYS
        ):
            raise ValidationDomainError(
                "Reminder interval must be Off, 3, 7, or 14 days.",
                code="TRACKER_INVALID_REMINDER_DAYS",
            )

        async with self.session_factory() as db, db.begin():
            repo = TrackerRepository(db)
            await repo.move_card(
                user_id=user_id,
                job_id=job_id,
                to_stage=payload.stage,
                reminder_interval_days=payload.reminder_interval_days,
                update_reminder=payload.update_reminder,
                default_reminder_days=self.settings.tracker_default_reminder_days,
            )

        board = await self.get_board(user_id=user_id)
        for card in board.cards:
            if card.job_id == job_id:
                return card
        raise NotFoundError("Tracker card not found.")

    async def get_analytics(self, *, user_id: UUID) -> TrackerAnalyticsResponse:
        """Compute per-source applied volume and response rates from stage history."""
        async with self.session_factory() as db:
            repo = TrackerRepository(db)
            rows = await repo.list_tracker_cards(user_id=user_id)
            events_map = await repo.list_stage_events_map(user_id=user_id)

        applied_by_bucket: dict[str, set[UUID]] = {k: set() for k, _ in _SOURCE_BUCKETS}
        responses_by_bucket: dict[str, set[UUID]] = {k: set() for k, _ in _SOURCE_BUCKETS}
        bucket_labels: dict[str, str] = dict(_SOURCE_BUCKETS)

        for item in rows:
            job = item.job
            bkey, blabel = classify_analytics_source(item.source_kind, job.source_label)
            bucket_labels.setdefault(bkey, blabel)
            applied_by_bucket.setdefault(bkey, set())
            responses_by_bucket.setdefault(bkey, set())

            evs = events_map.get(job.id, [])
            reached_stages = {ev.to_stage for ev in evs}
            if item.status_row.tracker_stage in VALID_TRACKER_STAGES:
                reached_stages.add(str(item.status_row.tracker_stage))
            if item.status_row.status == "applied":
                reached_stages.add("applied")

            has_response = bool(reached_stages & _RESPONSE_STAGES)
            has_applied = ("applied" in reached_stages) or has_response
            if has_applied:
                applied_by_bucket[bkey].add(job.id)
            if has_response:
                responses_by_bucket[bkey].add(job.id)

        out_rows: list[SourceAnalyticsRow] = []
        ordered_keys = [k for k, _ in _SOURCE_BUCKETS] + [
            k for k in bucket_labels if k not in dict(_SOURCE_BUCKETS)
        ]
        total_applied = 0
        total_responses = 0
        for key in ordered_keys:
            app_cnt = len(applied_by_bucket.get(key, set()))
            resp_cnt = len(responses_by_bucket.get(key, set()))
            total_applied += app_cnt
            total_responses += resp_cnt
            rate = round((resp_cnt / app_cnt) * 100.0, 1) if app_cnt > 0 else 0.0
            out_rows.append(
                SourceAnalyticsRow(
                    source_key=key,
                    source_label=bucket_labels[key],
                    applied_count=app_cnt,
                    responses_count=resp_cnt,
                    response_rate_pct=rate,
                    small_sample=(0 < app_cnt < 5),
                )
            )

        overall_rate = (
            round((total_responses / total_applied) * 100.0, 1) if total_applied > 0 else 0.0
        )
        return TrackerAnalyticsResponse(
            total_applied=total_applied,
            total_responses=total_responses,
            overall_response_rate_pct=overall_rate,
            small_sample_threshold=5,
            small_sample_note=(
                "A response counts any application that reached Interview, Offer, or Rejected. "
                "Sources with fewer than 5 applications are marked as small samples."
            ),
            sources=out_rows,
        )

    async def get_or_generate_interview_prep(
        self,
        *,
        user_id: UUID,
        job_id: UUID,
        force_refresh: bool = False,
    ) -> InterviewPrepResponse:
        """Return cached or freshly built 8-10 fact-cited interview prep questions."""
        budget_store = self._resolve_budget_store()
        from app.db.repositories.tailoring_repo import TailoringRepository

        async with self.session_factory() as db, db.begin():
            trepo = TrackerRepository(db)
            job_src = await trepo.get_visible_job_with_source(user_id=user_id, job_id=job_id)
            if job_src is None:
                raise NotFoundError("Opportunity not found.")
            job, _ = job_src

            tailor_repo = TailoringRepository(db)
            bundle = await tailor_repo.get_active_confirmed_profile(user_id)
            if bundle is None:
                raise ValidationDomainError(
                    "Please review and confirm your profile before generating interview prep.",
                    code="INTERVIEW_PREP_REQUIRES_CONFIRMED_PROFILE",
                )
            profile, skills, _ = bundle
            user = await tailor_repo.get_user(user_id)
            fact_set = extract_confirmed_facts(
                profile=profile,
                profile_skills=skills,
                fallback_full_name=(user.full_name if user else "Candidate"),
                fallback_email=(user.email if user else None),
            )
            job_hash = compute_job_hash(
                title=job.title,
                required_skills=job.required_skills,
                preferred_skills=job.preferred_skills,
                description_text=job.description_text,
            )

            if not force_refresh:
                cached = await trepo.get_cached_prep(
                    user_id=user_id,
                    job_id=job_id,
                    profile_hash=fact_set.profile_hash,
                    job_hash=job_hash,
                    prompt_version=PROMPT_VERSION,
                )
                if cached is not None:
                    return self._to_prep_response(
                        row=cached,
                        job_title=job.title,
                        company=job.company,
                        required_skills=list(job.required_skills),
                        cached=True,
                    )

            privacy_ctx = resolve_privacy_context(
                user.email if user else None,
                is_synthetic=bool(user and user.email.endswith(("@example.edu", "@example.com"))),
                settings=self.settings,
            )
            router = self._resolve_router(db)
            gen = await generate_interview_prep(
                fact_set=fact_set,
                job_title=job.title,
                required_skills=list(job.required_skills),
                preferred_skills=list(job.preferred_skills),
                router=router,
                settings=self.settings,
                privacy_ctx=privacy_ctx,
                budget_store=budget_store,
            )

            facts_snapshot: list[dict[str, object]] = [
                {
                    "fact_id": f.fact_id,
                    "category": f.category,
                    "title": f.title,
                    "text": f.text,
                    "evidence": f.evidence,
                }
                for f in fact_set.facts
            ]
            # Guarantee 8-10 verified items even if something edge-cased
            questions_out = gen.questions
            if len(questions_out) < 8:
                questions_out = build_question_bank_prep(
                    fact_set=fact_set,
                    job_title=job.title,
                    required_skills=list(job.required_skills),
                    preferred_skills=list(job.preferred_skills),
                    target_count=8,
                )

            saved = await trepo.upsert_prep(
                user_id=user_id,
                job_id=job.id,
                profile_id=fact_set.profile_id,
                profile_hash=fact_set.profile_hash,
                job_hash=job_hash,
                prompt_version=gen.prompt_version,
                model=gen.model,
                provider=gen.provider,
                used_fallback=gen.used_fallback,
                fallback_reason=gen.fallback_reason,
                questions_json=[q.model_dump(mode="json") for q in questions_out],
                facts_json=facts_snapshot,
                input_tokens=gen.input_tokens,
                output_tokens=gen.output_tokens,
            )
            return self._to_prep_response(
                row=saved,
                job_title=job.title,
                company=job.company,
                required_skills=list(job.required_skills),
                cached=False,
            )

    def _to_prep_response(
        self,
        *,
        row: InterviewPrep,
        job_title: str,
        company: str,
        required_skills: list[str],
        cached: bool,
    ) -> InterviewPrepResponse:
        return InterviewPrepResponse(
            id=row.id,
            job_id=row.job_id,
            profile_id=row.profile_id,
            job_title=job_title,
            company=company,
            model=row.model,
            provider=row.provider,
            cached=cached,
            used_fallback=bool(row.used_fallback),
            fallback_reason=row.fallback_reason,
            required_skills=required_skills,
            questions=[
                InterviewQuestionPublic.model_validate(item) for item in (row.questions_json or [])
            ],
            facts=[TailoringFactPublic.model_validate(item) for item in (row.facts_json or [])],
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
