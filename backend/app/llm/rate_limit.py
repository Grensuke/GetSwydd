"""Concurrency-safe RPM/TPM limiters, scoped per-run counters, and DB-backed daily USD budgets."""

import asyncio
import contextlib
import math
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Protocol
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models.profile import LLMBudgetReservation, LLMDailyBudget
from app.db.session import get_session_factory
from app.llm.base import LLMBudgetExceededError, LLMRateLimitError

# Approximate published USD per 1M tokens (conservative upper bounds for budget guardrails)
_MODEL_PRICING_PER_1M: dict[str, tuple[Decimal, Decimal]] = {
    "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.30")),
    "openai/gpt-oss-120b": (Decimal("0.15"), Decimal("0.60")),
    "gemini-3.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    "gemini-3.8-flash": (Decimal("0.30"), Decimal("1.20")),
    "gemini-embedding-001": (Decimal("0.15"), Decimal("0.00")),
    "BAAI/bge-small-en-v1.5": (Decimal("0.00"), Decimal("0.00")),
    "nomic-ai/nomic-embed-text-v1.5-Q": (Decimal("0.00"), Decimal("0.00")),
    "fake-embedding-v1": (Decimal("0.00"), Decimal("0.00")),
}


def estimate_tokens(text: str, *, chars_per_token: float = 3.5) -> int:
    """Conservatively estimate token count from character count without external tokenizers."""
    if not text:
        return 0
    divisor = max(1.0, chars_per_token)
    return max(1, math.ceil(len(text) / divisor))


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Compute estimated USD cost from token counts using configured model rates."""
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model, (Decimal("0.15"), Decimal("0.60")))
    million = Decimal("1000000")
    cost = (Decimal(max(0, input_tokens)) * in_rate / million) + (
        Decimal(max(0, output_tokens)) * out_rate / million
    )
    return cost.quantize(Decimal("0.000001"))


_DURATION_PART_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h|d)(?![a-z])", re.IGNORECASE)
_TRY_AGAIN_RE = re.compile(
    r"try\s+again\s+in\s+((?:\d+(?:\.\d+)?\s*(?:ms|s|m|h|d)(?![a-z])\s*)+)",
    re.IGNORECASE,
)


def parse_duration_seconds(raw: str | None) -> float | None:
    """Parse seconds, Go duration strings (e.g. '19.44s', '1m26.4s', '585ms'), or HTTP dates."""
    if not raw:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        val = float(text)
        return max(0.0, val) if math.isfinite(val) else None
    except ValueError:
        pass

    parts = _DURATION_PART_RE.findall(text)
    if parts:
        mult = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}
        total = sum(float(num) * mult[unit.lower()] for num, unit in parts)
        return max(0.0, total)

    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return max(0.0, (dt - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError):
        return None


def extract_rate_limit_reset_seconds(
    headers: Mapping[str, str] | None,
    error_text: str = "",
) -> tuple[float | None, str | None]:
    """Extract provider retry wait seconds and limit category (TPD/TPM/RPM/RPD) from 429s."""
    lower_hdrs = {k.lower(): v for k, v in (headers or {}).items()}
    candidates: list[float] = []
    for hdr in ("retry-after", "x-ratelimit-reset-tokens", "x-ratelimit-reset-requests"):
        parsed = parse_duration_seconds(lower_hdrs.get(hdr))
        if parsed is not None and parsed > 0:
            candidates.append(parsed)

    msg_match = _TRY_AGAIN_RE.search(error_text or "")
    if msg_match:
        parsed_msg = parse_duration_seconds(msg_match.group(1))
        if parsed_msg is not None and parsed_msg > 0:
            candidates.append(parsed_msg)

    low_msg = (error_text or "").lower()
    limit_kind: str | None = None
    if "tokens per day" in low_msg or "(tpd)" in low_msg:
        limit_kind = "TPD"
    elif "tokens per minute" in low_msg or "(tpm)" in low_msg:
        limit_kind = "TPM"
    elif "requests per day" in low_msg or "(rpd)" in low_msg:
        limit_kind = "RPD"
    elif "requests per minute" in low_msg or "(rpm)" in low_msg:
        limit_kind = "RPM"

    return (max(candidates) if candidates else None), limit_kind


def check_resume_input_token_budget(
    resume_text: str,
    *,
    settings: Settings,
) -> int:
    """Validate resume text fits single-call input token budget; raise cleanly vs truncating."""
    tokens = estimate_tokens(resume_text, chars_per_token=settings.llm_chars_per_token_estimate)
    if tokens > settings.llm_max_input_tokens_resume_parse:
        raise LLMBudgetExceededError(
            f"Resume text requires ~{tokens} input tokens, exceeding single-call limit "
            f"({settings.llm_max_input_tokens_resume_parse})."
        )
    return tokens


@dataclass
class RunCallTracker:
    """Concurrency-safe call counter scoped strictly to a single run/eval/worker execution."""

    limits_by_provider: dict[str, int] = field(default_factory=dict)
    _counts: dict[str, int] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def acquire_slot(self, provider: str, default_limit: int) -> None:
        """Increment call count for provider within this run scope or raise budget error."""
        async with self._lock:
            cap = self.limits_by_provider.get(provider, default_limit)
            used = self._counts.get(provider, 0)
            if used >= cap:
                raise LLMBudgetExceededError(
                    f"{provider} per-run call cap ({cap}) reached for this run."
                )
            self._counts[provider] = used + 1

    async def release_slot(self, provider: str) -> None:
        """Roll back an unexecuted run-scope slot if downstream reservation fails before request."""
        async with self._lock:
            used = self._counts.get(provider, 0)
            if used > 0:
                self._counts[provider] = used - 1

    async def count_for(self, provider: str) -> int:
        """Return calls admitted so far inside this run scope for provider."""
        async with self._lock:
            return self._counts.get(provider, 0)


_ACTIVE_RUN_TRACKER: ContextVar[RunCallTracker | None] = ContextVar(
    "_ACTIVE_RUN_TRACKER", default=None
)


@contextlib.asynccontextmanager
async def llm_run_scope(
    *,
    groq_limit: int | None = None,
    gemini_limit: int | None = None,
) -> AsyncIterator[RunCallTracker]:
    """Bind an isolated per-run call tracker to the current async execution tree."""
    limits: dict[str, int] = {}
    if groq_limit is not None:
        limits["groq"] = groq_limit
    if gemini_limit is not None:
        limits["gemini"] = gemini_limit
    tracker = RunCallTracker(limits_by_provider=limits)
    token = _ACTIVE_RUN_TRACKER.set(tracker)
    try:
        yield tracker
    finally:
        _ACTIVE_RUN_TRACKER.reset(token)


@dataclass(frozen=True)
class BudgetReservation:
    """Handle to a single daily USD budget reservation row."""

    reservation_id: UUID
    provider: str
    utc_day: date
    estimated_cost_usd: Decimal


@dataclass(frozen=True)
class TokenBudgetReservation:
    """Handle to a shared daily token reservation row for a rate-limited feature pool."""

    reservation_id: UUID
    pool_key: str
    utc_day: date
    estimated_tokens: int


@dataclass
class _WindowEntry:
    timestamp: float
    tokens: int
    requests: int = 1


@dataclass
class RateLimitLease:
    """Issued capacity handle ensuring every request reconciles or releases exactly once."""

    provider: str
    estimated_tokens: int
    reservation: BudgetReservation
    _window_entry: _WindowEntry | None = None
    _finalized: bool = False


class DailyBudgetStore(Protocol):
    """Shared concurrency-safe daily USD budget store across workers and replicas."""

    async def reserve(
        self,
        *,
        provider: str,
        estimated_cost_usd: Decimal,
        daily_budget_usd: Decimal,
        ttl_seconds: int = 600,
    ) -> BudgetReservation:
        """Atomically verify and reserve estimated_cost_usd for today's UTC budget."""
        ...

    async def settle(self, reservation: BudgetReservation, *, actual_cost_usd: Decimal) -> None:
        """Reconcile a reservation to exact actual_cost_usd cleanly (idempotent)."""
        ...

    async def release(self, reservation: BudgetReservation) -> None:
        """Release an unused reservation cleanly on provider error/cancellation (idempotent)."""
        ...

    async def inspect_day(
        self, provider: str, *, utc_day: date | None = None
    ) -> tuple[Decimal, Decimal]:
        """Return current (reserved_usd, spent_usd) for provider on utc_day."""
        ...


class InMemoryDailyBudgetStore:
    """In-process atomic daily budget store used strictly for fake/offline unit tests."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._totals: dict[tuple[date, str], list[Decimal]] = {}
        self._reservations: dict[UUID, tuple[date, str, Decimal, str]] = {}

    async def reserve(
        self,
        *,
        provider: str,
        estimated_cost_usd: Decimal,
        daily_budget_usd: Decimal,
        ttl_seconds: int = 600,
    ) -> BudgetReservation:
        """Reserve budget atomically in memory."""
        del ttl_seconds
        utc_day = datetime.now(UTC).date()
        est = max(Decimal("0"), estimated_cost_usd)
        async with self._lock:
            reserved, spent = self._totals.setdefault(
                (utc_day, provider), [Decimal("0"), Decimal("0")]
            )
            if spent + reserved + est > daily_budget_usd:
                raise LLMBudgetExceededError(
                    f"{provider} daily USD budget (${daily_budget_usd}) exceeded."
                )
            self._totals[(utc_day, provider)][0] = reserved + est
            res_id = uuid4()
            self._reservations[res_id] = (utc_day, provider, est, "reserved")
            return BudgetReservation(
                reservation_id=res_id,
                provider=provider,
                utc_day=utc_day,
                estimated_cost_usd=est,
            )

    async def settle(self, reservation: BudgetReservation, *, actual_cost_usd: Decimal) -> None:
        """Move reservation to settled spent USD once."""
        actual = max(Decimal("0"), actual_cost_usd)
        async with self._lock:
            row = self._reservations.get(reservation.reservation_id)
            if row is None or row[3] != "reserved":
                return
            utc_day, provider, orig_est, _ = row
            self._reservations[reservation.reservation_id] = (
                utc_day,
                provider,
                orig_est,
                "settled",
            )
            totals = self._totals.setdefault((utc_day, provider), [Decimal("0"), Decimal("0")])
            totals[0] = max(Decimal("0"), totals[0] - orig_est)
            totals[1] = totals[1] + actual

    async def release(self, reservation: BudgetReservation) -> None:
        """Release reservation back cleanly once."""
        async with self._lock:
            row = self._reservations.get(reservation.reservation_id)
            if row is None or row[3] != "reserved":
                return
            utc_day, provider, orig_est, _ = row
            self._reservations[reservation.reservation_id] = (
                utc_day,
                provider,
                orig_est,
                "released",
            )
            totals = self._totals.setdefault((utc_day, provider), [Decimal("0"), Decimal("0")])
            totals[0] = max(Decimal("0"), totals[0] - orig_est)

    async def inspect_day(
        self, provider: str, *, utc_day: date | None = None
    ) -> tuple[Decimal, Decimal]:
        """Inspect reserved and spent USD totals."""
        target = utc_day or datetime.now(UTC).date()
        async with self._lock:
            totals = self._totals.get((target, provider))
            if totals is None:
                return Decimal("0"), Decimal("0")
            return totals[0], totals[1]


class PostgresDailyBudgetStore:
    """PostgreSQL FOR UPDATE daily budget store shared safely across workers and restarts."""

    def __init__(
        self,
        session_factory_provider: Callable[[], async_sessionmaker[AsyncSession]] | None = None,
    ) -> None:
        self._session_factory_provider = session_factory_provider or _resolve_budget_session_factory

    async def reserve(
        self,
        *,
        provider: str,
        estimated_cost_usd: Decimal,
        daily_budget_usd: Decimal,
        ttl_seconds: int = 600,
    ) -> BudgetReservation:
        """Atomically lock (utc_day, provider), sweep expired leases, check cap, and reserve."""
        now = datetime.now(UTC)
        utc_day = now.date()
        est = max(Decimal("0"), estimated_cost_usd).quantize(Decimal("0.000001"))

        try:
            factory = self._session_factory_provider()
            async with factory() as session:
                await session.execute(
                    pg_insert(LLMDailyBudget)
                    .values(
                        utc_day=utc_day,
                        provider=provider,
                        reserved_usd=Decimal("0"),
                        spent_usd=Decimal("0"),
                    )
                    .on_conflict_do_nothing(
                        index_elements=[LLMDailyBudget.utc_day, LLMDailyBudget.provider]
                    )
                )
                budget = (
                    await session.execute(
                        select(LLMDailyBudget)
                        .where(
                            LLMDailyBudget.utc_day == utc_day,
                            LLMDailyBudget.provider == provider,
                        )
                        .with_for_update()
                    )
                ).scalar_one()

                # Recover any expired orphaned reservations after crashes/restarts.
                expired_stmt = (
                    update(LLMBudgetReservation)
                    .where(
                        LLMBudgetReservation.utc_day == utc_day,
                        LLMBudgetReservation.provider == provider,
                        LLMBudgetReservation.status == "reserved",
                        LLMBudgetReservation.expires_at < now,
                    )
                    .values(status="released", settled_at=now)
                    .returning(LLMBudgetReservation.reserved_usd)
                )
                expired_rows = list((await session.execute(expired_stmt)).scalars().all())
                if expired_rows:
                    reclaimed = sum((Decimal(v) for v in expired_rows), Decimal("0"))
                    budget.reserved_usd = max(
                        Decimal("0"), Decimal(budget.reserved_usd) - reclaimed
                    )

                projected = Decimal(budget.spent_usd) + Decimal(budget.reserved_usd) + est
                if projected > daily_budget_usd:
                    await session.rollback()
                    raise LLMBudgetExceededError(
                        f"{provider} daily USD budget (${daily_budget_usd}) exceeded "
                        f"(spent=${budget.spent_usd}, reserved=${budget.reserved_usd})."
                    )

                res_row = LLMBudgetReservation(
                    utc_day=utc_day,
                    provider=provider,
                    reserved_usd=est,
                    status="reserved",
                    expires_at=now + timedelta(seconds=ttl_seconds),
                )
                session.add(res_row)
                budget.reserved_usd = Decimal(budget.reserved_usd) + est
                await session.commit()
                return BudgetReservation(
                    reservation_id=res_row.id,
                    provider=provider,
                    utc_day=utc_day,
                    estimated_cost_usd=est,
                )
        except LLMBudgetExceededError:
            raise
        except SQLAlchemyError as exc:
            raise LLMBudgetExceededError(
                f"{provider} daily budget storage is unavailable; failing closed."
            ) from exc

    async def _finalize(
        self,
        reservation: BudgetReservation,
        *,
        new_status: str,
        actual_cost_usd: Decimal | None,
    ) -> None:
        now = datetime.now(UTC)
        actual_q = (
            max(Decimal("0"), actual_cost_usd).quantize(Decimal("0.000001"))
            if actual_cost_usd is not None
            else None
        )
        try:
            factory = self._session_factory_provider()
            async with factory() as session:
                budget = (
                    await session.execute(
                        select(LLMDailyBudget)
                        .where(
                            LLMDailyBudget.utc_day == reservation.utc_day,
                            LLMDailyBudget.provider == reservation.provider,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()

                upd_stmt = (
                    update(LLMBudgetReservation)
                    .where(
                        LLMBudgetReservation.id == reservation.reservation_id,
                        LLMBudgetReservation.status == "reserved",
                    )
                    .values(
                        status=new_status,
                        actual_usd=actual_q,
                        settled_at=now,
                    )
                    .returning(LLMBudgetReservation.reserved_usd)
                )
                orig_reserved = (await session.execute(upd_stmt)).scalar_one_or_none()
                if orig_reserved is None:
                    await session.rollback()
                    return
                if budget is not None:
                    budget.reserved_usd = max(
                        Decimal("0"),
                        Decimal(budget.reserved_usd) - Decimal(orig_reserved),
                    )
                    if new_status == "settled" and actual_q is not None:
                        budget.spent_usd = Decimal(budget.spent_usd) + actual_q
                await session.commit()
        except SQLAlchemyError as exc:
            raise LLMBudgetExceededError(
                f"{reservation.provider} budget reconciliation failed against database storage."
            ) from exc

    async def settle(self, reservation: BudgetReservation, *, actual_cost_usd: Decimal) -> None:
        """Reconcile a reservation into finalized spent_usd atomically (idempotent)."""
        await self._finalize(
            reservation,
            new_status="settled",
            actual_cost_usd=actual_cost_usd,
        )

    async def release(self, reservation: BudgetReservation) -> None:
        """Release an unused reservation back into daily headroom atomically (idempotent)."""
        await self._finalize(reservation, new_status="released", actual_cost_usd=None)

    async def inspect_day(
        self, provider: str, *, utc_day: date | None = None
    ) -> tuple[Decimal, Decimal]:
        """Inspect shared persisted (reserved_usd, spent_usd) for provider."""
        target_day = utc_day or datetime.now(UTC).date()
        factory = self._session_factory_provider()
        async with factory() as session:
            row = (
                await session.execute(
                    select(LLMDailyBudget).where(
                        LLMDailyBudget.utc_day == target_day,
                        LLMDailyBudget.provider == provider,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return Decimal("0"), Decimal("0")
            return Decimal(row.reserved_usd), Decimal(row.spent_usd)

    async def reserve_tokens(
        self,
        *,
        pool_key: str,
        estimated_tokens: int,
        daily_token_cap: int,
        ttl_seconds: int = 300,
    ) -> TokenBudgetReservation:
        """Atomically lock (utc_day, pool_key), reclaim expired leases, and reserve tokens."""
        now = datetime.now(UTC)
        utc_day = now.date()
        est = max(0, int(estimated_tokens))
        cap = max(0, int(daily_token_cap))

        try:
            factory = self._session_factory_provider()
            async with factory() as session:
                await session.execute(
                    pg_insert(LLMDailyBudget)
                    .values(
                        utc_day=utc_day,
                        provider=pool_key,
                        reserved_usd=Decimal("0"),
                        spent_usd=Decimal("0"),
                        reserved_tokens=0,
                        spent_tokens=0,
                    )
                    .on_conflict_do_nothing(
                        index_elements=[LLMDailyBudget.utc_day, LLMDailyBudget.provider]
                    )
                )
                budget = (
                    await session.execute(
                        select(LLMDailyBudget)
                        .where(
                            LLMDailyBudget.utc_day == utc_day,
                            LLMDailyBudget.provider == pool_key,
                        )
                        .with_for_update()
                    )
                ).scalar_one()

                expired_stmt = (
                    update(LLMBudgetReservation)
                    .where(
                        LLMBudgetReservation.utc_day == utc_day,
                        LLMBudgetReservation.provider == pool_key,
                        LLMBudgetReservation.status == "reserved",
                        LLMBudgetReservation.expires_at < now,
                    )
                    .values(status="released", settled_at=now)
                    .returning(LLMBudgetReservation.reserved_tokens)
                )
                expired_rows = list((await session.execute(expired_stmt)).scalars().all())
                if expired_rows:
                    reclaimed = sum(int(v) for v in expired_rows)
                    budget.reserved_tokens = max(0, int(budget.reserved_tokens) - reclaimed)

                projected = int(budget.spent_tokens) + int(budget.reserved_tokens) + est
                if projected > cap:
                    await session.rollback()
                    raise LLMBudgetExceededError(
                        f"{pool_key} daily token budget ({cap}) exceeded "
                        f"(spent={budget.spent_tokens}, reserved={budget.reserved_tokens})."
                    )

                res_row = LLMBudgetReservation(
                    utc_day=utc_day,
                    provider=pool_key,
                    reserved_usd=Decimal("0"),
                    reserved_tokens=est,
                    status="reserved",
                    expires_at=now + timedelta(seconds=ttl_seconds),
                )
                session.add(res_row)
                budget.reserved_tokens = int(budget.reserved_tokens) + est
                await session.commit()
                return TokenBudgetReservation(
                    reservation_id=res_row.id,
                    pool_key=pool_key,
                    utc_day=utc_day,
                    estimated_tokens=est,
                )
        except LLMBudgetExceededError:
            raise
        except SQLAlchemyError as exc:
            raise LLMBudgetExceededError(
                f"{pool_key} daily token budget storage is unavailable; failing closed."
            ) from exc

    async def inspect_token_pool(
        self,
        pool_key: str,
        *,
        daily_token_cap: int,
        utc_day: date | None = None,
    ) -> tuple[int, int, str, bool]:
        """Return (remaining_tokens, daily_cap, reset_at_iso, exhausted) for pool_key."""
        target_day = utc_day or datetime.now(UTC).date()
        reset_dt = datetime(
            target_day.year, target_day.month, target_day.day, tzinfo=UTC
        ) + timedelta(days=1)
        cap = max(0, int(daily_token_cap))
        factory = self._session_factory_provider()
        try:
            async with factory() as session:
                row = (
                    await session.execute(
                        select(LLMDailyBudget).where(
                            LLMDailyBudget.utc_day == target_day,
                            LLMDailyBudget.provider == pool_key,
                        )
                    )
                ).scalar_one_or_none()
                used = int(row.spent_tokens) + int(row.reserved_tokens) if row is not None else 0
        except SQLAlchemyError:
            used = 0
        remaining = max(0, cap - used)
        exhausted = remaining <= 0
        return remaining, cap, reset_dt.isoformat(), exhausted

    async def _finalize_tokens(
        self,
        reservation: TokenBudgetReservation,
        *,
        new_status: str,
        actual_tokens: int | None,
    ) -> None:
        now = datetime.now(UTC)
        actual_val = max(0, int(actual_tokens)) if actual_tokens is not None else None
        try:
            factory = self._session_factory_provider()
            async with factory() as session:
                budget = (
                    await session.execute(
                        select(LLMDailyBudget)
                        .where(
                            LLMDailyBudget.utc_day == reservation.utc_day,
                            LLMDailyBudget.provider == reservation.pool_key,
                        )
                        .with_for_update()
                    )
                ).scalar_one_or_none()

                upd_stmt = (
                    update(LLMBudgetReservation)
                    .where(
                        LLMBudgetReservation.id == reservation.reservation_id,
                        LLMBudgetReservation.status == "reserved",
                    )
                    .values(
                        status=new_status,
                        actual_tokens=actual_val,
                        settled_at=now,
                    )
                    .returning(LLMBudgetReservation.reserved_tokens)
                )
                orig_reserved = (await session.execute(upd_stmt)).scalar_one_or_none()
                if orig_reserved is None:
                    await session.rollback()
                    return
                if budget is not None:
                    budget.reserved_tokens = max(
                        0,
                        int(budget.reserved_tokens) - int(orig_reserved),
                    )
                    if new_status == "settled" and actual_val is not None:
                        budget.spent_tokens = int(budget.spent_tokens) + actual_val
                await session.commit()
        except SQLAlchemyError as exc:
            raise LLMBudgetExceededError(
                f"{reservation.pool_key} token reconciliation failed against database storage."
            ) from exc

    async def settle_tokens(
        self, reservation: TokenBudgetReservation, *, actual_tokens: int
    ) -> None:
        """Reconcile a token reservation into finalized spent_tokens cleanly (idempotent)."""
        await self._finalize_tokens(
            reservation,
            new_status="settled",
            actual_tokens=actual_tokens,
        )

    async def release_tokens(self, reservation: TokenBudgetReservation) -> None:
        """Release an unused token reservation cleanly back to daily pool (idempotent)."""
        await self._finalize_tokens(
            reservation,
            new_status="released",
            actual_tokens=None,
        )

    async def inspect_token_day(
        self, pool_key: str, *, utc_day: date | None = None
    ) -> tuple[int, int]:
        """Inspect shared persisted (reserved_tokens, spent_tokens) for pool_key."""
        target_day = utc_day or datetime.now(UTC).date()
        factory = self._session_factory_provider()
        async with factory() as session:
            row = (
                await session.execute(
                    select(LLMDailyBudget).where(
                        LLMDailyBudget.utc_day == target_day,
                        LLMDailyBudget.provider == pool_key,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return 0, 0
            return int(row.reserved_tokens), int(row.spent_tokens)


_BUDGET_SESSION_FACTORY_OVERRIDE: async_sessionmaker[AsyncSession] | None = None


def set_budget_session_factory_override(
    factory: async_sessionmaker[AsyncSession] | None,
) -> None:
    """Override session factory used by PostgresDailyBudgetStore (for isolated pytest DBs)."""
    global _BUDGET_SESSION_FACTORY_OVERRIDE
    _BUDGET_SESSION_FACTORY_OVERRIDE = factory


def _resolve_budget_session_factory() -> async_sessionmaker[AsyncSession]:
    if _BUDGET_SESSION_FACTORY_OVERRIDE is not None:
        return _BUDGET_SESSION_FACTORY_OVERRIDE
    return get_session_factory()


@dataclass
class ProviderRateLimiter:
    """Async sliding-window RPM/TPM limiter paired with shared DB daily reservations."""

    provider: str
    rpm_limit: int
    tpm_limit: int
    max_calls_per_run: int
    daily_budget_usd: Decimal
    budget_store: DailyBudgetStore
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _window: deque[_WindowEntry] = field(default_factory=deque)
    _cooldown_until: float = 0.0

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self._window and self._window[0].timestamp < cutoff:
            self._window.popleft()

    async def note_provider_backoff(
        self,
        wait_seconds: float,
        *,
        max_cooldown_seconds: float = 300.0,
    ) -> float:
        """Record a server-instructed Retry-After/reset cooldown shared across callers."""
        bounded = max(0.0, min(wait_seconds, max_cooldown_seconds))
        async with self._lock:
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + bounded)
        return bounded

    async def acquire(
        self,
        *,
        estimated_tokens: int,
        estimated_cost_usd: Decimal,
        request_count: int = 1,
        max_wait_seconds: float = 15.0,
    ) -> RateLimitLease:
        """Enforce scoped run call limit, RPM/TPM quota, and atomic shared daily USD budget."""
        req_count = max(1, request_count)
        if estimated_tokens > self.tpm_limit:
            raise LLMRateLimitError(
                f"Estimated request tokens ({estimated_tokens}) exceed {self.provider} "
                f"per-minute quota ({self.tpm_limit} TPM)."
            )
        if req_count > self.rpm_limit:
            raise LLMRateLimitError(
                f"Request batch items ({req_count}) exceed {self.provider} "
                f"per-minute quota ({self.rpm_limit} RPM)."
            )

        run_tracker = _ACTIVE_RUN_TRACKER.get()
        if run_tracker is not None:
            await run_tracker.acquire_slot(self.provider, self.max_calls_per_run)

        # For background/batch callers (>= 60s), allow waiting past a fixed 70s wall when
        # waiting for 60s sliding-window drains plus bounded server reset cooldowns.
        effective_wait_cap = (
            max(max_wait_seconds, 180.0) if max_wait_seconds >= 60.0 else max_wait_seconds
        )
        deadline = time.monotonic() + effective_wait_cap
        window_entry: _WindowEntry | None = None
        try:
            while True:
                wait_for = 0.0
                async with self._lock:
                    now = time.monotonic()
                    self._prune(now)
                    cooldown_wait = max(0.0, self._cooldown_until - now)
                    used_tokens = sum(entry.tokens for entry in self._window)
                    used_requests = sum(entry.requests for entry in self._window)
                    if (
                        cooldown_wait <= 0.0
                        and (used_requests + req_count <= self.rpm_limit)
                        and (used_tokens + estimated_tokens <= self.tpm_limit)
                    ):
                        window_entry = _WindowEntry(
                            timestamp=now,
                            tokens=estimated_tokens,
                            requests=req_count,
                        )
                        self._window.append(window_entry)
                        break
                    window_wait = (
                        max(0.05, (self._window[0].timestamp + 60.0) - now)
                        if self._window
                        and (
                            used_requests + req_count > self.rpm_limit
                            or used_tokens + estimated_tokens > self.tpm_limit
                        )
                        else 0.0
                    )
                    wait_for = max(window_wait, cooldown_wait, 0.05)
                    if cooldown_wait > 0.0 and max_wait_seconds >= 60.0:
                        deadline = max(deadline, self._cooldown_until + 60.0)

                if time.monotonic() + wait_for > deadline:
                    raise LLMRateLimitError(
                        f"{self.provider} local RPM/TPM limiter exhausted wait budget.",
                        retry_after_seconds=wait_for,
                    )
                await asyncio.sleep(min(wait_for, 2.0))

            reservation = await self.budget_store.reserve(
                provider=self.provider,
                estimated_cost_usd=estimated_cost_usd,
                daily_budget_usd=self.daily_budget_usd,
            )
        except BaseException:
            if window_entry is not None:
                async with self._lock:
                    with contextlib.suppress(ValueError):
                        self._window.remove(window_entry)
            if run_tracker is not None:
                await run_tracker.release_slot(self.provider)
            raise

        return RateLimitLease(
            provider=self.provider,
            estimated_tokens=estimated_tokens,
            reservation=reservation,
            _window_entry=window_entry,
        )

    async def commit_lease(
        self,
        lease: RateLimitLease,
        *,
        actual_tokens: int,
        actual_cost_usd: Decimal,
    ) -> None:
        """Adjust local TPM entry to actual completion usage & time and settle USD spend once."""
        if lease._finalized:
            return
        lease._finalized = True
        async with self._lock:
            now = time.monotonic()
            self._prune(now)
            if lease._window_entry is not None and actual_tokens >= 0:
                lease._window_entry.tokens = actual_tokens
                lease._window_entry.timestamp = now
        await self.budget_store.settle(lease.reservation, actual_cost_usd=actual_cost_usd)

    async def release_lease(self, lease: RateLimitLease) -> None:
        """Release unused reservation on failed/aborted provider attempt (once, idempotent)."""
        if lease._finalized:
            return
        lease._finalized = True
        async with self._lock:
            if lease._window_entry is not None:
                with contextlib.suppress(ValueError):
                    self._window.remove(lease._window_entry)
        await self.budget_store.release(lease.reservation)


_LIMITERS: dict[str, ProviderRateLimiter] = {}


def get_provider_rate_limiter(
    provider: str,
    settings: Settings,
    *,
    budget_store: DailyBudgetStore | None = None,
) -> ProviderRateLimiter:
    """Return shared ProviderRateLimiter backed by PostgreSQL for billed providers."""
    limiter = _LIMITERS.get(provider)
    if limiter is not None and budget_store is None:
        return limiter

    store: DailyBudgetStore
    if budget_store is not None:
        store = budget_store
    elif provider in {"groq", "gemini"}:
        store = PostgresDailyBudgetStore()
    else:
        store = InMemoryDailyBudgetStore()

    if provider == "groq":
        limiter = ProviderRateLimiter(
            provider="groq",
            rpm_limit=settings.groq_rpm_limit,
            tpm_limit=settings.groq_tpm_limit,
            max_calls_per_run=settings.groq_max_calls_per_run,
            daily_budget_usd=Decimal(str(settings.groq_daily_budget_usd)),
            budget_store=store,
        )
    elif provider == "gemini":
        limiter = ProviderRateLimiter(
            provider="gemini",
            rpm_limit=settings.gemini_rpm_limit,
            tpm_limit=settings.gemini_tpm_limit,
            max_calls_per_run=settings.gemini_max_calls_per_run,
            daily_budget_usd=Decimal(str(settings.gemini_daily_budget_usd)),
            budget_store=store,
        )
    else:
        limiter = ProviderRateLimiter(
            provider=provider,
            rpm_limit=10_000,
            tpm_limit=10_000_000,
            max_calls_per_run=10_000,
            daily_budget_usd=Decimal("1000"),
            budget_store=store,
        )
    if budget_store is None:
        _LIMITERS[provider] = limiter
    return limiter


def reset_provider_rate_limiters() -> None:
    """Clear shared limiters (for isolated unit/integration tests)."""
    _LIMITERS.clear()


async def backoff_sleep(seconds: float) -> None:
    """Sleep asynchronously using rate_limit's asyncio binding (test-patchable)."""
    await asyncio.sleep(max(0.0, seconds))
