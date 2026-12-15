"""Provider router handling retries with error feedback, outage fallback, and llm_calls logging."""

from collections.abc import Awaitable, Callable, Sequence
from decimal import Decimal
from typing import Any

from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.db.repositories.profile_repo import ProfileRepository
from app.llm.base import (
    EmbeddingResult,
    LLMBudgetExceededError,
    LLMCallContext,
    LLMClient,
    LLMRateLimitError,
    LLMResult,
    LLMUpstreamError,
    LLMValidationError,
    TModel,
)
from app.llm.fake_client import FakeLLMClient
from app.llm.gemini_client import GeminiClient
from app.llm.groq_client import GroqClient
from app.llm.local_embedder import LocalEmbeddingClient
from app.llm.privacy import assert_gemini_privacy_allowed

TelemetryWriter = Callable[..., Awaitable[None]]


def build_default_clients(settings: Settings) -> tuple[LLMClient, LLMClient | None]:
    """Instantiate primary and fallback LLMClient implementations from Settings."""
    primary: LLMClient
    if settings.llm_primary_provider == "fake":
        primary = FakeLLMClient(settings)
    elif settings.llm_primary_provider == "gemini":
        primary = GeminiClient(settings)
    else:
        primary = GroqClient(settings)

    fallback: LLMClient | None = None
    if settings.llm_fallback_provider == "gemini":
        fallback = GeminiClient(settings)
    elif settings.llm_fallback_provider == "groq":
        fallback = GroqClient(settings)
    return primary, fallback


class LLMRouter:
    """Route LLM calls cleanly with 2 validation-feedback retries and gated outage fallback."""

    def __init__(
        self,
        settings: Settings,
        *,
        primary: LLMClient | None = None,
        fallback: LLMClient | None = None,
        disable_fallback: bool = False,
        profile_repo: ProfileRepository | None = None,
        embed_client: LLMClient | LocalEmbeddingClient | None = None,
    ) -> None:
        self._settings = settings
        default_primary, default_fallback = build_default_clients(settings)
        self._primary = primary or default_primary
        self._fallback = (
            None if disable_fallback else (fallback if fallback is not None else default_fallback)
        )
        self._profile_repo = profile_repo
        self._embed_client = embed_client

    async def _log_attempt(
        self,
        *,
        purpose: str,
        provider: str,
        model: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        estimated_cost_usd: Decimal,
        success: bool,
        error_type: str | None = None,
    ) -> None:
        if self._profile_repo is None:
            return
        await self._profile_repo.record_llm_call(
            purpose=purpose,
            provider=provider,
            model=model,
            prompt_version=prompt_version,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimated_cost_usd,
            success=success,
            error_type=error_type,
        )

    async def _run_with_validation_retries(
        self,
        client: LLMClient,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
        validator: Callable[[TModel], Any] | None = None,
        max_validation_retries: int = 2,
    ) -> LLMResult[TModel]:
        current_prompt = user_content
        last_err: LLMValidationError | None = None
        for attempt in range(max_validation_retries + 1):
            try:
                res = await client.extract_structured(
                    system_prompt=system_prompt,
                    user_content=current_prompt,
                    schema=schema,
                    ctx=ctx,
                    model_override=model_override,
                )
            except LLMValidationError as exc:
                last_err = exc
                await self._log_attempt(
                    purpose=ctx.purpose,
                    provider=client.provider_name,
                    model=model_override or "structured",
                    prompt_version=ctx.prompt_version,
                    input_tokens=0,
                    output_tokens=0,
                    latency_ms=0,
                    estimated_cost_usd=Decimal("0"),
                    success=False,
                    error_type="LLMValidationError",
                )
                if attempt >= max_validation_retries:
                    raise
                current_prompt = (
                    f"{user_content}\n\n<PREVIOUS_VALIDATION_ERROR>\n"
                    f"Fix this schema/validation error strictly without inventing facts: {exc}\n"
                    "</PREVIOUS_VALIDATION_ERROR>"
                )
                continue

            if validator is not None:
                try:
                    validator(res.data)
                except LLMValidationError as exc:
                    last_err = exc
                    await self._log_attempt(
                        purpose=ctx.purpose,
                        provider=res.provider,
                        model=res.model,
                        prompt_version=res.prompt_version,
                        input_tokens=res.usage.input_tokens,
                        output_tokens=res.usage.output_tokens,
                        latency_ms=res.usage.latency_ms,
                        estimated_cost_usd=res.usage.estimated_cost_usd,
                        success=False,
                        error_type="DomainValidationError",
                    )
                    if attempt >= max_validation_retries:
                        raise
                    current_prompt = (
                        f"{user_content}\n\n<PREVIOUS_VALIDATION_ERROR>\n"
                        f"Fix this validation error strictly using only facts in the input: {exc}\n"
                        "</PREVIOUS_VALIDATION_ERROR>"
                    )
                    continue

            await self._log_attempt(
                purpose=ctx.purpose,
                provider=res.provider,
                model=res.model,
                prompt_version=res.prompt_version,
                input_tokens=res.usage.input_tokens,
                output_tokens=res.usage.output_tokens,
                latency_ms=res.usage.latency_ms,
                estimated_cost_usd=res.usage.estimated_cost_usd,
                success=True,
            )
            return res

        assert last_err is not None
        raise last_err

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
        validator: Callable[[TModel], Any] | None = None,
    ) -> LLMResult[TModel]:
        """Run structured extraction with active-provider validation retries and gated fallback."""
        try:
            return await self._run_with_validation_retries(
                self._primary,
                system_prompt=system_prompt,
                user_content=user_content,
                schema=schema,
                ctx=ctx,
                model_override=model_override,
                validator=validator,
            )
        except (LLMValidationError, LLMBudgetExceededError, PrivacyGateError):
            # Never fall back on validation errors, budget exhaustion, or privacy blocks.
            raise
        except (LLMRateLimitError, LLMUpstreamError, TimeoutError) as exc:
            await self._log_attempt(
                purpose=ctx.purpose,
                provider=self._primary.provider_name,
                model=model_override or "primary",
                prompt_version=ctx.prompt_version,
                input_tokens=0,
                output_tokens=0,
                latency_ms=0,
                estimated_cost_usd=Decimal("0"),
                success=False,
                error_type=type(exc).__name__,
            )
            if (
                self._fallback is None
                or self._fallback.provider_name == self._primary.provider_name
            ):
                raise
            if self._fallback.provider_name == "gemini":
                assert_gemini_privacy_allowed(ctx.privacy_ctx, self._settings)
            return await self._run_with_validation_retries(
                self._fallback,
                system_prompt=system_prompt,
                user_content=user_content,
                schema=schema,
                ctx=ctx,
                model_override=None,
                validator=validator,
            )

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        """Embed texts using local ONNX, Gemini, or FakeLLMClient per Settings."""
        target: LLMClient | LocalEmbeddingClient
        if self._embed_client is not None:
            target = self._embed_client
        elif self._settings.embedding_provider == "local" and self._primary.provider_name != "fake":
            target = LocalEmbeddingClient(self._settings)
        else:
            target = (
                self._primary
                if self._primary.provider_name in {"gemini", "fake"}
                else (self._fallback or GeminiClient(self._settings))
            )
        target_model = (
            target.spec.model_name
            if isinstance(target, LocalEmbeddingClient)
            else self._settings.embedding_model
        )
        try:
            res = await target.embed(texts=texts, ctx=ctx, task_type=task_type)
        except Exception as exc:
            await self._log_attempt(
                purpose=ctx.purpose,
                provider=target.provider_name,
                model=target_model,
                prompt_version=ctx.prompt_version,
                input_tokens=0,
                output_tokens=0,
                latency_ms=0,
                estimated_cost_usd=Decimal("0"),
                success=False,
                error_type=type(exc).__name__,
            )
            raise
        await self._log_attempt(
            purpose=ctx.purpose,
            provider=res.provider,
            model=res.model,
            prompt_version=ctx.prompt_version,
            input_tokens=res.usage.input_tokens,
            output_tokens=res.usage.output_tokens,
            latency_ms=res.usage.latency_ms,
            estimated_cost_usd=res.usage.estimated_cost_usd,
            success=True,
        )
        return res
