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
        max_raw_bytes: int = 16_384,
    ) -> None:
        super().__init__(max_raw_bytes=max_raw_bytes)
        self.client = client
        self.board_token = board_token.strip()
        self.source_name = f"greenhouse:{self.board_token}"
        self.kind = "greenhouse"
        self.max_retries = max_retries
        self.rate_limiter = HostRateLimiter(requests_per_second)
        self.circuit_breaker = SourceCircuitBreaker(circuit_breaker_failures)

    async def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Fetch all open jobs for one Greenhouse board via ?content=true."""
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
        for item in items:
            if not isinstance(item, dict):
                continue

            # Strictly use first_published; never substitute updated_at (last recruiter edit)
            first_published = item.get("first_published")
            if since is not None:
                parsed_pub = parse_posted_at(first_published)
                if parsed_pub is not None and parsed_pub < since:
                    continue

            loc_obj = item.get("location")
            location_raw = (
                str(loc_obj.get("name") or "").strip() if isinstance(loc_obj, dict) else ""
            )
            company = str(item.get("company_name") or "").strip() or default_company
            deadline_raw = item.get("application_deadline")
            has_deadline = parse_deadline_date(deadline_raw) is not None

            yield RawJob(
                external_id=str(item.get("id") or "").strip(),
                title=str(item.get("title") or "").strip(),
                company=company,
                location_raw=location_raw,
                description_html_or_text=str(item.get("content") or ""),
                apply_url=item.get("absolute_url"),
                raw_payload=item,
                posted_at_raw=first_published,
                deadline_raw=deadline_raw,
                deadline_source="source_field" if has_deadline else "none",
                deadline_confidence=1.0 if has_deadline else None,
                source_attribution=company,
            )
