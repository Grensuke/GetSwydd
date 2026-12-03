"""Adzuna India API v1 job source adapter."""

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
from app.jobs.sources.base import JobSource


def _to_opt_nonneg_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        num = round(float(val))
        return num if num >= 0 else None
    except (TypeError, ValueError):
        return None


class AdzunaSource(JobSource):
    """Fetch India engineering/internship roles via the official Adzuna REST API."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        source_name: str = "adzuna_in",
        country: str = "in",
        app_id: str,
        app_key: str,
        queries: list[dict[str, str]],
        results_per_page: int = 50,
        max_pages: int = 2,
        max_days_old: int = 14,
        max_calls_per_run: int = 15,
        max_retries: int = 3,
        circuit_breaker_failures: int = 3,
        requests_per_second: float = 1.0,
        max_raw_bytes: int = 16_384,
    ) -> None:
        super().__init__(max_raw_bytes=max_raw_bytes)
        self.client = client
        self.source_name = source_name
        self.kind = "adzuna"
        self.country = country
        self.app_id = app_id.strip()
        self.app_key = app_key.strip()
        self.extra_secrets = tuple(s for s in (self.app_key, self.app_id) if s)
        self.queries = queries or [{"what": "software intern"}]
        self.results_per_page = max(1, min(results_per_page, 50))
        self.max_pages = max(1, max_pages)
        self.max_days_old = max(1, max_days_old)
        self.max_calls_per_run = max(1, max_calls_per_run)
        self.max_retries = max_retries
        self.rate_limiter = HostRateLimiter(requests_per_second)
        self.circuit_breaker = SourceCircuitBreaker(circuit_breaker_failures)
        self.calls_made = 0

    async def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Paginate configured Adzuna search queries within ADZUNA_MAX_CALLS_PER_RUN."""
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []
        self.calls_made = 0

        if not self.app_id or not self.app_key:
            self.last_fetch_complete = False
            self.last_fetch_warnings.append("skipped_unconfigured: missing Adzuna credentials")
            return

        seen_ids: set[str] = set()
        for query in self.queries:
            what = (query.get("what") or "").strip()
            where = (query.get("where") or "").strip()
            for page in range(1, self.max_pages + 1):
                if self.calls_made >= self.max_calls_per_run:
                    self.last_fetch_complete = False
                    self.last_fetch_warnings.append("adzuna_call_budget_reached")
                    return

                url = f"https://api.adzuna.com/v1/api/jobs/{self.country}/search/{page}"
                params: dict[str, Any] = {
                    "app_id": self.app_id,
                    "app_key": self.app_key,
                    "results_per_page": self.results_per_page,
                    "max_days_old": self.max_days_old,
                    "sort_by": "date",
                }
                if what:
                    params["what"] = what
                if where:
                    params["where"] = where

                self.calls_made += 1
                try:
                    payload = await fetch_json_with_resilience(
                        self.client,
                        url,
                        params=params,
                        rate_limiter=self.rate_limiter,
                        circuit_breaker=self.circuit_breaker,
                        max_retries=self.max_retries,
                        extra_secrets=self.extra_secrets,
                    )
                except JobSourceFetchError as exc:
                    self.last_fetch_complete = False
                    self.last_fetch_errors.append(str(exc))
                    if self.circuit_breaker.opened:
                        self.last_fetch_warnings.append("circuit_breaker_open")
                        return
                    break

                if not isinstance(payload, dict):
                    self.last_fetch_complete = False
                    self.last_fetch_errors.append("Unexpected non-dict payload from Adzuna")
                    break

                results = payload.get("results") or []
                total_count = int(payload.get("count") or 0)
                if not isinstance(results, list):
                    break

                for item in results:
                    if not isinstance(item, dict):
                        continue
                    ext_id = str(item.get("id") or "").strip()
                    if not ext_id or ext_id in seen_ids:
                        continue
                    seen_ids.add(ext_id)

                    created_raw = item.get("created")
                    if since is not None:
                        parsed_created = parse_posted_at(created_raw)
                        if parsed_created is not None and parsed_created < since:
                            continue

                    company_obj = item.get("company")
                    company = (
                        str(company_obj.get("display_name") or "").strip()
                        if isinstance(company_obj, dict)
                        else ""
                    ) or "Unknown Employer"
                    loc_obj = item.get("location")
                    location_raw = (
                        str(loc_obj.get("display_name") or "").strip()
                        if isinstance(loc_obj, dict)
                        else ""
                    )
                    sal_min = _to_opt_nonneg_int(item.get("salary_min"))
                    sal_max = _to_opt_nonneg_int(item.get("salary_max"))
                    has_sal = sal_min is not None or sal_max is not None
                    period: CompensationPeriod = "annual" if has_sal else "unknown"
                    predicted = str(item.get("salary_is_predicted", "0")).strip().lower() in {
                        "1",
                        "true",
                    }
                    commitment = " ".join(
                        part
                        for part in (
                            str(item.get("contract_type") or "").strip(),
                            str(item.get("contract_time") or "").strip(),
                        )
                        if part
                    )
                    yield RawJob(
                        external_id=ext_id,
                        title=str(item.get("title") or "").strip(),
                        company=company,
                        location_raw=location_raw,
                        country_hint="IN" if self.country.lower() == "in" else self.country.upper(),
                        description_html_or_text=str(item.get("description") or ""),
                        apply_url=item.get("redirect_url"),
                        raw_payload=item,
                        commitment=commitment or None,
                        posted_at_raw=created_raw,
                        salary_min=sal_min,
                        salary_max=sal_max,
                        currency="INR" if self.country.lower() == "in" else None,
                        compensation_period=period,
                        is_estimated=predicted if has_sal else False,
                        source_attribution="Jobs by Adzuna",
                    )

                if len(results) < self.results_per_page:
                    break
                if page == self.max_pages and (
                    total_count > page * self.results_per_page
                    or len(results) >= self.results_per_page
                ):
                    # ADR-029: paginated Adzuna feeds truncated at max_pages are never complete
                    self.last_fetch_complete = False
                    if "adzuna_pagination_truncated" not in self.last_fetch_warnings:
                        self.last_fetch_warnings.append("adzuna_pagination_truncated")
