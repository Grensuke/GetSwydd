"""Unit tests for P2-M5 host allowlist, zero-PII semantic matcher, and post-LLM guards."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest
from app.apply_kit.host_policy import validate_supported_autofill_target
from app.apply_kit.semantic_matcher import (
    ApplySemanticMatcher,
    build_allowlisted_key_catalog,
    clear_semantic_match_cache,
)
from app.core.config import Settings
from app.core.errors import PolicyViolationError, ValidationDomainError
from app.llm.base import (
    EmbeddingResult,
    LLMBudgetExceededError,
    LLMCallContext,
    LLMRateLimitError,
    LLMResult,
    LLMUsage,
)
from app.llm.prompts.apply_field_match_v1 import (
    ApplyFieldMatchLLMItem,
    ApplyFieldMatchLLMOutput,
)
from app.llm.router import LLMRouter
from app.schemas.apply_kit import ApplicationAnswersPublic, CustomAnswerItem
from app.schemas.apply_kit_extension import SemanticFieldCandidate
from pydantic import SecretStr


def _test_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "app_env": "test",
        "jwt_secret": SecretStr("unit-test-secret-at-least-32-chars-long-value"),
        "gemini_tier": "free",
        "llm_primary_provider": "fake",
        "llm_fallback_provider": "gemini",
        "apply_semantic_match_provider": "groq",
        "apply_semantic_daily_llm_tokens": 15_000,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def _canary_answers() -> ApplicationAnswersPublic:
    now = datetime.now(UTC)
    return ApplicationAnswersPublic(
        configured=True,
        phone="CANARY_PHONE_+919988776655",
        mailing_address="CANARY_ADDRESS_77_INDIRANAGAR",
        city="Bengaluru",
        postal_code="560038",
        work_authorization="india_authorized",
        notice_period_days=15,
        willing_to_relocate=True,
        linkedin_url="https://linkedin.com/in/canary-student",
        github_url="CANARY_GITHUB_https://github.com/canary",
        portfolio_url="https://canary.dev",
        custom_answers=[
            CustomAnswerItem(
                id="qa-backend",
                question_hash="abc12345",
                question_label="Why are you excited about distributed systems?",
                answer_text="CANARY_CUSTOM_QA_SECRET_ANSWER_XYZ",
                last_confirmed_at=now,
            )
        ],
        consent_version="2026-12-15-v3",
        required_consent_version="2026-12-15-v3",
        consent_at=now,
        last_confirmed_at=now,
    )


class _DummyTokenBudgetStore:
    def __init__(self, *, remaining: int = 15_000) -> None:
        self.remaining = remaining
        self.settled: list[int] = []
        self.released = 0

    async def reserve_tokens(
        self,
        *,
        pool_key: str,
        estimated_tokens: int,
        daily_token_cap: int,
        ttl_seconds: int = 300,
    ) -> Any:
        del pool_key, ttl_seconds
        cap = min(self.remaining, daily_token_cap)
        if estimated_tokens > cap:
            raise LLMBudgetExceededError("Budget exhausted")
        return {"id": uuid.uuid4(), "est": estimated_tokens}

    async def settle_tokens(self, reservation: Any, *, actual_tokens: int) -> None:
        del reservation
        self.settled.append(actual_tokens)
        self.remaining = max(0, self.remaining - actual_tokens)

    async def release_tokens(self, reservation: Any) -> None:
        del reservation
        self.released += 1


def test_supported_autofill_target_allows_only_greenhouse_lever_unstop_and_dev_localhost() -> None:
    """Generic HTTPS forms and scraped platforms are refused; embedded Greenhouse allowed."""
    gh = validate_supported_autofill_target(
        "https://job-boards.greenhouse.io/razorpay/jobs/4215?gh_src=web",
        allow_localhost=False,
    )
    assert gh.site_family == "greenhouse"

    emb = validate_supported_autofill_target(
        "https://stripe.com/jobs/listing/software-intern/7123456",
        frame_origins=["https://boards.greenhouse.io"],
        allow_localhost=False,
    )
    assert emb.site_family == "greenhouse" and emb.is_embedded_greenhouse is True

    lv = validate_supported_autofill_target("https://jobs.lever.co/paytm/abc-123/apply")
    assert lv.site_family == "lever"

    unstop = validate_supported_autofill_target(
        "https://unstop.com/internships/backend-intern-acme-123456"
    )
    assert unstop.site_family == "unstop"

    # Generic HTTPS site MUST be rejected per Decision 1
    with pytest.raises(PolicyViolationError):
        validate_supported_autofill_target("https://careers.randomcorp.example/apply")

    # Refused platforms rejected
    for blocked in (
        "https://www.linkedin.com/jobs/view/12345",
        "https://www.naukri.com/job-listings-backend-123",
        "https://internshala.com/internship/detail/backend",
    ):
        with pytest.raises(PolicyViolationError):
            validate_supported_autofill_target(blocked)

    # Localhost disallowed in production, allowed in dev/test
    with pytest.raises(PolicyViolationError):
        validate_supported_autofill_target(
            "http://127.0.0.1:4173/lever.html", allow_localhost=False
        )
    local = validate_supported_autofill_target(
        "http://127.0.0.1:4173/lever.html", allow_localhost=True
    )
    assert local.site_family == "local_fixture"

    with pytest.raises(ValidationDomainError):
        validate_supported_autofill_target("https://user:pass@jobs.lever.co/paytm/123")


@pytest.mark.asyncio
async def test_semantic_matcher_zero_pii_leak_guards_and_mandatory_review() -> None:
    """Zero PII reaches LLM prompts; DPDP/wrong-type/invented keys/prompt-injections blocked."""
    clear_semantic_match_cache()
    settings = _test_settings()
    answers = _canary_answers()
    catalog = build_allowlisted_key_catalog(
        answers=answers,
        has_full_name=True,
        has_email=True,
        has_education=True,
        has_skills=True,
    )

    captured_prompts: list[tuple[str, str]] = []

    class _SpyRouter:
        async def extract_structured(
            self,
            *,
            system_prompt: str,
            user_content: str,
            schema: Any,
            ctx: LLMCallContext,
        ) -> LLMResult[ApplyFieldMatchLLMOutput]:
            del schema, ctx
            captured_prompts.append((system_prompt, user_content))
            return LLMResult(
                data=ApplyFieldMatchLLMOutput(
                    mappings=[
                        ApplyFieldMatchLLMItem(
                            field_id="f_gh",
                            suggested_key="github_url",
                            confidence=0.92,
                            explanation="Matches coding repository URL.",
                        ),
                        # Attempted wrong-type spill: phone suggested for url field!
                        ApplyFieldMatchLLMItem(
                            field_id="f_bad_type",
                            suggested_key="phone",
                            confidence=0.95,
                            explanation="Bad spill attempt.",
                        ),
                        # Attempted invented/non-allowlist key!
                        ApplyFieldMatchLLMItem(
                            field_id="f_invented",
                            suggested_key="passport_number",
                            confidence=0.99,
                            explanation="Invented key.",
                        ),
                        # Custom Q&A match
                        ApplyFieldMatchLLMItem(
                            field_id="f_qa",
                            suggested_key="custom_qa:qa-backend",
                            confidence=0.88,
                            explanation="Matches saved custom Q&A prompt.",
                        ),
                    ]
                ),
                provider="groq",
                model="openai/gpt-oss-20b",
                prompt_version="apply_field_match_v1",
                usage=LLMUsage(input_tokens=150, output_tokens=80, estimated_cost_usd=Decimal("0")),
            )

    fields = [
        SemanticFieldCandidate(
            field_id="f_gh",
            label="Public code repository link",
            input_type="url",
        ),
        SemanticFieldCandidate(
            field_id="f_bad_type",
            label="Project homepage link",
            input_type="url",
        ),
        SemanticFieldCandidate(
            field_id="f_invented",
            label="Preferred team preference",
            input_type="text",
        ),
        SemanticFieldCandidate(
            field_id="f_qa",
            label="Tell us why distributed systems excite you",
            input_type="textarea",
            tag_name="textarea",
        ),
        # Blocked deterministically before LLM:
        SemanticFieldCandidate(field_id="f_resume", label="Resume", input_type="file"),
        SemanticFieldCandidate(field_id="f_dob", label="Date of Birth", input_type="date"),
        SemanticFieldCandidate(field_id="f_ctc", label="Expected CTC in INR", input_type="number"),
    ]

    budget_store = _DummyTokenBudgetStore()
    matcher = ApplySemanticMatcher(
        settings=settings,
        budget_store=budget_store,  # type: ignore[arg-type]
        router_override=_SpyRouter(),  # type: ignore[arg-type]
    )
    resp = await matcher.match_fields(site_family="greenhouse", fields=fields, catalog=catalog)

    # Zero PII values EVER reach prompt
    assert len(captured_prompts) == 1
    sys_p, usr_p = captured_prompts[0]
    combined_prompt = f"{sys_p}\n{usr_p}"
    for canary in (
        "CANARY_PHONE",
        "9988776655",
        "CANARY_ADDRESS",
        "INDIRANAGAR",
        "CANARY_GITHUB",
        "canary-student",
        "CANARY_CUSTOM_QA_SECRET_ANSWER_XYZ",
    ):
        assert canary not in combined_prompt

    # DPDP/file/unstored fields NEVER sent inside <UNTRUSTED_FORM_FIELD>
    assert "f_dob" not in usr_p
    assert "f_resume" not in usr_p
    assert "f_ctc" not in usr_p

    by_id = {s.field_id: s for s in resp.suggestions}
    assert by_id["f_gh"].status == "matched"
    assert by_id["f_gh"].suggested_key == "github_url"
    assert by_id["f_gh"].requires_review is True

    assert by_id["f_bad_type"].status == "unmatched"
    assert by_id["f_bad_type"].suggested_key is None
    assert by_id["f_bad_type"].match_source == "policy_guard"

    assert by_id["f_invented"].status == "unmatched"
    assert by_id["f_invented"].suggested_key is None

    assert by_id["f_qa"].status == "matched"
    assert by_id["f_qa"].suggested_key == "custom_qa:qa-backend"
    assert by_id["f_qa"].requires_review is True
    assert by_id["f_qa"].is_sensitive is True
    assert by_id["f_qa"].is_high_risk is True

    assert by_id["f_resume"].status == "manual_only"
    assert by_id["f_dob"].status == "manual_only"
    assert by_id["f_ctc"].status == "manual_only"
    assert sum(budget_store.settled) == 460  # settled on both pool and global


@pytest.mark.asyncio
async def test_semantic_matcher_blocks_free_gemini_and_degrades_on_budget_or_429() -> None:
    """GEMINI_TIER=free never receives semantic match calls, and 429/budget fail safely."""
    clear_semantic_match_cache()
    answers = _canary_answers()
    catalog = build_allowlisted_key_catalog(
        answers=answers,
        has_full_name=True,
        has_email=True,
        has_education=True,
        has_skills=True,
    )
    fields = [SemanticFieldCandidate(field_id="f1", label="Code repository URL", input_type="url")]

    # 1. Free-tier Gemini as primary blocks cleanly
    gem_settings = _test_settings(llm_primary_provider="gemini", gemini_tier="free")
    matcher_gem = ApplySemanticMatcher(
        settings=gem_settings,
        budget_store=_DummyTokenBudgetStore(),  # type: ignore[arg-type]
    )
    res_gem = await matcher_gem.match_fields(
        site_family="lever", fields=fields, catalog=catalog, use_cache=False
    )
    assert res_gem.provider_used == "degraded_manual"
    assert res_gem.suggestions[0].status == "manual_only"

    # 2. Primary raises 429 while gemini_tier=free: disable_fallback=True blocks fallback!
    primary_429 = AsyncMock()
    primary_429.provider_name = "groq"
    primary_429.extract_structured = AsyncMock(side_effect=LLMRateLimitError("429 TPM"))
    fallback_spy = AsyncMock()
    fallback_spy.provider_name = "gemini"
    fallback_spy.extract_structured = AsyncMock()

    router_no_fb = LLMRouter(
        _test_settings(llm_primary_provider="groq", llm_fallback_provider="gemini"),
        primary=primary_429,
        fallback=fallback_spy,
        disable_fallback=True,
    )
    budget_store = _DummyTokenBudgetStore()
    res_429 = await ApplySemanticMatcher(
        settings=_test_settings(llm_primary_provider="groq"),
        budget_store=budget_store,  # type: ignore[arg-type]
        router_override=router_no_fb,
    ).match_fields(site_family="lever", fields=fields, catalog=catalog, use_cache=False)
    assert fallback_spy.extract_structured.await_count == 0
    assert budget_store.released == 2  # both pool and global released
    assert res_429.suggestions[0].status == "manual_only"

    # 3. Exhausted 15K pool degrades cleanly without calling router
    empty_budget = _DummyTokenBudgetStore(remaining=10)
    res_budget = await ApplySemanticMatcher(
        settings=_test_settings(),
        budget_store=empty_budget,  # type: ignore[arg-type]
    ).match_fields(site_family="lever", fields=fields, catalog=catalog, use_cache=False)
    assert res_budget.provider_used == "degraded_manual"
    assert "budget" in (res_budget.degraded_reason or "").lower()
    assert res_budget.suggestions[0].status == "manual_only"


@pytest.mark.asyncio
async def test_semantic_matcher_local_bge_alternative_works_with_zero_api_calls() -> None:
    """Local BGE-small option embeds only labels/descriptors and enforces requires_review."""
    clear_semantic_match_cache()
    answers = _canary_answers()
    catalog = build_allowlisted_key_catalog(
        answers=answers,
        has_full_name=True,
        has_email=True,
        has_education=True,
        has_skills=True,
    )

    class _MockLocalEmbedder:
        async def embed(
            self,
            *,
            texts: list[str],
            ctx: Any,
            task_type: str = "RETRIEVAL_DOCUMENT",
        ) -> EmbeddingResult:
            del ctx, task_type
            # Emit aligned vectors for github vs other items cleanly
            vecs: list[list[float]] = []
            for t in texts:
                low = t.lower()
                if "github" in low or "code" in low:
                    vecs.append([1.0, 0.0, 0.0])
                elif "city" in low:
                    vecs.append([0.0, 1.0, 0.0])
                else:
                    vecs.append([0.0, 0.0, 1.0])
            return EmbeddingResult(
                vectors=vecs,
                provider="local",
                model="BAAI/bge-small-en-v1.5",
                dimension=3,
                usage=LLMUsage(),
            )

    matcher = ApplySemanticMatcher(
        settings=_test_settings(apply_semantic_match_provider="local"),
        local_embedder_override=_MockLocalEmbedder(),  # type: ignore[arg-type]
    )
    res = await matcher.match_fields(
        site_family="unstop",
        fields=[
            SemanticFieldCandidate(
                field_id="f_code", label="Code repository link", input_type="url"
            )
        ],
        catalog=catalog,
        use_cache=False,
    )
    assert res.provider_used == "local_bge"
    assert res.suggestions[0].status == "matched"
    assert res.suggestions[0].suggested_key == "github_url"
    assert res.suggestions[0].match_source == "local_bge"
    assert res.suggestions[0].requires_review is True
