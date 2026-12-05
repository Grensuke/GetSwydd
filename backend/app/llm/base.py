"""Core LLM client protocol, typed call contexts, usage accounting, and domain errors."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

from app.llm.privacy import LLMPrivacyContext

TModel = TypeVar("TModel", bound=BaseModel)


class LLMError(Exception):
    """Base domain error for LLM provider failures."""


class LLMRateLimitError(LLMError):
    """Raised when provider RPM/TPM/TPD quota or local rate limit prevents a call."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        limit_kind: str | None = None,
    ) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
        self.limit_kind = limit_kind


class LLMUpstreamError(LLMError):
    """Raised on provider 5xx, network timeout, or unsupported capability."""


class LLMValidationError(LLMError):
    """Raised when provider output fails JSON/Pydantic or deterministic validation."""


class LLMBudgetExceededError(LLMError):
    """Raised when per-run call cap or daily USD spend cap is reached."""


@dataclass(frozen=True)
class LLMCallContext:
    """Request metadata governing routing, budgets, privacy, and telemetry."""

    purpose: str
    prompt_version: str
    privacy_ctx: LLMPrivacyContext
    model_tier: Literal["fast", "strong"] = "fast"
    timeout_seconds: float = 30.0
    max_output_tokens: int = 2000
    estimated_reasoning_tokens: int = 1000
    rate_limit_max_wait_seconds: float = 15.0
    is_json_judge: bool = False


@dataclass(frozen=True)
class LLMUsage:
    """Non-PII token, latency, and cost telemetry from a single provider invocation."""

    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: Decimal = Decimal("0")


@dataclass(frozen=True)
class LLMResult[TModel: BaseModel]:
    """Structured or raw output paired with provider telemetry."""

    data: TModel
    provider: str
    model: str
    prompt_version: str
    usage: LLMUsage


@dataclass(frozen=True)
class EmbeddingResult:
    """Embedding batch vectors paired with model metadata and usage."""

    vectors: list[list[float]]
    provider: str
    model: str
    dimension: int
    usage: LLMUsage


@dataclass(frozen=True)
class MultimodalTextResult:
    """Plain text transcribed from a scanned PDF via Gemini multimodal input."""

    text: str
    provider: str
    model: str
    prompt_version: str
    usage: LLMUsage


class LLMClient(Protocol):
    """Unified async interface implemented by GroqClient, GeminiClient, and FakeLLMClient."""

    provider_name: str

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Extract structured Pydantic data from untrusted text."""
        ...

    async def judge_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Score or classify structured Pydantic output."""
        ...

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        """Return unit-normalized 1536-dim embedding vectors for non-contact texts."""
        ...

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        """Transcribe text from a scanned PDF document."""
        ...
