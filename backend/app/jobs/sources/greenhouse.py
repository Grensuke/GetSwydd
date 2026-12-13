"""Greenhouse Job Board API v1 source adapter (one instance per company board)."""

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx

from app.jobs.http import (
    HostRateLimiter,
    JobSourceFetchError,
    SourceCircuitBreaker,
    fetch_json_with_resilience,
)
from app.jobs.models import RawJob
from app.jobs.normalize import parse_deadline_date, parse_posted_at
from app.jobs.policy import SourcePolicy
from app.jobs.sources.base import JobSource


class GreenhouseSource(JobSource):
    """Fetch public job postings from a single company's Greenhouse job board."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        board_token: str,
        max_retries: int = 3,
        circuit_breaker_failures: int = 3,
        requests_per_second: float = 2.0,
        rate_limiter: HostRateLimiter | None = None,
        fetch_detail_on_missing_dates: bool = True,
        max_detail_fetches: int = 15,
        max_raw_bytes: int = 16_384,
        max_description_chars: int = 30_000,
        target_timezone: str = "Asia/Kolkata",
        source_policy: SourcePolicy | None = None,
    ) -> None:
        super().__init__(
            max_raw_bytes=max_raw_bytes,
            max_description_chars=max_description_chars,
            target_timezone=target_timezone,
            source_policy=source_policy,
        )
        self.client = client
        self.board_token = board_token.strip()
        self.source_name = f"greenhouse:{self.board_token}"
        self.kind = "greenhouse"
        self.max_retries = max_retries
        self.rate_limiter = (
            rate_limiter if rate_limiter is not None else HostRateLimiter(requests_per_second)
        )
        self.circuit_breaker = SourceCircuitBreaker(circuit_breaker_failures)
        self.fetch_detail_on_missing_dates = fetch_detail_on_missing_dates
        self.max_detail_fetches = max(0, max_detail_fetches)

    async def _fetch_job_detail(self, job_id: str) -> dict[str, Any] | None:
        detail_url = f"https://boards-api.greenhouse.io/v1/boards/{self.board_token}/jobs/{job_id}"
        try:
            detail_payload = await fetch_json_with_resilience(
                self.client,
                detail_url,
                rate_limiter=self.rate_limiter,
                circuit_breaker=self.circuit_breaker,
                max_retries=self.max_retries,
            )
        except JobSourceFetchError as exc:
            self.last_fetch_warnings.append(f"detail_fallback_failed:{job_id}:{exc}")
            return None
        return detail_payload if isinstance(detail_payload, dict) else None

    async def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Fetch all open jobs for one Greenhouse board via ?content=true (+ detail fallback)."""
        self.require_policy("official_api")
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []

        url = f"https://boards-api.greenhouse.io/v1/boards/{self.board_token}/jobs"
        try:
            payload = await fetch_json_with_resilience(
                self.client,
                url,
                params={"content": "true"},
                rate_limiter=self.rate_limiter,
                circuit_breaker=self.circuit_breaker,
                max_retries=self.max_retries,
            )
        except JobSourceFetchError as exc:
            self.last_fetch_complete = False
            self.last_fetch_errors.append(str(exc))
            return

        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            self.last_fetch_complete = False
            self.last_fetch_errors.append(
                f"Malformed Greenhouse payload for board '{self.board_token}'"
            )
            return

        default_company = self.board_token.replace("-", " ").title()
        items: list[Any] = payload["jobs"]
        detail_calls = 0
        for item in items:
            if not isinstance(item, dict):
                continue

            merged_item = dict(item)
            item_id = str(merged_item.get("id") or "").strip()
            if (
                "first_published" not in merged_item
                and self.fetch_detail_on_missing_dates
                and item_id
                and detail_calls < self.max_detail_fetches
                and not self.circuit_breaker.opened
            ):
                detail_calls += 1
                detail = await self._fetch_job_detail(item_id)
                if detail is not None:
                    for key in (
                        "first_published",
                        "application_deadline",
                        "company_name",
                        "content",
                    ):
                        if key in detail and (key not in merged_item or merged_item[key] is None):
                            merged_item[key] = detail[key]

            # Strictly use first_published; never substitute updated_at (last recruiter edit)
            first_published = merged_item.get("first_published")
            if since is not None:
                parsed_pub = parse_posted_at(first_published)
                if parsed_pub is not None and parsed_pub < since:
                    continue

            loc_obj = merged_item.get("location")
            location_raw = (
                str(loc_obj.get("name") or "").strip() if isinstance(loc_obj, dict) else ""
            )
            company = str(merged_item.get("company_name") or "").strip() or default_company
            deadline_raw = merged_item.get("application_deadline")
            has_deadline = (
                parse_deadline_date(deadline_raw, target_timezone=self.target_timezone) is not None
            )

            yield RawJob(
                external_id=item_id,
                title=str(merged_item.get("title") or "").strip(),
                company=company,
                location_raw=location_raw,
                description_html_or_text=str(merged_item.get("content") or ""),
                apply_url=merged_item.get("absolute_url"),
                raw_payload=merged_item,
                posted_at_raw=first_published,
                deadline_raw=deadline_raw,
                deadline_source="source_field" if has_deadline else "none",
                deadline_confidence=1.0 if has_deadline else None,
                source_attribution=company,
            )
