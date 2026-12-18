"""Unit tests for HW-R1 NL query parser, PII scrubbing, and QUERY_ANON_PRIVACY_CTX."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

import pytest
from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMResult,
    LLMUpstreamError,
    LLMUsage,
    MultimodalTextResult,
    TModel,
)
from app.llm.fake_client import FakeLLMClient
from app.llm.privacy import (
    QUERY_ANON_PRIVACY_CTX,
    LLMPrivacyContext,
    assert_gemini_privacy_allowed,
)
from app.llm.router import LLMRouter
from app.schemas.search import SearchParseLLMOutput
from app.search.parser import NLQueryParser, _QueryParseCache


class _RecordingAnonClient:
    """Stub LLM client capturing exact privacy_ctx and user_content passed by NLQueryParser."""

    provider_name = "gemini"

    def __init__(self, *, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        del system_prompt, schema, model_override
        settings = Settings(gemini_tier="free")
        assert_gemini_privacy_allowed(ctx.privacy_ctx, settings)
        self.calls.append({"user_content": user_content, "privacy_ctx": ctx.privacy_ctx})
        if self.fail:
            raise LLMUpstreamError("Simulated Gemini outage")
        data = SearchParseLLMOutput(
            skills=["Machine Learning"],
            locations=["Bengaluru"],
            opportunity_type="internship",
            keywords=["mlops"],
        )
        return LLMResult(
            data=data,  # type: ignore[arg-type]
            provider="gemini",
            model="gemini-3.5-flash-lite",
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(input_tokens=80, output_tokens=30, estimated_cost_usd=Decimal("0")),
        )

    async def judge_structured(self, **kwargs: Any) -> LLMResult[Any]:
        raise NotImplementedError

    async def embed(
        self, *, texts: Sequence[str], ctx: LLMCallContext, task_type: str = ""
    ) -> EmbeddingResult:
        raise NotImplementedError

    async def extract_multimodal(
        self, *, system_prompt: str, pdf_bytes: bytes, ctx: LLMCallContext
    ) -> MultimodalTextResult:
        raise NotImplementedError


@pytest.mark.asyncio
async def test_deterministic_parse_clean_query_skips_llm() -> None:
    """Clean query resolves all fields deterministically with zero LLM calls."""
    settings = Settings(gemini_tier="free")
    rec = _RecordingAnonClient()
    router = LLMRouter(settings, primary=rec, disable_fallback=True)
    parser = NLQueryParser(settings, router=router, cache=_QueryParseCache())

    res = await parser.parse("Python and FastAPI internships in Bangalore above 15k remote")
    assert res.used_llm is False
    assert rec.calls == []
    assert res.filters.skills == ["Python", "FastAPI"]
    assert res.filters.locations == ["Bengaluru"]
    assert res.filters.opportunity_type == "internship"
    assert res.filters.min_stipend_inr == 15000
    assert res.filters.remote_only is True
    assert res.confidence.skills >= 0.9
    assert res.confidence.locations >= 0.9
    assert res.unresolved_spans == []


def test_deterministic_parse_does_not_false_match_short_english_words() -> None:
    """Words like 'for', 'in', 'go to' must not trigger C/Go/R language false positives."""
    settings = Settings()
    parser = NLQueryParser(settings, cache=_QueryParseCache())
    det = parser.parse_deterministic("Looking for remote React jobs in Gurgaon paying 6 LPA")
    assert det.filters.skills == ["React"]
    assert det.filters.locations == ["Gurugram"]
    assert det.filters.opportunity_type == "job"
    assert det.filters.min_stipend_inr == 600000
    assert det.filters.remote_only is True


@pytest.mark.asyncio
async def test_privacy_gate_allows_query_anon_ctx_and_blocks_profile_on_free_tier() -> None:
    """QUERY_ANON_PRIVACY_CTX works under GEMINI_TIER=free while user profile calls stay blocked."""
    settings = Settings(
        gemini_tier="free",
        app_env="production",
        jwt_secret="prod-secret-placeholder-minimum-32-characters-long",
        cookie_secure=True,
        application_data_encryption_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
    )
    assert_gemini_privacy_allowed(QUERY_ANON_PRIVACY_CTX, settings)

    # User/profile context or even tampered flag with is_real_user_data=True MUST fail closed.
    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(LLMPrivacyContext(is_real_user_data=True), settings)
    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(
            LLMPrivacyContext(
                is_real_user_data=True,
                is_anonymous_query=True,
                purpose="nl_search_query_anon",
            ),
            settings,
        )


@pytest.mark.asyncio
async def test_only_masked_query_reaches_llm_with_cache_and_failure_fallback() -> None:
    """Emails, phones, PAN, URLs, and names are stripped before QUERY_ANON_PRIVACY_CTX LLM call."""
    settings = Settings(gemini_tier="free")
    rec = _RecordingAnonClient()
    router = LLMRouter(settings, primary=rec, disable_fallback=True)
    cache = _QueryParseCache()
    parser = NLQueryParser(settings, router=router, cache=cache)

    noisy_query = (
        "My name is Aarav Sharma call +919876543210 or aarav@example.edu "
        "PAN ABCDE1234F https://evil.test/resume @aaravdev looking for mlops in banglore"
    )
    first = await parser.parse(noisy_query)
    assert first.used_llm is True
    assert first.cached is False
    assert len(rec.calls) == 1
    sent_text = rec.calls[0]["user_content"]
    assert rec.calls[0]["privacy_ctx"] == QUERY_ANON_PRIVACY_CTX
    for secret in (
        "Aarav",
        "Sharma",
        "9876543210",
        "aarav@example.edu",
        "ABCDE1234F",
        "evil.test",
        "@aaravdev",
    ):
        assert secret not in sent_text
    assert "Machine Learning" in first.filters.skills
    assert "Bengaluru" in first.filters.locations

    # Repeat identical semantic query hits SHA-256 query cache cleanly without second LLM call.
    second = await parser.parse(noisy_query)
    assert second.cached is True
    assert second.tokens_used == 0
    assert len(rec.calls) == 1

    # Outage / LLM failure degrades gracefully to deterministic result with helpful note.
    failing = _RecordingAnonClient(fail=True)
    fail_router = LLMRouter(settings, primary=failing, disable_fallback=True)
    fail_parser = NLQueryParser(settings, router=fail_router, cache=_QueryParseCache())
    fallback_res = await fail_parser.parse("Python robotics startup internships in Pune")
    assert fallback_res.used_llm is False
    assert fallback_res.llm_fallback_failed is True
    assert fallback_res.filters.skills == ["Python", "Robotics"]
    assert fallback_res.filters.locations == ["Pune"]
    assert any("startup" in kw for kw in fallback_res.filters.keywords)
    assert fallback_res.note is not None and "startup" in fallback_res.note.lower()


@pytest.mark.asyncio
async def test_token_cap_exhaustion_falls_back_cleanly() -> None:
    """When query-parser daily token budget is exhausted, LLM call is skipped gracefully."""
    settings = Settings(gemini_tier="free")
    router = LLMRouter(settings, primary=FakeLLMClient(settings), disable_fallback=True)
    parser = NLQueryParser(settings, router=router, cache=_QueryParseCache())

    async def deny_budget(_tokens: int) -> bool:
        return False

    res = await parser.parse(
        "quantum mlops internships in Bengaluru", token_budget_check=deny_budget
    )
    assert res.used_llm is False
    assert res.llm_fallback_failed is True
    assert res.note is not None and "limit" in res.note.lower()
