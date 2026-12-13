"""Lever Postings API v0 source adapter (one instance per company site)."""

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
from app.jobs.models import CompensationPeriod, RawJob
from app.jobs.normalize import parse_posted_at
from app.jobs.policy import SourcePolicy
from app.jobs.sources.base import JobSource

_LEVER_INTERVAL_MAP: dict[str, CompensationPeriod] = {
    "year": "annual",
    "annual": "annual",
    "yearly": "annual",
    "annually": "annual",
    "per-year-salary": "annual",
    "per-year": "annual",
    "month": "monthly",
    "monthly": "monthly",
    "per-month-salary": "monthly",
    "per-month": "monthly",
    "hour": "hourly",
    "hourly": "hourly",
    "per-hour-salary": "hourly",
    "per-hour-wage": "hourly",
    "per-hour": "hourly",
}


def _to_opt_nonneg_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        num = round(float(val))
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


def _compose_lever_description(item: dict[str, Any]) -> str:
    parts: list[str] = []
    plain = str(item.get("descriptionPlain") or item.get("descriptionBodyPlain") or "").strip()
    if plain:
        parts.append(plain)
    elif item.get("description"):
        parts.append(str(item["description"]))

    raw_lists = item.get("lists")
    if isinstance(raw_lists, list):
        for section in raw_lists:
            if not isinstance(section, dict):
                continue
            heading = str(section.get("text") or "").strip()
            content_html = str(section.get("content") or "").strip()
            if heading:
                parts.append(heading)
            if content_html:
                parts.append(content_html)

    additional = str(item.get("additionalPlain") or item.get("additional") or "").strip()
    if additional:
        parts.append(additional)
    return "\n\n".join(parts)


class LeverSource(JobSource):
    """Fetch public job postings from a single company's Lever postings endpoint."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        site: str,
        company_name: str | None = None,
        max_retries: int = 3,
        circuit_breaker_failures: int = 3,
        requests_per_second: float = 2.0,
        rate_limiter: HostRateLimiter | None = None,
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
        self.site = site.strip()
        self.company_name = (company_name or self.site.replace("-", " ").title()).strip()
        self.source_name = f"lever:{self.site}"
        self.kind = "lever"
        self.max_retries = max_retries
        self.rate_limiter = (
            rate_limiter if rate_limiter is not None else HostRateLimiter(requests_per_second)
        )
        self.circuit_breaker = SourceCircuitBreaker(circuit_breaker_failures)

    async def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Fetch all open postings for one Lever company site via ?mode=json."""
        self.require_policy("official_api")
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []

        url = f"https://api.lever.co/v0/postings/{self.site}"
        try:
            payload = await fetch_json_with_resilience(
                self.client,
                url,
                params={"mode": "json"},
                rate_limiter=self.rate_limiter,
                circuit_breaker=self.circuit_breaker,
                max_retries=self.max_retries,
            )
        except JobSourceFetchError as exc:
            self.last_fetch_complete = False
            self.last_fetch_errors.append(str(exc))
            return

        if not isinstance(payload, list):
            self.last_fetch_complete = False
            self.last_fetch_errors.append(f"Malformed Lever payload for site '{self.site}'")
            return

        for item in payload:
            if not isinstance(item, dict):
                continue

            created_raw = item.get("createdAt")
            if since is not None:
                parsed_created = parse_posted_at(created_raw)
                if parsed_created is not None and parsed_created < since:
                    continue

            categories = item.get("categories")
            cats = categories if isinstance(categories, dict) else {}
            loc_str = str(cats.get("location") or "").strip()
            if not loc_str and isinstance(cats.get("allLocations"), list):
                locs = [str(x).strip() for x in cats["allLocations"] if str(x).strip()]
                loc_str = ", ".join(locs[:3])

            sal_obj = item.get("salaryRange")
            sal_min: int | None = None
            sal_max: int | None = None
            currency: str | None = None
            period: CompensationPeriod = "unknown"
            if isinstance(sal_obj, dict):
                sal_min = _to_opt_nonneg_int(sal_obj.get("min"))
                sal_max = _to_opt_nonneg_int(sal_obj.get("max"))
                currency = str(sal_obj.get("currency") or "").strip().upper() or None
                raw_interval = str(sal_obj.get("interval") or "").strip().lower()
                period = _LEVER_INTERVAL_MAP.get(raw_interval, "unknown")

            country_raw = item.get("country")
            country_hint = str(country_raw).strip() if isinstance(country_raw, str) else None

            yield RawJob(
                external_id=str(item.get("id") or "").strip(),
                title=str(item.get("text") or "").strip(),
                company=self.company_name,
                location_raw=loc_str,
                country_hint=country_hint,
                workplace_type=(
                    str(item.get("workplaceType")).strip()
                    if item.get("workplaceType") is not None
                    else None
                ),
                commitment=(
                    str(cats.get("commitment")).strip()
                    if cats.get("commitment") is not None
                    else None
                ),
                description_html_or_text=_compose_lever_description(item),
                apply_url=item.get("applyUrl") or item.get("hostedUrl"),
                raw_payload=item,
                posted_at_raw=created_raw,
                salary_min=sal_min,
                salary_max=sal_max,
                currency=currency,
                compensation_period=period,
                source_attribution=self.company_name,
            )
