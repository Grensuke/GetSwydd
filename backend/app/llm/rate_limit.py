"""Concurrency-safe async per-provider RPM/TPM rate limiters, token estimators, and caps."""

import asyncio
import math
import time
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.config import Settings
from app.llm.base import LLMBudgetExceededError, LLMRateLimitError

# Approximate published USD per 1M tokens (conservative upper bounds for budget guardrails)
_MODEL_PRICING_PER_1M: dict[str, tuple[Decimal, Decimal]] = {
    "openai/gpt-oss-20b": (Decimal("0.075"), Decimal("0.30")),
    "openai/gpt-oss-120b": (Decimal("0.15"), Decimal("0.60")),
    "gemini-3.5-flash-lite": (Decimal("0.10"), Decimal("0.40")),
    "gemini-3.8-flash": (Decimal("0.30"), Decimal("1.20")),
    "gemini-embedding-001": (Decimal("0.15"), Decimal("0.00")),
}


def estimate_tokens(text: str, *, chars_per_token: float = 3.5) -> int:
    """Conservatively estimate token count from character count without external tokenizers."""
    if not text:
        return 0
    divisor = max(1.0, chars_per_token)
    return max(1, math.ceil(len(text) / divisor))


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    """Compute estimated USD cost from token counts using configured model rates."""
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(
        model, (Decimal("0.15"), Decimal("0.60"))
    )
    million = Decimal("1000000")
    cost = (Decimal(max(0, input_tokens)) * in_rate / million) + (
        Decimal(max(0, output_tokens)) * out_rate / million
    )
    return cost.quantize(Decimal("0.000001"))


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
class ProviderRateLimiter:
    """Async lock-protected sliding-window RPM/TPM limiter plus run and daily USD caps."""

    provider: str
    rpm_limit: int
    tpm_limit: int
    max_calls_per_run: int
    daily_budget_usd: Decimal
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _window: deque[tuple[float, int]] = field(default_factory=deque)
    _run_calls: int = 0
    _utc_day: str = ""
    _daily_spend_usd: Decimal = Decimal("0")

    def _prune(self, now: float) -> None:
        cutoff = now - 60.0
        while self._window and self._window[0][0] < cutoff:
            self._window.popleft()

    def _roll_day_if_needed(self) -> None:
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if self._utc_day != today:
            self._utc_day = today
            self._daily_spend_usd = Decimal("0")

    def reset_run_counter(self) -> None:
        """Reset per-run call counter at the start of an isolated evaluation/worker run."""
        self._run_calls = 0

    def sync_daily_spend(self, db_daily_spend_usd: Decimal) -> None:
        """Seed in-memory daily spend tracker from persisted llm_calls UTC-day total."""
        self._roll_day_if_needed()
        if db_daily_spend_usd > self._daily_spend_usd:
            self._daily_spend_usd = db_daily_spend_usd

    async def acquire(
        self,
        *,
        estimated_tokens: int,
        estimated_cost_usd: Decimal,
        max_wait_seconds: float = 15.0,
    ) -> None:
        """Reserve RPM/TPM capacity and enforce per-run + daily caps safely across tasks."""
        if estimated_tokens > self.tpm_limit:
            raise LLMRateLimitError(
                f"Estimated request tokens ({estimated_tokens}) exceed {self.provider} "
                f"per-minute quota ({self.tpm_limit} TPM)."
            )

        deadline = time.monotonic() + max_wait_seconds
        while True:
            wait_for = 0.0
            async with self._lock:
                self._roll_day_if_needed()
                if self._run_calls >= self.max_calls_per_run:
                    raise LLMBudgetExceededError(
                        f"{self.provider} per-run call cap ({self.max_calls_per_run}) reached."
                    )
                if self._daily_spend_usd + estimated_cost_usd > self.daily_budget_usd:
                    raise LLMBudgetExceededError(
                        f"{self.provider} daily USD budget (${self.daily_budget_usd}) exceeded."
                    )

                now = time.monotonic()
                self._prune(now)
                used_tokens = sum(tok for _, tok in self._window)
                rpm_ok = len(self._window) < self.rpm_limit
                tpm_ok = (used_tokens + estimated_tokens) <= self.tpm_limit
                if rpm_ok and tpm_ok:
                    self._window.append((now, estimated_tokens))
                    self._run_calls += 1
                    return

                oldest_ts = self._window[0][0] if self._window else now
                wait_for = max(0.05, (oldest_ts + 60.0) - now)

            if time.monotonic() + wait_for > deadline:
                raise LLMRateLimitError(
                    f"{self.provider} local RPM/TPM limiter exhausted wait budget."
                )
            await asyncio.sleep(min(wait_for, 2.0))

    async def record_actual_usage(
        self,
        *,
        reserved_tokens: int,
        actual_tokens: int,
        actual_cost_usd: Decimal,
    ) -> None:
        """Adjust daily spend accounting once exact response token counts are known."""
        async with self._lock:
            self._roll_day_if_needed()
            self._daily_spend_usd += max(Decimal("0"), actual_cost_usd)
            now = time.monotonic()
            self._prune(now)
            delta = max(0, actual_tokens - reserved_tokens)
            if delta > 0:
                self._window.append((now, delta))


_LIMITERS: dict[str, ProviderRateLimiter] = {}


def get_provider_rate_limiter(provider: str, settings: Settings) -> ProviderRateLimiter:
    """Return shared ProviderRateLimiter configured from Settings."""
    limiter = _LIMITERS.get(provider)
    if limiter is not None:
        return limiter
    if provider == "groq":
        limiter = ProviderRateLimiter(
            provider="groq",
            rpm_limit=settings.groq_rpm_limit,
            tpm_limit=settings.groq_tpm_limit,
            max_calls_per_run=settings.groq_max_calls_per_run,
            daily_budget_usd=Decimal(str(settings.groq_daily_budget_usd)),
        )
    elif provider == "gemini":
        limiter = ProviderRateLimiter(
            provider="gemini",
            rpm_limit=settings.gemini_rpm_limit,
            tpm_limit=settings.gemini_tpm_limit,
            max_calls_per_run=settings.gemini_max_calls_per_run,
            daily_budget_usd=Decimal(str(settings.gemini_daily_budget_usd)),
        )
    else:
        limiter = ProviderRateLimiter(
            provider=provider,
            rpm_limit=10_000,
            tpm_limit=10_000_000,
            max_calls_per_run=10_000,
            daily_budget_usd=Decimal("1000"),
        )
    _LIMITERS[provider] = limiter
    return limiter


def reset_provider_rate_limiters() -> None:
    """Clear shared limiters (for isolated unit/integration tests)."""
    _LIMITERS.clear()
