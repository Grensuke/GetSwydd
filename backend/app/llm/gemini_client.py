"""Google Gemini client for fallback structured output, multimodal PDFs, and embeddings."""

import asyncio
import base64
import math
import random
import time
from collections.abc import Sequence
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings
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
from app.llm.privacy import LLMPrivacyContext, assert_gemini_privacy_allowed
from app.llm.prompts.pdf_multimodal_v1 import (
    PROMPT_VERSION as PDF_MM_PROMPT_VERSION,
)
from app.llm.prompts.pdf_multimodal_v1 import (
    SYSTEM_PROMPT as PDF_MM_SYSTEM_PROMPT,
)
from app.llm.rate_limit import (
    ProviderRateLimiter,
    backoff_sleep,
    estimate_cost_usd,
    estimate_tokens,
    extract_rate_limit_reset_seconds,
    get_provider_rate_limiter,
)


def _classify_gemini_exception(exc: Exception) -> tuple[bool, bool, str]:
    """Classify Gemini error into (is_rate_limit, is_transient_retryable, label)."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return False, True, type(exc).__name__
    msg = str(exc).lower()
    if "429" in msg or "quota" in msg or "resource_exhausted" in msg:
        return True, True, type(exc).__name__
    if any(
        tok in msg
        for tok in (
            "503",
            "unavailable",
            "high demand",
            "500",
            "502",
            "504",
            "deadline_exceeded",
            "temporarily",
            "overloaded",
            "try again later",
        )
    ):
        return False, True, type(exc).__name__
    return False, False, type(exc).__name__


def l2_normalize_vector(vector: Sequence[float]) -> list[float]:
    """L2-normalize truncated MRL embedding vectors so cosine distance is exact."""
    norm = math.sqrt(sum(val * val for val in vector))
    if norm <= 0.0:
        return [float(val) for val in vector]
    return [float(val / norm) for val in vector]


class GeminiClient:
    """LangChain Google GenAI adapter enforcing GEMINI_TIER privacy gate and thinking_level."""

    provider_name = "gemini"

    def __init__(
        self,
        settings: Settings,
        *,
        limiter: ProviderRateLimiter | None = None,
    ) -> None:
        self._settings = settings
        self._limiter = limiter or get_provider_rate_limiter("gemini", settings)

    def _require_api_key(self) -> str:
        api_key = self._settings.gemini_api_key.get_secret_value().strip()
        if not api_key:
            raise LLMUpstreamError("GEMINI_API_KEY is not configured.")
        return api_key

    def _select_chat_model(self, ctx: LLMCallContext, model_override: str | None) -> str:
        if model_override:
            return model_override
        if ctx.model_tier == "strong":
            return self._settings.llm_fallback_model_strong
        return self._settings.llm_fallback_model_fast

    def _build_chat_model(self, *, model: str, timeout_seconds: float) -> ChatGoogleGenerativeAI:
        api_key = self._require_api_key()
        # Gemini 3.5+ honors thinking_level (aliased to reasoning_effort) and ignores temperature.
        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=api_key,
            reasoning_effort=self._settings.gemini_thinking_level,
            timeout=timeout_seconds,
            max_retries=0,
        )

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        """Run a privacy-gated Gemini structured output call with bounded 503/429 backoff."""
        assert_gemini_privacy_allowed(ctx.privacy_ctx, self._settings)
        model_name = self._select_chat_model(ctx, model_override)
        est_input = estimate_tokens(
            f"{system_prompt}\n{user_content}",
            chars_per_token=self._settings.llm_chars_per_token_estimate,
        )
        reserved_output = ctx.max_output_tokens + ctx.estimated_reasoning_tokens
        reserved = est_input + reserved_output
        est_cost = estimate_cost_usd(model_name, est_input, reserved_output)
        chat = self._build_chat_model(model=model_name, timeout_seconds=ctx.timeout_seconds)
        structured = chat.with_structured_output(schema, method="json_schema", include_raw=True)
        max_attempts = 3
        wait_ceiling = (
            max(ctx.rate_limit_max_wait_seconds, 180.0)
            if ctx.rate_limit_max_wait_seconds >= 60.0
            else ctx.rate_limit_max_wait_seconds
        )
        next_acquire_wait = ctx.rate_limit_max_wait_seconds

        raw_result: Any = None
        for attempt in range(max_attempts):
            lease = await self._limiter.acquire(
                estimated_tokens=reserved,
                estimated_cost_usd=est_cost,
                max_wait_seconds=next_acquire_wait,
            )
            committed = False
            try:
                started = time.monotonic()
                try:
                    raw_result = await asyncio.wait_for(
                        structured.ainvoke(
                            [
                                SystemMessage(content=system_prompt),
                                HumanMessage(content=user_content),
                            ]
                        ),
                        timeout=ctx.timeout_seconds,
                    )
                except Exception as exc:
                    await self._limiter.release_lease(lease)
                    committed = True
                    is_rl, is_retryable, label = _classify_gemini_exception(exc)
                    if is_rl:
                        reset_sec, limit_kind = extract_rate_limit_reset_seconds(None, str(exc))
                        if attempt >= max_attempts - 1 or (
                            reset_sec is not None and reset_sec > wait_ceiling
                        ):
                            raise LLMRateLimitError(
                                f"Gemini rate limit exceeded: {label}",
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
                    if is_retryable and attempt < max_attempts - 1:
                        wait_s = min(10.0, 2.0 * (2**attempt)) + random.uniform(0.0, 0.8)
                        await backoff_sleep(wait_s)
                        continue
                    if isinstance(exc, TimeoutError):
                        raise LLMUpstreamError("Gemini structured call timed out.") from exc
                    raise LLMUpstreamError(f"Gemini upstream failure: {label}") from exc

                latency_ms = max(1, int((time.monotonic() - started) * 1000))
                parsing_err = (
                    raw_result.get("parsing_error") if isinstance(raw_result, dict) else None
                )
                parsed_obj = (
                    raw_result.get("parsed") if isinstance(raw_result, dict) else raw_result
                )
                raw_msg = raw_result.get("raw") if isinstance(raw_result, dict) else None
                usage_meta = getattr(raw_msg, "usage_metadata", None) or {}
                in_tok = int(usage_meta.get("input_tokens", est_input) or est_input)
                out_tok = int(usage_meta.get("output_tokens", 0) or 0)
                total_tok = int(usage_meta.get("total_tokens", 0) or 0)
                out_details = usage_meta.get("output_token_details") or {}
                reasoning_tok = int(
                    (out_details.get("reasoning", 0) if isinstance(out_details, dict) else 0) or 0
                )
                reconciled_out = max(out_tok, reasoning_tok)
                actual_total_tokens = max(in_tok + reconciled_out, total_tok)
                actual_cost = estimate_cost_usd(model_name, in_tok, reconciled_out)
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

        if parsing_err is not None or parsed_obj is None:
            raise LLMValidationError(f"Gemini structured parse failed: {parsing_err}")
        try:
            validated = schema.model_validate(parsed_obj)
        except ValidationError as exc:
            raise LLMValidationError(f"Gemini Pydantic validation failed: {exc}") from exc

        return LLMResult(
            data=validated,
            provider=self.provider_name,
            model=model_name,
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
        """Run a privacy-gated Gemini structured judging call."""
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
        """Generate L2-normalized 1536-dim MRL embeddings gated by GEMINI_TIER."""
        assert_gemini_privacy_allowed(ctx.privacy_ctx, self._settings)
        if not texts:
            return EmbeddingResult(
                vectors=[],
                provider=self.provider_name,
                model=self._settings.embedding_model,
                dimension=self._settings.embedding_dim,
                usage=LLMUsage(),
            )

        api_key = self._require_api_key()
        est_input = sum(
            estimate_tokens(t, chars_per_token=self._settings.llm_chars_per_token_estimate)
            for t in texts
        )
        est_cost = estimate_cost_usd(self._settings.embedding_model, est_input, 0)
        lease = await self._limiter.acquire(
            estimated_tokens=est_input,
            estimated_cost_usd=est_cost,
            request_count=len(texts),
            max_wait_seconds=ctx.rate_limit_max_wait_seconds,
        )
        committed = False
        try:
            started = time.monotonic()
            embedder = GoogleGenerativeAIEmbeddings(
                model=self._settings.embedding_model,
                google_api_key=api_key,
            )
            try:
                raw_vectors = await asyncio.wait_for(
                    embedder.aembed_documents(
                        list(texts),
                        output_dimensionality=self._settings.embedding_dim,
                        task_type=task_type,
                    ),
                    timeout=self._settings.embedding_timeout_seconds,
                )
            except TimeoutError as exc:
                raise LLMUpstreamError("Gemini embedding generation timed out.") from exc
            except Exception as exc:
                msg = str(exc).lower()
                if "429" in msg or "quota" in msg or "resource_exhausted" in msg:
                    raise LLMRateLimitError("Gemini embedding rate limit exceeded.") from exc
                raise LLMUpstreamError(f"Gemini embedding error: {type(exc).__name__}") from exc

            latency_ms = max(1, int((time.monotonic() - started) * 1000))
            normalized = [l2_normalize_vector(vec) for vec in raw_vectors]
            await self._limiter.commit_lease(
                lease,
                actual_tokens=est_input,
                actual_cost_usd=est_cost,
            )
            committed = True
        finally:
            if not committed:
                await self._limiter.release_lease(lease)
        return EmbeddingResult(
            vectors=normalized,
            provider=self.provider_name,
            model=self._settings.embedding_model,
            dimension=self._settings.embedding_dim,
            usage=LLMUsage(
                input_tokens=est_input,
                output_tokens=0,
                latency_ms=latency_ms,
                estimated_cost_usd=est_cost,
            ),
        )

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        """Transcribe a scanned PDF using Gemini multimodal binary block after privacy gating."""
        assert_gemini_privacy_allowed(ctx.privacy_ctx, self._settings)
        model_name = self._settings.llm_fallback_model_fast
        est_input = max(500, len(pdf_bytes) // 1024)
        est_cost = estimate_cost_usd(model_name, est_input, ctx.max_output_tokens)
        chat = self._build_chat_model(
            model=model_name,
            timeout_seconds=self._settings.resume_multimodal_timeout_seconds,
        )
        lease = await self._limiter.acquire(
            estimated_tokens=est_input + ctx.max_output_tokens,
            estimated_cost_usd=est_cost,
        )
        committed = False
        try:
            started = time.monotonic()
            b64_pdf = base64.b64encode(pdf_bytes).decode("ascii")
            message = HumanMessage(
                content=[
                    {"type": "media", "mime_type": "application/pdf", "data": b64_pdf},
                    {"type": "text", "text": "Transcribe this resume PDF cleanly."},
                ]
            )
            try:
                response = await asyncio.wait_for(
                    chat.ainvoke([SystemMessage(content=system_prompt), message]),
                    timeout=self._settings.resume_multimodal_timeout_seconds,
                )
            except TimeoutError as exc:
                raise LLMUpstreamError("Gemini multimodal PDF call timed out.") from exc
            except Exception as exc:
                msg = str(exc).lower()
                if "429" in msg or "quota" in msg or "resource_exhausted" in msg:
                    raise LLMRateLimitError("Gemini multimodal rate limit exceeded.") from exc
                raise LLMUpstreamError(f"Gemini multimodal error: {type(exc).__name__}") from exc

            latency_ms = max(1, int((time.monotonic() - started) * 1000))
            content = response.content
            text_out = (
                content
                if isinstance(content, str)
                else " ".join(
                    str(part.get("text", "")) for part in content if isinstance(part, dict)
                )
            )
            usage_meta = getattr(response, "usage_metadata", None) or {}
            in_tok = int(usage_meta.get("input_tokens", est_input) or est_input)
            out_tok = int(usage_meta.get("output_tokens", len(text_out) // 4) or 0)
            actual_cost = estimate_cost_usd(model_name, in_tok, out_tok)
            await self._limiter.commit_lease(
                lease,
                actual_tokens=in_tok + out_tok,
                actual_cost_usd=actual_cost,
            )
            committed = True
        finally:
            if not committed:
                await self._limiter.release_lease(lease)
        return MultimodalTextResult(
            text=text_out.strip(),
            provider=self.provider_name,
            model=model_name,
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=latency_ms,
                estimated_cost_usd=actual_cost,
            ),
        )


class GeminiMultimodalExtractor:
    """MultimodalExtractor adapter delegating scanned PDFs to privacy-gated GeminiClient."""

    def __init__(self, settings: Settings, *, client: GeminiClient | None = None) -> None:
        self._settings = settings
        self._client = client or GeminiClient(settings)

    async def extract_pdf(
        self,
        pdf_bytes: bytes,
        *,
        privacy_ctx: LLMPrivacyContext,
    ) -> str | None:
        """Gate on privacy_ctx first, then transcribe scanned PDF bytes via Gemini."""
        assert_gemini_privacy_allowed(privacy_ctx, self._settings)
        ctx = LLMCallContext(
            purpose="resume_multimodal",
            prompt_version=PDF_MM_PROMPT_VERSION,
            privacy_ctx=privacy_ctx,
            timeout_seconds=self._settings.resume_multimodal_timeout_seconds,
            max_output_tokens=2000,
        )
        result = await self._client.extract_multimodal(
            system_prompt=PDF_MM_SYSTEM_PROMPT,
            pdf_bytes=pdf_bytes,
            ctx=ctx,
        )
        return result.text or None
