"""Groq LLM client using AsyncGroq strict json_schema outputs and rate/budget limits."""

import json
import random
import time
from collections.abc import Sequence

import groq
from groq import AsyncGroq
from pydantic import ValidationError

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
    backoff_sleep,
    estimate_cost_usd,
    estimate_tokens,
    extract_rate_limit_reset_seconds,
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
        strict_schema_json = json.dumps(strict_schema, separators=(",", ":"))
        prompt_tokens_est = estimate_tokens(
            f"{system_prompt}\n{user_content}",
            chars_per_token=self._settings.llm_chars_per_token_estimate,
        )
        # Strict JSON schema tokens count toward Groq prompt_tokens & TPM admission checks.
        schema_tokens_est = estimate_tokens(strict_schema_json, chars_per_token=7.0)
        est_input = prompt_tokens_est + schema_tokens_est
        reserved_total = est_input + ctx.max_output_tokens + ctx.estimated_reasoning_tokens
        est_cost = estimate_cost_usd(
            model,
            est_input,
            ctx.max_output_tokens + ctx.estimated_reasoning_tokens,
        )

        wait_ceiling = (
            max(ctx.rate_limit_max_wait_seconds, 300.0)
            if ctx.rate_limit_max_wait_seconds >= 60.0
            else ctx.rate_limit_max_wait_seconds
        )
        max_attempts = 4
        next_acquire_wait = ctx.rate_limit_max_wait_seconds

        for attempt in range(max_attempts):
            client = self._get_client(ctx.timeout_seconds)
            lease = await self._limiter.acquire(
                estimated_tokens=reserved_total,
                estimated_cost_usd=est_cost,
                max_wait_seconds=next_acquire_wait,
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
                    await self._limiter.release_lease(lease)
                    committed = True
                    resp_obj = getattr(exc, "response", None)
                    headers = getattr(resp_obj, "headers", None)
                    reset_sec, limit_kind = extract_rate_limit_reset_seconds(headers, str(exc))
                    if (
                        reset_sec is not None and reset_sec > wait_ceiling
                    ) or attempt >= max_attempts - 1:
                        raise LLMRateLimitError(
                            f"Groq rate limit reached: {exc}",
                            retry_after_seconds=reset_sec,
                            limit_kind=limit_kind,
                        ) from exc
                    wait_s = (
                        reset_sec + 0.5
                        if reset_sec is not None
                        else min(12.0, 2.0 * (2**attempt)) + random.uniform(0.0, 0.5)
                    )
                    await self._limiter.note_provider_backoff(
                        wait_s,
                        max_cooldown_seconds=max(wait_ceiling, 300.0),
                    )
                    next_acquire_wait = max(ctx.rate_limit_max_wait_seconds, wait_s + 60.0)
                    continue
                except groq.APIStatusError as exc:
                    if exc.status_code == 400 and "json_validate_failed" in str(exc):
                        raise LLMValidationError(
                            f"Groq strict JSON validation failed: {exc}"
                        ) from exc
                    err = LLMUpstreamError(f"Groq upstream error: {type(exc).__name__}")
                    if exc.status_code < 500 or attempt >= max_attempts - 1:
                        raise err from exc
                    await self._limiter.release_lease(lease)
                    committed = True
                    await backoff_sleep(min(6.0, 1.0 * (2**attempt)) + random.uniform(0.0, 0.4))
                    continue
                except (
                    groq.APITimeoutError,
                    groq.APIConnectionError,
                ) as exc:
                    err = LLMUpstreamError(f"Groq upstream error: {type(exc).__name__}")
                    if attempt >= max_attempts - 1:
                        raise err from exc
                    await self._limiter.release_lease(lease)
                    committed = True
                    await backoff_sleep(min(6.0, 1.0 * (2**attempt)) + random.uniform(0.0, 0.4))
                    continue

                latency_ms = max(1, int((time.monotonic() - started) * 1000))
                usage_obj = getattr(response, "usage", None)
                in_tok = int(getattr(usage_obj, "prompt_tokens", est_input) or est_input)
                out_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0)
                total_tok = int(getattr(usage_obj, "total_tokens", 0) or 0)
                details_obj = getattr(usage_obj, "completion_tokens_details", None)
                reasoning_tok = int(
                    (
                        details_obj.get("reasoning_tokens", 0)
                        if isinstance(details_obj, dict)
                        else getattr(details_obj, "reasoning_tokens", 0)
                    )
                    or 0
                )
                reconciled_out = max(out_tok, reasoning_tok)
                actual_total_tokens = max(in_tok + reconciled_out, total_tok)
                actual_cost = estimate_cost_usd(model, in_tok, reconciled_out)
                await self._limiter.commit_lease(
                    lease,
                    actual_tokens=actual_total_tokens,
                    actual_cost_usd=actual_cost,
                )
                committed = True
                break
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
                output_tokens=reconciled_out,
                latency_ms=latency_ms,
                estimated_cost_usd=actual_cost,
            ),
        )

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
