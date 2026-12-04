"""Groq LLM client using AsyncGroq strict json_schema outputs and rate/budget limits."""

import time
from collections.abc import Sequence

import groq
from groq import AsyncGroq
from pydantic import ValidationError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential_jitter

from app.core.config import Settings
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMRateLimitError,
    LLMResult,
    LLMUpstreamError,
    LLMUsage,
    LLMValidationError,
    MultimodalTextResult,
    TModel,
)
from app.llm.rate_limit import (
    ProviderRateLimiter,
    estimate_cost_usd,
    estimate_tokens,
    get_provider_rate_limiter,
)
from app.llm.strict_schema import to_strict_json_schema


class GroqClient:
    """AsyncGroq structured-output adapter honoring temperature=0 and reasoning_effort."""

    provider_name = "groq"

    def __init__(
        self,
        settings: Settings,
        *,
        limiter: ProviderRateLimiter | None = None,
        sdk_client: AsyncGroq | None = None,
    ) -> None:
        self._settings = settings
        self._limiter = limiter or get_provider_rate_limiter("groq", settings)
        self._sdk_client = sdk_client

    def _get_client(self, timeout_seconds: float) -> AsyncGroq:
        if self._sdk_client is not None:
            return self._sdk_client
        api_key = self._settings.groq_api_key.get_secret_value().strip()
        if not api_key:
            raise LLMUpstreamError("GROQ_API_KEY is not configured.")
        return AsyncGroq(api_key=api_key, timeout=timeout_seconds, max_retries=0)

    def _select_model(self, ctx: LLMCallContext, model_override: str | None) -> str:
        if model_override:
            return model_override
        if ctx.model_tier == "strong":
            return self._settings.llm_primary_model_strong
        return self._settings.llm_primary_model_fast

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Run a strict json_schema Groq completion with RPM/TPM limiting and backoff."""
        model = self._select_model(ctx, model_override)
        strict_schema = to_strict_json_schema(schema)
        est_input = estimate_tokens(
            f"{system_prompt}\n{user_content}",
            chars_per_token=self._settings.llm_chars_per_token_estimate,
        )
        reserved_total = est_input + ctx.max_output_tokens + ctx.estimated_reasoning_tokens
        est_cost = estimate_cost_usd(
            model,
            est_input,
            ctx.max_output_tokens + ctx.estimated_reasoning_tokens,
        )

        @retry(
            reraise=True,
            stop=stop_after_attempt(3),
            wait=wait_exponential_jitter(initial=1.0, max=6.0),
            retry=retry_if_exception_type((LLMRateLimitError, LLMUpstreamError)),
        )
        async def _call_once() -> LLMResult[TModel]:
            client = self._get_client(ctx.timeout_seconds)
            lease = await self._limiter.acquire(
                estimated_tokens=reserved_total,
                estimated_cost_usd=est_cost,
                max_wait_seconds=ctx.rate_limit_max_wait_seconds,
            )
            committed = False
            try:
                started = time.monotonic()
                try:
                    response = await client.chat.completions.create(
                        model=model,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content},
                        ],
                        temperature=0,
                        reasoning_effort=self._settings.llm_primary_reasoning_effort,
                        reasoning_format="parsed",
                        response_format={
                            "type": "json_schema",
                            "json_schema": {
                                "name": schema.__name__,
                                "strict": True,
                                "schema": strict_schema,
                            },
                        },
                        timeout=ctx.timeout_seconds,
                    )
                except groq.RateLimitError as exc:
                    raise LLMRateLimitError(f"Groq rate limit reached: {exc}") from exc
                except groq.APIStatusError as exc:
                    if exc.status_code == 400 and "json_validate_failed" in str(exc):
                        raise LLMValidationError(
                            f"Groq strict JSON validation failed: {exc}"
                        ) from exc
                    raise LLMUpstreamError(f"Groq upstream error: {type(exc).__name__}") from exc
                except (
                    groq.APITimeoutError,
                    groq.APIConnectionError,
                ) as exc:
                    raise LLMUpstreamError(f"Groq upstream error: {type(exc).__name__}") from exc

                latency_ms = max(1, int((time.monotonic() - started) * 1000))
                usage_obj = getattr(response, "usage", None)
                in_tok = int(getattr(usage_obj, "prompt_tokens", est_input) or est_input)
                out_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0)
                actual_cost = estimate_cost_usd(model, in_tok, out_tok)
                await self._limiter.commit_lease(
                    lease,
                    actual_tokens=in_tok + out_tok,
                    actual_cost_usd=actual_cost,
                )
                committed = True
            finally:
                if not committed:
                    await self._limiter.release_lease(lease)

            content = (
                response.choices[0].message.content
                if response.choices and response.choices[0].message
                else None
            )
            if not content:
                raise LLMValidationError("Groq returned empty structured message content.")
            try:
                parsed = schema.model_validate_json(content)
            except ValidationError as exc:
                raise LLMValidationError(f"Groq JSON schema validation failed: {exc}") from exc

            return LLMResult(
                data=parsed,
                provider=self.provider_name,
                model=model,
                prompt_version=ctx.prompt_version,
                usage=LLMUsage(
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    latency_ms=latency_ms,
                    estimated_cost_usd=actual_cost,
                ),
            )

        return await _call_once()

    async def judge_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Execute a structured judging/classification call on Groq."""
        return await self.extract_structured(
            system_prompt=system_prompt,
            user_content=user_content,
            schema=schema,
            ctx=ctx,
            model_override=model_override,
        )

    async def embed(
        self,
        *,
        texts: Sequence[str],
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        """Groq does not host embedding endpoints."""
        del texts, ctx, task_type
        raise LLMUpstreamError("Groq does not support embeddings; route to GeminiClient.")

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        """Groq does not accept raw PDF binary multimodal inputs."""
        del system_prompt, pdf_bytes, ctx
        raise LLMUpstreamError("Groq does not support raw PDF multimodal extraction.")
