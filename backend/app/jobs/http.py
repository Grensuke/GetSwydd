"""Resilient async HTTP fetching with credential redaction, rate pacing, and circuit breaker."""

import asyncio
import random
import re
import time
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:app_key|app_id|api_key|token|secret|key|password)=)([^&#\s'\"]+)"
)
_SENSITIVE_JSON_KEYS = frozenset(
    {"app_key", "app_id", "api_key", "token", "secret", "password", "authorization"}
)
_RETRYABLE_STATUS_CODES = frozenset({408, 425, 429, 500, 502, 503, 504})


class JobSourceFetchError(Exception):
    """Domain error for failed upstream job-source fetches with redacted diagnostics."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        extra_secrets: Sequence[str] = (),
    ) -> None:
        self.status_code = status_code
        self.retryable = retryable
        super().__init__(redact_sensitive_text(message, extra_secrets))


class JobSourceRateLimitError(JobSourceFetchError):
    """Raised when upstream source enforces HTTP 429 or run quota cap."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        extra_secrets: Sequence[str] = (),
    ) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__(
            message,
            status_code=429,
            retryable=True,
            extra_secrets=extra_secrets,
        )


class CircuitBreakerOpenError(JobSourceFetchError):
    """Raised when consecutive failures trip the per-source circuit breaker."""


def redact_sensitive_text(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """Mask query-param credentials and explicit secret tokens from logs, URLs, and errors."""
    if not text:
        return ""
    masked = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)
    for secret in extra_secrets:
        token = (secret or "").strip()
        if len(token) >= 4 and token in masked:
            masked = masked.replace(token, "[REDACTED]")
    return masked


def redact_json_secrets(value: Any, extra_secrets: Sequence[str] = ()) -> Any:
    """Recursively redact sensitive keys and query-param tokens in JSON-like payloads."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if key_str.lower() in _SENSITIVE_JSON_KEYS:
                cleaned[key_str] = "[REDACTED]"
            else:
                cleaned[key_str] = redact_json_secrets(v, extra_secrets)
        return cleaned
    if isinstance(value, list):
        return [redact_json_secrets(item, extra_secrets) for item in value]
    if isinstance(value, str):
        return redact_sensitive_text(value, extra_secrets)
    return value


class HostRateLimiter:
    """Async interval rate limiter scoped per upstream host."""

    def __init__(self, requests_per_second: float = 2.0) -> None:
        self._min_interval = 1.0 / requests_per_second if requests_per_second > 0 else 0.0
        self._lock = asyncio.Lock()
        self._next_ready = 0.0

    def tighten_rate(self, requests_per_second: float) -> None:
        """Keep the strictest (longest interval) rate across boards sharing this host."""
        if requests_per_second > 0:
            self._min_interval = max(self._min_interval, 1.0 / requests_per_second)

    async def acquire(self) -> None:
        """Sleep politely until the next request slot for this host opens."""
        if self._min_interval <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            wait = self._next_ready - now
            if wait > 0:
                await asyncio.sleep(wait)
                now = time.monotonic()
            self._next_ready = max(now, self._next_ready) + self._min_interval


class HostRateLimiterRegistry:
    """Shares one HostRateLimiter per hostname across all adapters in an ingestion run."""

    def __init__(self) -> None:
        self._limiters: dict[str, HostRateLimiter] = {}

    def get_limiter(self, url_or_host: str, *, requests_per_second: float = 2.0) -> HostRateLimiter:
        """Return the shared limiter for url_or_host's hostname."""
        parsed = urlsplit(url_or_host)
        host = (parsed.netloc or url_or_host).strip().lower()
        limiter = self._limiters.get(host)
        if limiter is None:
            limiter = HostRateLimiter(requests_per_second)
            self._limiters[host] = limiter
        else:
            limiter.tighten_rate(requests_per_second)
        return limiter


class RequestBudget:
    """Counts every actual HTTP attempt (including retries) against a strict cap."""

    def __init__(self, max_calls: int) -> None:
        self.max_calls = max(1, max_calls)
        self.used = 0

    @property
    def remaining(self) -> int:
        """Return remaining HTTP call slots in this run budget."""
        return max(0, self.max_calls - self.used)

    def has_remaining(self) -> bool:
        """Return True while at least one HTTP call attempt remains."""
        return self.used < self.max_calls

    def consume(self) -> int:
        """Consume one attempt slot or raise non-retryable JobSourceRateLimitError."""
        if self.used >= self.max_calls:
            raise JobSourceRateLimitError(
                f"Per-run HTTP call budget exhausted ({self.max_calls})",
                retry_after_seconds=None,
            )
        self.used += 1
        return self.used


class SourceCircuitBreaker:
    """Simple per-source consecutive-failure circuit breaker for one pipeline run."""

    def __init__(self, failure_threshold: int = 3) -> None:
        self.failure_threshold = max(1, failure_threshold)
        self.consecutive_failures = 0
        self.opened = False

    def record_success(self) -> None:
        """Reset failure streak after a clean upstream response."""
        self.consecutive_failures = 0

    def record_failure(self) -> None:
        """Increment failure count and trip circuit when threshold is reached."""
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.failure_threshold:
            self.opened = True


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    try:
        parsed = float(header_val.strip())
        return max(0.0, min(parsed, 15.0))
    except ValueError:
        return None


async def fetch_json_with_resilience(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    rate_limiter: HostRateLimiter | None = None,
    circuit_breaker: SourceCircuitBreaker | None = None,
    request_budget: RequestBudget | None = None,
    max_retries: int = 3,
    base_backoff_seconds: float = 0.5,
    extra_secrets: Sequence[str] = (),
) -> Any:
    """Fetch JSON over httpx with pacing, retry budget, backoff, breaker, and redaction."""
    if circuit_breaker is not None and circuit_breaker.opened:
        raise CircuitBreakerOpenError(
            f"Circuit breaker open before requesting {url}",
            extra_secrets=extra_secrets,
        )

    attempts = max(1, max_retries)
    last_exc: JobSourceFetchError | None = None

    for attempt in range(1, attempts + 1):
        if request_budget is not None:
            # Consume budget BEFORE attempting HTTP (so retries count against budget)
            try:
                request_budget.consume()
            except JobSourceRateLimitError as budget_exc:
                # Exhausted budget is non-retryable
                raise JobSourceFetchError(
                    str(budget_exc),
                    status_code=429,
                    retryable=False,
                    extra_secrets=extra_secrets,
                ) from budget_exc

        if rate_limiter is not None:
            await rate_limiter.acquire()

        try:
            response = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            last_exc = JobSourceFetchError(
                f"Request timed out for {url}: {exc}",
                retryable=True,
                extra_secrets=extra_secrets,
            )
        except httpx.HTTPError as exc:
            last_exc = JobSourceFetchError(
                f"Transport error for {url}: {exc}",
                retryable=True,
                extra_secrets=extra_secrets,
            )
        else:
            if response.status_code == 200:
                try:
                    data = response.json()
                except ValueError as exc:
                    last_exc = JobSourceFetchError(
                        f"Invalid JSON payload from {url}: {exc}",
                        status_code=200,
                        retryable=False,
                        extra_secrets=extra_secrets,
                    )
                    if circuit_breaker is not None:
                        circuit_breaker.record_failure()
                    raise last_exc from exc
                if circuit_breaker is not None:
                    circuit_breaker.record_success()
                return data

            status = response.status_code
            safe_url = redact_sensitive_text(str(response.request.url), extra_secrets)
            retry_after = _parse_retry_after(response.headers.get("Retry-After"))
            if status == 429:
                last_exc = JobSourceRateLimitError(
                    f"HTTP 429 rate-limited on {safe_url}",
                    retry_after_seconds=retry_after,
                    extra_secrets=extra_secrets,
                )
            elif status in _RETRYABLE_STATUS_CODES:
                last_exc = JobSourceFetchError(
                    f"HTTP {status} upstream error on {safe_url}",
                    status_code=status,
                    retryable=True,
                    extra_secrets=extra_secrets,
                )
            else:
                non_retry_err = JobSourceFetchError(
                    f"HTTP {status} non-retryable error on {safe_url}",
                    status_code=status,
                    retryable=False,
                    extra_secrets=extra_secrets,
                )
                if circuit_breaker is not None:
                    circuit_breaker.record_failure()
                raise non_retry_err

        if attempt < attempts and last_exc is not None and last_exc.retryable:
            if isinstance(last_exc, JobSourceRateLimitError) and last_exc.retry_after_seconds:
                delay = last_exc.retry_after_seconds
            else:
                jitter = random.uniform(0.0, 0.25 * base_backoff_seconds)
                delay = min(10.0, (base_backoff_seconds * (2 ** (attempt - 1))) + jitter)
            await asyncio.sleep(delay)

    if circuit_breaker is not None:
        circuit_breaker.record_failure()
    if last_exc is None:
        raise JobSourceFetchError(f"Unknown fetch failure for {url}", extra_secrets=extra_secrets)
    raise last_exc
