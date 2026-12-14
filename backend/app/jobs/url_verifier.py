"""Polite, robots.txt-compliant apply_url liveness verification and expiry sweep."""

import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models.job import Job, JobSource
from app.db.repositories.job_scope import visible_jobs_filter
from app.jobs.http import HostRateLimiterRegistry, redact_sensitive_text

logger = get_logger(__name__)

_ATS_DEAD_PAGE_RE = re.compile(
    r"(?i)(?:"
    r"the\s+job\s+you\s+are\s+looking\s+for\s+(?:is\s+no\s+longer\s+(?:open|available)|does\s+not\s+exist)|"
    r"this\s+(?:job|position|posting|role)\s+(?:is\s+no\s+longer\s+(?:available|open)|has\s+(?:been\s+filled|closed|expired))|"
    r"sorry,?\s+we\s+couldn'?t\s+find\s+anything\s+here|"
    r"sorry,?\s+this\s+job\s+posting\s+has\s+expired"
    r")"
)

VerifyOutcomeKind = Literal[
    "alive",
    "dead_status",
    "dead_body",
    "skipped_robots",
    "skipped_transient",
]


@dataclass(frozen=True, slots=True)
class UrlCheckResult:
    """Result of checking a single job's apply_url cleanly."""

    job_id: UUID
    apply_url: str
    outcome: VerifyOutcomeKind
    status_code: int | None = None
    detail: str | None = None


@dataclass(slots=True)
class UrlVerifyBatchSummary:
    """Aggregate summary for a verify-apply-urls batch."""

    checked: int = 0
    alive: int = 0
    deactivated: int = 0
    skipped_robots: int = 0
    skipped_transient: int = 0
    errors: list[str] = field(default_factory=list)


class RobotsPolicyCache:
    """Per-origin robots.txt parser honoring Crawl-delay/Disallow for GetSwydd's User-Agent."""

    def __init__(self, *, client: httpx.AsyncClient, user_agent: str) -> None:
        self._client = client
        self._user_agent = user_agent
        self._parsers: dict[str, RobotFileParser] = {}

    async def can_fetch(
        self,
        url: str,
        *,
        rate_limiter_registry: HostRateLimiterRegistry,
        requests_per_second: float,
    ) -> bool:
        """Return True if robots.txt allows fetching url with our User-Agent."""
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
            return False
        origin = f"{parts.scheme.lower()}://{parts.netloc.lower()}"
        parser = self._parsers.get(origin)
        if parser is None:
            robots_url = f"{origin}/robots.txt"
            limiter = rate_limiter_registry.get_limiter(
                robots_url, requests_per_second=requests_per_second
            )
            await limiter.acquire()
            parser = RobotFileParser()
            parser.set_url(robots_url)
            try:
                resp = await self._client.get(robots_url, timeout=5.0, follow_redirects=True)
                if resp.status_code == 200:
                    parser.parse(resp.text.splitlines())
                elif resp.status_code in {401, 403}:
                    # 401/403 on robots.txt conventionally implies disallow-all conservatively.
                    parser.disallow_all = True  # type: ignore[attr-defined]
                else:
                    parser.parse([])
            except httpx.HTTPError:
                # Transient network failure fetching robots.txt: treat as transient disallow.
                parser.disallow_all = True  # type: ignore[attr-defined]
            self._parsers[origin] = parser
        return parser.can_fetch(self._user_agent, url)


async def check_single_apply_url(
    *,
    job_id: UUID,
    apply_url: str,
    client: httpx.AsyncClient,
    robots_cache: RobotsPolicyCache,
    rate_limiter_registry: HostRateLimiterRegistry,
    requests_per_second: float = 1.0,
) -> UrlCheckResult:
    """Check apply_url respecting robots.txt and rate limits; deactivate only clear dead URLs."""
    allowed = await robots_cache.can_fetch(
        apply_url,
        rate_limiter_registry=rate_limiter_registry,
        requests_per_second=requests_per_second,
    )
    if not allowed:
        return UrlCheckResult(
            job_id=job_id,
            apply_url=apply_url,
            outcome="skipped_robots",
            detail="disallowed_by_robots_txt",
        )

    limiter = rate_limiter_registry.get_limiter(apply_url, requests_per_second=requests_per_second)
    await limiter.acquire()
    try:
        resp = await client.head(apply_url, follow_redirects=True)
        if resp.status_code in {405, 501}:
            await limiter.acquire()
            resp = await client.get(apply_url, follow_redirects=True)
    except httpx.HTTPError as exc:
        return UrlCheckResult(
            job_id=job_id,
            apply_url=apply_url,
            outcome="skipped_transient",
            detail=type(exc).__name__,
        )

    code = resp.status_code
    if code in {404, 410}:
        return UrlCheckResult(
            job_id=job_id,
            apply_url=apply_url,
            outcome="dead_status",
            status_code=code,
        )
    if code in {401, 403, 429} or code >= 500:
        return UrlCheckResult(
            job_id=job_id,
            apply_url=apply_url,
            outcome="skipped_transient",
            status_code=code,
        )
    if 200 <= code < 400:
        if resp.request.method == "GET" and _ATS_DEAD_PAGE_RE.search(resp.text[:8000]):
            return UrlCheckResult(
                job_id=job_id,
                apply_url=apply_url,
                outcome="dead_body",
                status_code=code,
            )
        return UrlCheckResult(
            job_id=job_id,
            apply_url=apply_url,
            outcome="alive",
            status_code=code,
        )
    return UrlCheckResult(
        job_id=job_id,
        apply_url=apply_url,
        outcome="skipped_transient",
        status_code=code,
    )


async def verify_active_apply_urls(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    settings: Settings,
    limit: int = 100,
    source_name: str | None = None,
    dry_run: bool = False,
    requests_per_second: float = 1.0,
    http_client: httpx.AsyncClient | None = None,
) -> UrlVerifyBatchSummary:
    """Verify active job apply_urls politely and mark confirmed 404/410/closed pages expired."""
    summary = UrlVerifyBatchSummary()
    async with session_factory() as db:
        stmt = (
            select(Job)
            .join(JobSource, JobSource.id == Job.source_id)
            .where(
                visible_jobs_filter(None),
                Job.origin != "user_capture",
                Job.apply_url.is_not(None),
                Job.is_active.is_(True),
            )
            .order_by(Job.last_seen_at.asc())
            .limit(max(1, limit))
        )
        if source_name:
            stmt = stmt.where(JobSource.name == source_name)
        jobs = list((await db.execute(stmt)).scalars().all())

    registry = HostRateLimiterRegistry()
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(
        timeout=settings.job_fetch_timeout_seconds,
        headers={"User-Agent": settings.job_fetch_user_agent},
    )
    robots_cache = RobotsPolicyCache(client=client, user_agent=settings.job_fetch_user_agent)
    dead_ids: list[UUID] = []

    try:
        for job in jobs:
            if not job.apply_url:
                continue
            try:
                res = await check_single_apply_url(
                    job_id=job.id,
                    apply_url=job.apply_url,
                    client=client,
                    robots_cache=robots_cache,
                    rate_limiter_registry=registry,
                    requests_per_second=requests_per_second,
                )
            except Exception as exc:  # noqa: BLE001
                summary.errors.append(redact_sensitive_text(f"{job.id}: {exc}"))
                continue

            summary.checked += 1
            if res.outcome == "alive":
                summary.alive += 1
            elif res.outcome in {"dead_status", "dead_body"}:
                dead_ids.append(job.id)
                summary.deactivated += 1
            elif res.outcome == "skipped_robots":
                summary.skipped_robots += 1
            else:
                summary.skipped_transient += 1
    finally:
        if owns_client:
            await client.aclose()

    if dead_ids and not dry_run:
        async with session_factory() as db, db.begin():
            rows = (
                (await db.execute(select(Job).where(Job.id.in_(dead_ids), Job.is_active.is_(True))))
                .scalars()
                .all()
            )
            for row in rows:
                row.is_active = False
                row.deactivation_reason = "expired"

    logger.info(
        "Apply URL verification finished",
        extra={
            "extra_fields": {
                "checked": summary.checked,
                "alive": summary.alive,
                "deactivated": summary.deactivated,
                "skipped_robots": summary.skipped_robots,
                "skipped_transient": summary.skipped_transient,
                "dry_run": dry_run,
            }
        },
    )
    return summary
