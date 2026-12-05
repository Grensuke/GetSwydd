"""Unit tests for M3 LLM contracts, privacy gates, post-filters, normalizer, and rate limits."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock
from uuid import uuid4

import groq
import httpx
import pytest
from app.core.config import Settings
from app.core.errors import PrivacyGateError
from app.db.models.profile import Skill
from app.llm.base import (
    EmbeddingResult,
    LLMBudgetExceededError,
    LLMCallContext,
    LLMRateLimitError,
    LLMResult,
    LLMUpstreamError,
    LLMUsage,
    LLMValidationError,
    MultimodalTextResult,
    TModel,
)
from app.llm.gemini_client import GeminiClient, GeminiMultimodalExtractor, l2_normalize_vector
from app.llm.groq_client import GroqClient
from app.llm.privacy import (
    LLMPrivacyContext,
    assert_gemini_privacy_allowed,
    resolve_privacy_context,
)
from app.llm.rate_limit import (
    InMemoryDailyBudgetStore,
    PostgresDailyBudgetStore,
    ProviderRateLimiter,
    check_resume_input_token_budget,
    extract_rate_limit_reset_seconds,
    llm_run_scope,
    parse_duration_seconds,
    reset_provider_rate_limiters,
)
from app.llm.router import LLMRouter
from app.llm.strict_schema import to_strict_json_schema
from app.resume.date_validator import validate_profile_dates
from app.resume.embedder import build_profile_text
from app.resume.evidence import MAX_EVIDENCE_CHARS, verify_skill_evidence
from app.resume.normalizer import SkillNormalizer
from app.resume.sanitizer import sanitize_resume_profile
from app.resume.url_verifier import verify_profile_urls
from app.schemas.profile import (
    ContactInfo,
    Education,
    Experience,
    ExtractedSkill,
    LLMResumeProfile,
    NormalizedSkillBatch,
    Project,
    ResumeProfile,
)
from pydantic import BaseModel, ConfigDict, SecretStr
from sqlalchemy.exc import OperationalError


def _make_settings(**overrides: object) -> Settings:
    base: dict[str, Any] = {
        "gemini_tier": "free",
        "gemini_api_key": SecretStr("fake-gemini-key"),
        "groq_api_key": SecretStr("fake-groq-key"),
        "owner_user_emails_raw": "hero.owner@example.edu",
        "app_env": "development",
        "llm_primary_provider": "groq",
        "llm_fallback_provider": "gemini",
        "llm_max_input_tokens_resume_parse": 4500,
        "llm_chars_per_token_estimate": 3.5,
    }
    base.update(overrides)
    return Settings(**base)


def _skill_row(name: str, category: str, aliases: list[str] | None = None) -> Skill:
    return Skill(
        id=uuid4(),
        canonical_name=name,
        category=category,
        aliases=aliases or [],
    )


def _walk_schema_nodes(node: Any) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    if isinstance(node, dict):
        collected.append(node)
        for val in node.values():
            collected.extend(_walk_schema_nodes(val))
    elif isinstance(node, list):
        for item in node:
            collected.extend(_walk_schema_nodes(item))
    return collected


def test_strict_schema_enforces_required_and_rejects_arbitrary_dict() -> None:
    """Strict JSON schema marks every object additionalProperties=False and forbids dicts."""
    for model in (LLMResumeProfile, NormalizedSkillBatch):
        schema = to_strict_json_schema(model)
        for obj in _walk_schema_nodes(schema):
            if obj.get("type") == "object" or "properties" in obj:
                props = obj.get("properties", {})
                assert obj.get("additionalProperties") is False
                assert set(obj.get("required", [])) == set(props.keys())

    class BadMapModel(BaseModel):
        model_config = ConfigDict(extra="forbid")
        links: dict[str, str]

    with pytest.raises(ValueError, match="explicit object properties"):
        to_strict_json_schema(BadMapModel)


def test_validate_profile_dates_enforces_formats_order_and_future_bounds() -> None:
    """Dates only keep YYYY/YYYY-MM, 'present' only on end, and enforce start <= end."""
    ref_now = datetime(2026, 6, 15, tzinfo=UTC)
    profile = ResumeProfile(
        contact=ContactInfo(),
        education=[
            Education(institution="NIT Warangal", start_year=2026, end_year=2024),
            Education(institution="IIT Madras", start_year=2022, end_year=2026),
            Education(institution="Future Univ", start_year=2025, end_year=2035),
        ],
        experience=[
            Experience(
                company="Razorpay",
                role="Intern",
                start="present",
                end="2025-02",
            ),
            Experience(
                company="Flipkart",
                role="SDE Intern",
                start="2025-06",
                end="2025-04",
            ),
            Experience(
                company="Zerodha",
                role="Backend Intern",
                start="2025-05",
                end="Present",
            ),
            Experience(
                company="Swiggy",
                role="Intern",
                start="Summer 2024",
                end="2029-01",
            ),
        ],
    )
    cleaned, reasons = validate_profile_dates(profile, reference_now=ref_now)
    assert cleaned.education[0].start_year == 2026 and cleaned.education[0].end_year is None
    assert cleaned.education[1].start_year == 2022 and cleaned.education[1].end_year == 2026
    assert cleaned.education[2].end_year is None
    assert cleaned.experience[0].start is None and cleaned.experience[0].end == "2025-02"
    assert cleaned.experience[1].start == "2025-06" and cleaned.experience[1].end is None
    assert cleaned.experience[2].start == "2025-05" and cleaned.experience[2].end == "present"
    assert cleaned.experience[3].start is None and cleaned.experience[3].end is None
    assert reasons


def test_verify_profile_urls_drops_invented_urls_and_separates_contact_links() -> None:
    """URL verifier drops fabricated/unsafe URLs and excludes contact links from profile_text."""
    source_text = (
        "Aarav Sharma | https://github.com/aarav/kaveri-api | "
        "Live demo at https://kaveri.example.in/demo"
    )
    extracted_links = [
        {"url": "https://linkedin.com/in/aarav-sharma", "label": "LinkedIn", "is_contact": True},
        {"url": "https://github.com/aarav/kaveri-api", "label": "GitHub", "is_contact": False},
    ]
    profile = ResumeProfile(
        contact=ContactInfo(
            full_name="Aarav Sharma",
            email="aarav@example.edu",
            phone="+919876543210",
            links={
                "linkedin": "https://linkedin.com/in/aarav-sharma",
                "fake_blog": "https://invented-site.example.com",
                "xss": "javascript:alert(1)",
            },
        ),
        projects=[
            Project(
                name="Kaveri API",
                description="FastAPI gateway",
                tech=["Python", "FastAPI"],
                links=[
                    "https://github.com/aarav/kaveri-api",
                    "https://kaveri.example.in/demo",
                    "https://hallucinated.example.org/repo",
                ],
            )
        ],
    )
    verified, dropped_count = verify_profile_urls(
        profile,
        extracted_links=extracted_links,
        extracted_text=source_text,
    )
    assert dropped_count == 3
    assert verified.contact.links == {"linkedin": "https://linkedin.com/in/aarav-sharma"}
    assert verified.projects[0].links == [
        "https://github.com/aarav/kaveri-api",
        "https://kaveri.example.in/demo",
    ]
    profile_text = build_profile_text(verified, [])
    assert "aarav@example.edu" not in profile_text
    assert "+919876543210" not in profile_text
    assert "linkedin.com" not in profile_text
    assert "https://github.com/aarav/kaveri-api" in profile_text


def test_sanitizer_scrubs_dpdp_forbidden_fields_without_stripping_cities() -> None:
    """Sanitizer scrubs DOB/age/gender/religion/caste/marital/parents/IDs while keeping cities."""
    profile = ResumeProfile(
        contact=ContactInfo(full_name="Priya Verma", location="Bengaluru, Karnataka"),
        summary=(
            "Final year B.Tech student in Bengaluru. "
            "DOB: 14-08-2003. Age: 22. Gender: Female. Caste: General. PAN: ABCDE1234F."
        ),
        experience=[
            Experience(
                company="Flipkart (Mumbai)",
                role="Backend Intern",
                summary=[
                    "Built caching service in Mumbai.",
                    "Father's Name: Rajesh Verma. Marital Status: Unmarried. "
                    "Aadhaar: 799273987131.",
                ],
            )
        ],
        projects=[
            Project(
                name="Campus Portal",
                description="Deployed at IIT Bombay. Passport No: K1234567. Nationality: Indian.",
                tech=["Python"],
            )
        ],
        certifications=["AWS Cloud Practitioner | Religion: Hindu"],
        achievements=["Hackathon Winner | Photo: headshot.jpg"],
    )
    cleaned, _report = sanitize_resume_profile(profile, extracted_links=None, extracted_text="")
    dumped = cleaned.model_dump_json()
    for forbidden in (
        "14-08-2003",
        "Female",
        "General",
        "ABCDE1234F",
        "Rajesh Verma",
        "Unmarried",
        "799273987131",
        "K1234567",
        "Indian",
        "Hindu",
        "headshot.jpg",
    ):
        assert forbidden not in dumped
    assert "Bengaluru" in (cleaned.summary or "")
    assert "Mumbai" in cleaned.experience[0].company
    assert "IIT Bombay" in cleaned.projects[0].description


def test_verify_skill_evidence_caps_length_and_rejects_disqualifying_claims() -> None:
    """Evidence guard caps 200 chars, supports hyphen wraps, and drops interest/team claims."""
    resume_text = (
        "Implemented asynchronous microservices architec-\n"
        "ture using FastAPI and PostgreSQL during my internship.\n"
        "Interested in learning Kubernetes and Rust next semester.\n"
        "My teammate built the Kafka ingestion pipeline while I focused on docs.\n"
        "I have no experience with GraphQL.\n"
    )
    long_ev = "Implemented " + ("very detailed backend API work " * 10)
    assert len(long_ev) > MAX_EVIDENCE_CHARS

    skills = [
        ExtractedSkill(
            name="FastAPI",
            category="framework",
            evidence=(
                "Implemented asynchronous microservices architecture using FastAPI and PostgreSQL"
            ),
            source="explicit",
            confidence=0.95,
        ),
        ExtractedSkill(
            name="Kubernetes",
            category="tool",
            evidence="Kubernetes",
            source="explicit",
            confidence=0.70,
        ),
        ExtractedSkill(
            name="Kafka",
            category="tool",
            evidence="teammate built the Kafka ingestion pipeline",
            source="explicit",
            confidence=0.80,
        ),
        ExtractedSkill(
            name="GraphQL",
            category="concept",
            evidence="GraphQL",
            source="explicit",
            confidence=0.60,
        ),
        ExtractedSkill(
            name="GhostSkill",
            category="other",
            evidence="Built enterprise blockchain compiler not present in text",
            source="explicit",
            confidence=0.90,
        ),
        ExtractedSkill.model_construct(
            name="Overlong",
            category="other",
            evidence=long_ev,
            source="explicit",
            confidence=0.80,
        ),
    ]
    kept, drops = verify_skill_evidence(skills, extracted_text=resume_text)
    assert [s.name for s in kept] == ["FastAPI"]
    assert len(kept[0].evidence) <= MAX_EVIDENCE_CHARS
    assert len(drops) == 5


@pytest.mark.asyncio
async def test_skill_normalizer_protects_short_skills_from_fuzzy_and_llm() -> None:
    """Skills <=3 chars only match exact/alias, never RapidFuzz or fuzzy LLM mapping."""
    taxonomy = [
        _skill_row("C", "language", ["c language"]),
        _skill_row("R", "language", ["r language"]),
        _skill_row("Go", "language", ["golang"]),
        _skill_row("React", "framework", ["reactjs", "react.js"]),
        _skill_row("PostgreSQL", "database", ["postgres"]),
        _skill_row("Kubernetes", "tool", ["k8s"]),
    ]
    normalizer = SkillNormalizer(taxonomy, fuzzy_threshold=90.0)
    extracted = [
        ExtractedSkill(
            name="C", category="language", evidence="Used C", source="explicit", confidence=0.9
        ),
        ExtractedSkill(
            name="X9Z", category="other", evidence="Used X9Z", source="explicit", confidence=0.8
        ),
        ExtractedSkill(
            name="ReactJS",
            category="framework",
            evidence="ReactJS UI",
            source="explicit",
            confidence=0.9,
        ),
        ExtractedSkill(
            name="Kubernetess",
            category="tool",
            evidence="K8s deploy",
            source="explicit",
            confidence=0.85,
        ),
    ]
    normalized = await normalizer.normalize_skills(extracted)
    by_raw = {item.raw_name: item for item in normalized}
    assert by_raw["C"].normalized_name == "C" and by_raw["C"].match_tier == "exact_alias"
    assert by_raw["X9Z"].skill_id is None and by_raw["X9Z"].match_tier == "unknown"
    assert (
        by_raw["ReactJS"].normalized_name == "React"
        and by_raw["ReactJS"].match_tier == "exact_alias"
    )
    assert (
        by_raw["Kubernetess"].normalized_name == "Kubernetes"
        and by_raw["Kubernetess"].match_tier == "fuzzy"
    )


def test_privacy_gate_and_budget_checks() -> None:
    """Free-tier Gemini gate fails closed for non-owner real data; owner disabled in prod."""
    dev_settings = _make_settings(app_env="development", gemini_tier="free")
    prod_settings = dev_settings.model_copy(update={"app_env": "production"})

    non_owner = resolve_privacy_context(
        "student@college.edu", is_synthetic=False, settings=dev_settings
    )
    owner_dev = resolve_privacy_context(
        "Hero.Owner@example.edu", is_synthetic=False, settings=dev_settings
    )
    owner_prod = resolve_privacy_context(
        "hero.owner@example.edu", is_synthetic=False, settings=prod_settings
    )
    synth = resolve_privacy_context(None, is_synthetic=True, settings=prod_settings)

    assert owner_dev.is_owner_dev is True
    assert owner_prod.is_owner_dev is False

    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(non_owner, dev_settings)
    with pytest.raises(PrivacyGateError):
        assert_gemini_privacy_allowed(owner_prod, prod_settings)

    # Owner in dev and synthetic cases in dev/prod are permitted on free tier
    assert_gemini_privacy_allowed(owner_dev, dev_settings)
    assert_gemini_privacy_allowed(synth, prod_settings)

    # Oversized resume rejected deterministically rather than truncated
    huge_resume = "Python engineer experience. " * 1200
    with pytest.raises(LLMBudgetExceededError):
        check_resume_input_token_budget(huge_resume, settings=dev_settings)


@pytest.mark.asyncio
async def test_gemini_client_and_multimodal_block_before_network() -> None:
    """GeminiClient embed/extract and GeminiMultimodalExtractor block non-owner data pre-call."""
    settings = _make_settings(gemini_tier="free", gemini_api_key=SecretStr("unused"))
    non_owner = LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False)
    ctx = LLMCallContext(purpose="test", prompt_version="v1", privacy_ctx=non_owner)

    gemini = GeminiClient(settings)
    with pytest.raises(PrivacyGateError):
        await gemini.embed(texts=["hello"], ctx=ctx)
    with pytest.raises(PrivacyGateError):
        await gemini.extract_structured(
            system_prompt="s",
            user_content="u",
            schema=NormalizedSkillBatch,
            ctx=ctx,
        )
    extractor = GeminiMultimodalExtractor(settings, client=gemini)
    with pytest.raises(PrivacyGateError):
        await extractor.extract_pdf(b"%PDF-1.4", privacy_ctx=non_owner)

    normed = l2_normalize_vector([3.0, 4.0])
    assert pytest.approx(sum(x * x for x in normed), abs=1e-6) == 1.0


@pytest.mark.asyncio
async def test_rate_limiter_scoped_runs_atomic_reservations_and_reconciliation() -> None:
    """Per-run counter isolates scopes cleanly; daily store reserves, reconciles, and releases."""
    reset_provider_rate_limiters()
    store = InMemoryDailyBudgetStore()
    limiter = ProviderRateLimiter(
        provider="groq",
        rpm_limit=100,
        tpm_limit=50_000,
        max_calls_per_run=2,
        daily_budget_usd=Decimal("0.010"),
        budget_store=store,
    )

    # 1. Repeated isolated run scopes reset cleanly at scope boundary (never lifetime lockout).
    async with llm_run_scope(groq_limit=2):
        lease1 = await limiter.acquire(estimated_tokens=500, estimated_cost_usd=Decimal("0.002"))
        lease2 = await limiter.acquire(estimated_tokens=500, estimated_cost_usd=Decimal("0.002"))
        with pytest.raises(LLMBudgetExceededError):
            await limiter.acquire(estimated_tokens=500, estimated_cost_usd=Decimal("0.001"))
        await limiter.commit_lease(lease1, actual_tokens=300, actual_cost_usd=Decimal("0.001"))
        await limiter.release_lease(lease2)
        # Double commit/release are strictly idempotent (zero double counting)
        await limiter.commit_lease(lease1, actual_tokens=300, actual_cost_usd=Decimal("0.005"))
        await limiter.release_lease(lease2)

    reserved_now, spent_now = await store.inspect_day("groq")
    assert reserved_now == Decimal("0")
    assert spent_now == Decimal("0.001")

    # Outside any run scope, API calls > max_calls_per_run succeed until daily USD budget hits cap.
    for _ in range(3):
        lease_extra = await limiter.acquire(
            estimated_tokens=500, estimated_cost_usd=Decimal("0.002")
        )
        await limiter.commit_lease(lease_extra, actual_tokens=300, actual_cost_usd=Decimal("0.002"))
    # Total spent = 0.001 + 3*0.002 = 0.007; remaining daily budget = 0.003
    reserved_now, spent_now = await store.inspect_day("groq")
    assert reserved_now == Decimal("0")
    assert spent_now == Decimal("0.007")

    # 2. Concurrent reservation burst cannot overspend daily cap.
    async def _try_reserve() -> bool:
        try:
            lease_c = await limiter.acquire(
                estimated_tokens=500, estimated_cost_usd=Decimal("0.002")
            )
            await asyncio.sleep(0.01)
            await limiter.commit_lease(lease_c, actual_tokens=500, actual_cost_usd=Decimal("0.002"))
            return True
        except LLMBudgetExceededError:
            return False

    outcomes = await asyncio.gather(*(_try_reserve() for _ in range(5)))
    assert outcomes.count(True) == 1  # only 1 fits inside remaining $0.003 at $0.002 each
    reserved_final, spent_final = await store.inspect_day("groq")
    assert reserved_final == Decimal("0")
    assert spent_final == Decimal("0.009")


class _StubClient:
    def __init__(self, provider_name: str, actions: list[Any]) -> None:
        self.provider_name = provider_name
        self._actions = list(actions)
        self.calls: list[str] = []

    async def extract_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
        del system_prompt, schema, ctx, model_override
        self.calls.append(user_content)
        action = self._actions.pop(0)
        if isinstance(action, Exception):
            raise action
        return cast(LLMResult[TModel], action)

    async def judge_structured(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema: type[TModel],
        ctx: LLMCallContext,
        model_override: str | None = None,
    ) -> LLMResult[TModel]:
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
        texts: Any,
        ctx: LLMCallContext,
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> EmbeddingResult:
        del texts, ctx, task_type
        return EmbeddingResult(
            vectors=[], provider=self.provider_name, model="stub", dimension=1536, usage=LLMUsage()
        )

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        del system_prompt, pdf_bytes, ctx
        return MultimodalTextResult(
            text="",
            provider=self.provider_name,
            model="stub",
            prompt_version="v1",
            usage=LLMUsage(),
        )


@pytest.mark.asyncio
async def test_router_retries_validation_without_fallback_and_gates_rate_limit_fallback() -> None:
    """Validation retries stay on primary; rate limits fall back only when privacy gate allows."""
    settings = _make_settings(gemini_tier="free")
    owner_ctx = LLMCallContext(
        purpose="resume_extract",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=True),
    )
    student_ctx = LLMCallContext(
        purpose="resume_extract",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False),
    )

    ok_res = LLMResult(
        data=NormalizedSkillBatch(items=[]),
        provider="groq",
        model="openai/gpt-oss-20b",
        prompt_version="v1",
        usage=LLMUsage(input_tokens=10, output_tokens=5, latency_ms=5),
    )
    primary = _StubClient("groq", [LLMValidationError("missing field"), ok_res])
    fallback = _StubClient("gemini", [ok_res])
    router = LLMRouter(settings, primary=primary, fallback=fallback)
    res = await router.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=student_ctx
    )
    assert res.provider == "groq"
    assert len(primary.calls) == 2
    assert "PREVIOUS_VALIDATION_ERROR" in primary.calls[1]
    assert len(fallback.calls) == 0

    # Validation exhaustion NEVER falls back to Gemini
    primary_val_fail = _StubClient(
        "groq",
        [LLMValidationError("e1"), LLMValidationError("e2"), LLMValidationError("e3")],
    )
    router_no_fb = LLMRouter(settings, primary=primary_val_fail, fallback=fallback)
    with pytest.raises(LLMValidationError):
        await router_no_fb.extract_structured(
            system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=owner_ctx
        )
    assert len(fallback.calls) == 0

    # RateLimitError blocks fallback for non-owner on free Gemini tier, allows for owner
    primary_rl = _StubClient("groq", [LLMRateLimitError("429")])
    router_blocked = LLMRouter(settings, primary=primary_rl, fallback=fallback)
    with pytest.raises(PrivacyGateError):
        await router_blocked.extract_structured(
            system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=student_ctx
        )
    assert len(fallback.calls) == 0

    primary_rl2 = _StubClient("groq", [LLMRateLimitError("429")])
    router_allowed = LLMRouter(settings, primary=primary_rl2, fallback=fallback)
    res_fb = await router_allowed.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=owner_ctx
    )
    assert res_fb.provider == "groq"  # from stub ok_res payload; fallback was invoked
    assert len(fallback.calls) == 1


def test_url_verifier_symmetric_contact_vs_project_classification_and_dedupe() -> None:
    """Both contact.links and projects[].links enforce classification, text fallback, & dedupe."""
    raw_text = (
        "Personal site https://priya.dev/ and code https://gitlab.com/priya/ledger-api "
        "plus https://github.com/priya/cli-tool"
    )
    extracted_links = [
        {"url": "https://linkedin.com/in/priya-v", "label": "LinkedIn", "is_contact": True},
        {"url": "https://github.com/priya/cli-tool", "label": "GitHub", "is_contact": False},
    ]
    profile = ResumeProfile(
        contact=ContactInfo(
            full_name="Priya Verma",
            links={
                "linkedin": "https://linkedin.com/in/priya-v",
                "linkedin_dup": "https://linkedin.com/in/priya-v/",
                "site": "https://priya.dev",
                # Wrong category: project URLs placed inside contact.links must be dropped!
                "sneaky_github": "https://github.com/priya/cli-tool",
                "sneaky_gitlab": "https://gitlab.com/priya/ledger-api",
                # Unknown URL must be dropped!
                "unknown": "https://not-in-resume.example.com",
            },
        ),
        projects=[
            Project(
                name="CLI Tool",
                description="Fast CLI",
                tech=["Python"],
                links=[
                    "https://github.com/priya/cli-tool",
                    "https://github.com/priya/cli-tool/",
                    "https://gitlab.com/priya/ledger-api",
                    # Wrong category: contact URLs inside projects[].links must be dropped!
                    "https://linkedin.com/in/priya-v",
                    "https://priya.dev",
                    # Unknown + unsafe
                    "https://fabricated.example.org/app",
                    "javascript:alert(1)",
                ],
            )
        ],
    )
    verified, dropped = verify_profile_urls(
        profile, extracted_links=extracted_links, extracted_text=raw_text
    )
    assert verified.contact.links == {
        "linkedin": "https://linkedin.com/in/priya-v",
        "site": "https://priya.dev/",
    }
    assert verified.projects[0].links == [
        "https://github.com/priya/cli-tool",
        "https://gitlab.com/priya/ledger-api",
    ]
    # Drops: linkedin_dup, sneaky_github, sneaky_gitlab, unknown, github_dup, linkedin, priya.dev,
    # fabricated, javascript = 9
    assert dropped == 9


def test_sanitizer_and_embedder_scrub_education_evidence_and_identity_everywhere() -> None:
    """Sanitize education/skills.evidence & ensure profile_text omits identity/contact/address."""
    profile = ResumeProfile(
        contact=ContactInfo(
            full_name="Nithilan Posani",
            email="nithilan@example.edu",
            phone="+919876543210",
            location="Flat 402, MG Road, Bengaluru 560038",
            links={"custom_me": "https://nithilan.example.dev/about"},
        ),
        summary=(
            "Nithilan Posani here (nithilan@example.edu, +919876543210, "
            "Flat 402, MG Road, Bengaluru 560038, https://nithilan.example.dev/about). "
            "Built Python APIs at Flipkart Mumbai."
        ),
        education=[
            Education(
                institution="IIT Bombay, Mumbai | DOB: 12-05-2003 | Father: Suresh",
                degree="B.Tech CSE (Gender: Male)",
                field_of_study="CS | Religion: Hindu | Caste: General",
                start_year=2022,
                end_year=2026,
                grade="8.9 CGPA | PAN: ABCDE1234F",
            )
        ],
        experience=[
            Experience(
                company="Razorpay Bengaluru",
                role="Backend Intern",
                summary=["Nithilan built FastAPI endpoints for Bengaluru payroll team."],
            )
        ],
        skills=[
            ExtractedSkill(
                name="Python",
                category="language",
                evidence="Built Python APIs; Aadhaar 499118665243; Email nithilan@example.edu",
                source="explicit",
                confidence=0.95,
            )
        ],
        certifications=["AWS SAA | Marital Status: Unmarried"],
        achievements=["Nithilan Posani won SIH | Nationality: Indian"],
    )
    sanitized, _ = sanitize_resume_profile(
        profile.model_copy(
            update={"summary": (profile.summary or "") + " Handled 250000 daily requests cleanly."}
        ),
        extracted_links=[
            {
                "url": "https://nithilan.example.dev/about",
                "label": "Personal Site",
                "is_contact": True,
            }
        ],
        extracted_text="",
    )
    edu_dumped = sanitized.education[0].model_dump_json()
    for secret in ("12-05-2003", "Suresh", "Male", "Hindu", "General", "ABCDE1234F"):
        assert secret not in edu_dumped
    assert "IIT Bombay" in sanitized.education[0].institution
    assert "Mumbai" in sanitized.education[0].institution
    assert "nithilan@example.edu" not in sanitized.skills[0].evidence

    p_text = build_profile_text(sanitized, [])
    for leaked in (
        "Nithilan",
        "Posani",
        "nithilan@example.edu",
        "9876543210",
        "Flat 402",
        "560038",
        "nithilan.example.dev",
        "Unmarried",
        "Indian",
    ):
        assert leaked.lower() not in p_text.lower()
    # Legitimate education, employer cities, and numeric metrics remain intact!
    assert "IIT Bombay" in p_text
    assert "Razorpay Bengaluru" in p_text
    assert "250000" in p_text


@pytest.mark.asyncio
async def test_groq_retry_releases_failed_attempts_and_budget_fails_closed_on_db_error() -> None:
    """Failed Groq retries release reservations cleanly; DB error raises LLMBudgetExceededError."""
    store = InMemoryDailyBudgetStore()
    settings = _make_settings(groq_daily_budget_usd=1.0)
    limiter = ProviderRateLimiter(
        provider="groq",
        rpm_limit=100,
        tpm_limit=100_000,
        max_calls_per_run=5,
        daily_budget_usd=Decimal("1.0"),
        budget_store=store,
    )

    dummy_req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    ok_resp = SimpleNamespace(
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=40),
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"items": []}'))],
    )
    fake_create = AsyncMock(
        side_effect=[
            groq.APITimeoutError(request=dummy_req),
            ok_resp,
        ]
    )
    fake_sdk = cast(
        Any,
        SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))),
    )
    client = GroqClient(settings, limiter=limiter, sdk_client=fake_sdk)
    ctx = LLMCallContext(
        purpose="skill_normalize",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=True, is_owner_dev=False),
    )

    res = await client.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert res.usage.input_tokens == 120 and res.usage.output_tokens == 40
    reserved, spent = await store.inspect_day("groq")
    assert reserved == Decimal("0")
    assert spent == res.usage.estimated_cost_usd  # only the successful attempt is charged!

    # Broken PostgresDailyBudgetStore MUST fail closed cleanly.
    def _broken_factory() -> Any:
        class _BrokenSession:
            async def __aenter__(self) -> Any:
                raise OperationalError("SELECT 1", {}, Exception("db down"))

            async def __aexit__(self, *_args: object) -> None:
                return None

        return lambda: _BrokenSession()

    pg_store = PostgresDailyBudgetStore(_broken_factory)
    fail_closed_limiter = ProviderRateLimiter(
        provider="groq",
        rpm_limit=100,
        tpm_limit=100_000,
        max_calls_per_run=5,
        daily_budget_usd=Decimal("1.0"),
        budget_store=pg_store,
    )
    with pytest.raises(LLMBudgetExceededError, match="unavailable"):
        await fail_closed_limiter.acquire(estimated_tokens=100, estimated_cost_usd=Decimal("0.001"))


@pytest.mark.asyncio
async def test_rate_limiter_honors_provider_reset_beyond_70s_and_reconciles_timestamps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Batch waits respect >70s provider resets; short interactive waits still fail fast."""
    sim_time = [100.0]

    def fake_monotonic() -> float:
        return sim_time[0]

    async def fast_sleep(seconds: float) -> None:
        sim_time[0] += seconds

    monkeypatch.setattr("app.llm.rate_limit.time.monotonic", fake_monotonic)
    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    store = InMemoryDailyBudgetStore()
    limiter = ProviderRateLimiter(
        provider="groq",
        rpm_limit=30,
        tpm_limit=8000,
        max_calls_per_run=10,
        daily_budget_usd=Decimal("1.0"),
        budget_store=store,
    )

    assert parse_duration_seconds("19.439999999s") == pytest.approx(19.44, abs=1e-3)
    assert parse_duration_seconds("585ms") == pytest.approx(0.585)
    assert parse_duration_seconds("1m26.4s") == pytest.approx(86.4)
    reset_s, kind = extract_rate_limit_reset_seconds(
        {"x-ratelimit-reset-tokens": "997ms"},
        "Limit 200000, Used 197847, Requested 2198. Please try again in 19.44s (TPD).",
    )
    assert reset_s == pytest.approx(19.44)
    assert kind == "TPD"

    # Interactive wait (15s) fails fast when provider cooldown is 85s.
    await limiter.note_provider_backoff(85.0)
    with pytest.raises(LLMRateLimitError, match="exhausted wait budget"):
        await limiter.acquire(
            estimated_tokens=500,
            estimated_cost_usd=Decimal("0.001"),
            max_wait_seconds=15.0,
        )

    # Batch wait (70s) does NOT abort prematurely at 70s; waits out the 85s reset cleanly.
    lease = await limiter.acquire(
        estimated_tokens=500,
        estimated_cost_usd=Decimal("0.001"),
        max_wait_seconds=70.0,
    )
    assert sim_time[0] >= 185.0
    sim_time[0] += 3.0
    await limiter.commit_lease(lease, actual_tokens=420, actual_cost_usd=Decimal("0.0005"))
    assert lease._window_entry is not None
    assert lease._window_entry.tokens == 420
    assert lease._window_entry.timestamp == pytest.approx(sim_time[0])


@pytest.mark.asyncio
async def test_groq_respects_reset_header_counts_schema_tokens_and_fails_fast_on_long_tpd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Groq retries honor Retry-After/reset text, reconcile reasoning, and reject huge TPD waits."""
    sim_time = [0.0]
    sleeps: list[float] = []

    def fake_monotonic() -> float:
        return sim_time[0]

    async def fast_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        sim_time[0] += seconds

    monkeypatch.setattr("app.llm.rate_limit.time.monotonic", fake_monotonic)
    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    store = InMemoryDailyBudgetStore()
    settings = _make_settings(groq_daily_budget_usd=1.0, groq_tpm_limit=8000)
    limiter = ProviderRateLimiter(
        provider="groq",
        rpm_limit=30,
        tpm_limit=8000,
        max_calls_per_run=10,
        daily_budget_usd=Decimal("1.0"),
        budget_store=store,
    )

    dummy_req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    rate_resp = httpx.Response(
        429,
        request=dummy_req,
        headers={"x-ratelimit-reset-tokens": "500ms"},
    )
    tpd_drip_err = groq.RateLimitError(
        "Rate limit reached on tokens per day (TPD): Limit 200000, Used 197847, "
        "Requested 2198. Please try again in 19.44s.",
        response=rate_resp,
        body={"error": {"type": "tokens"}},
    )
    ok_resp = SimpleNamespace(
        usage=SimpleNamespace(
            prompt_tokens=2198,
            completion_tokens=420,
            total_tokens=2618,
            completion_tokens_details={"reasoning_tokens": 180},
        ),
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"items": []}'))],
    )
    fake_create = AsyncMock(side_effect=[tpd_drip_err, ok_resp])
    fake_sdk = cast(
        Any,
        SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))),
    )
    client = GroqClient(settings, limiter=limiter, sdk_client=fake_sdk)
    ctx = LLMCallContext(
        purpose="job_enrich",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False),
        max_output_tokens=900,
        estimated_reasoning_tokens=500,
        rate_limit_max_wait_seconds=180.0,
    )

    res = await client.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert res.usage.input_tokens == 2198 and res.usage.output_tokens == 420
    # Must wait ~19.94s (19.44s + 0.5s) across sleeps, not 1s fixed backoff!
    assert sum(sleeps) >= 19.44
    assert fake_create.await_count == 2
    reserved, spent = await store.inspect_day("groq")
    assert reserved == Decimal("0")
    assert spent == res.usage.estimated_cost_usd

    # Huge TPD reset (1h30m = 5400s > wait ceiling) fails fast immediately on attempt 1.
    long_err = groq.RateLimitError(
        "Limit 200000 (TPD). Please try again in 1h30m.",
        response=httpx.Response(429, request=dummy_req),
        body=None,
    )
    fail_create = AsyncMock(side_effect=[long_err])
    fail_sdk = cast(
        Any,
        SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fail_create))),
    )
    fast_fail_client = GroqClient(settings, limiter=limiter, sdk_client=fail_sdk)
    with pytest.raises(LLMRateLimitError) as exc_info:
        await fast_fail_client.extract_structured(
            system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
        )
    assert exc_info.value.limit_kind == "TPD"
    assert exc_info.value.retry_after_seconds == pytest.approx(5400.0)
    assert fail_create.await_count == 1


@pytest.mark.asyncio
async def test_gemini_retries_transient_503_with_clean_lease_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gemini fallback retries transient 503s with bounded backoff without retrying 403s."""
    sim_time = [0.0]
    sleeps: list[float] = []

    def fake_monotonic() -> float:
        return sim_time[0]

    async def fast_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        sim_time[0] += seconds

    monkeypatch.setattr("app.llm.rate_limit.time.monotonic", fake_monotonic)
    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    store = InMemoryDailyBudgetStore()
    settings = _make_settings(gemini_tier="free", gemini_api_key="test-key")
    limiter = ProviderRateLimiter(
        provider="gemini",
        rpm_limit=100,
        tpm_limit=30_000,
        max_calls_per_run=10,
        daily_budget_usd=Decimal("1.0"),
        budget_store=store,
    )
    client = GeminiClient(settings, limiter=limiter)

    ok_raw = {
        "parsing_error": None,
        "parsed": NormalizedSkillBatch(items=[]),
        "raw": SimpleNamespace(
            usage_metadata={
                "input_tokens": 1100,
                "output_tokens": 300,
                "total_tokens": 1400,
                "output_token_details": {"reasoning": 110},
            }
        ),
    }
    mock_ainvoke = AsyncMock(
        side_effect=[
            RuntimeError("503 UNAVAILABLE: high demand"),
            RuntimeError("503 UNAVAILABLE: temporarily unavailable"),
            ok_raw,
        ]
    )
    fake_structured = SimpleNamespace(ainvoke=mock_ainvoke)
    fake_chat = SimpleNamespace(with_structured_output=lambda *_a, **_kw: fake_structured)
    monkeypatch.setattr(client, "_build_chat_model", lambda **_kw: fake_chat)

    ctx = LLMCallContext(
        purpose="job_enrich",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False),
        max_output_tokens=900,
        estimated_reasoning_tokens=500,
        rate_limit_max_wait_seconds=180.0,
    )
    res = await client.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert res.usage.input_tokens == 1100 and res.usage.output_tokens == 300
    assert mock_ainvoke.await_count == 3
    assert len(sleeps) == 2
    reserved, spent = await store.inspect_day("gemini")
    assert reserved == Decimal("0")
    assert spent == res.usage.estimated_cost_usd  # charged strictly once

    # Permanent 400 and 403 client errors must fail immediately without retries.
    for perm_err_msg in ("403 PERMISSION_DENIED", "400 INVALID_ARGUMENT"):
        perm_ainvoke = AsyncMock(side_effect=RuntimeError(perm_err_msg))
        fake_chat_perm = SimpleNamespace(
            with_structured_output=lambda *_a, _fn=perm_ainvoke, **_kw: SimpleNamespace(ainvoke=_fn)
        )
        monkeypatch.setattr(client, "_build_chat_model", lambda _fc=fake_chat_perm, **_kw: _fc)
        with pytest.raises(LLMUpstreamError, match="RuntimeError"):
            await client.extract_structured(
                system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
            )
        assert perm_ainvoke.await_count == 1

    # Transient 429 and TimeoutError retry with bounded backoff cleanly without duplicating charges.
    rl_ainvoke = AsyncMock(side_effect=[RuntimeError("429 RESOURCE_EXHAUSTED"), ok_raw])
    monkeypatch.setattr(
        client,
        "_build_chat_model",
        lambda **_kw: SimpleNamespace(
            with_structured_output=lambda *_a, **_k: SimpleNamespace(ainvoke=rl_ainvoke)
        ),
    )
    sleeps.clear()
    res_rl = await client.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert rl_ainvoke.await_count == 2
    assert sum(sleeps) >= 2.0
    assert res_rl.provider == "gemini"

    timeout_ainvoke = AsyncMock(side_effect=[TimeoutError(), TimeoutError(), TimeoutError()])
    monkeypatch.setattr(
        client,
        "_build_chat_model",
        lambda **_kw: SimpleNamespace(
            with_structured_output=lambda *_a, **_k: SimpleNamespace(ainvoke=timeout_ainvoke)
        ),
    )
    sleeps.clear()
    with pytest.raises(LLMUpstreamError, match="timed out"):
        await client.extract_structured(
            system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
        )
    assert timeout_ainvoke.await_count == 3
    assert len(sleeps) == 2 and all(s >= 2.0 for s in sleeps)

    # Exponential progression check on retries (attempt 0 < attempt 1).
    s503_ainvoke = AsyncMock(
        side_effect=[
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("503 UNAVAILABLE"),
            ok_raw,
        ]
    )
    monkeypatch.setattr(
        client,
        "_build_chat_model",
        lambda **_kw: SimpleNamespace(
            with_structured_output=lambda *_a, **_k: SimpleNamespace(ainvoke=s503_ainvoke)
        ),
    )
    sleeps.clear()
    await client.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0]


@pytest.mark.asyncio
async def test_router_simulated_groq_429_routes_cleanly_to_gemini(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulated Groq TPD 429 routes one request via LLMRouter to Gemini fallback cleanly."""

    async def fast_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr("app.llm.rate_limit.asyncio.sleep", fast_sleep)

    settings = _make_settings(
        gemini_tier="free",
        gemini_api_key="test-key",
        llm_primary_provider="groq",
        llm_fallback_provider="gemini",
    )
    groq_store = InMemoryDailyBudgetStore()
    gem_store = InMemoryDailyBudgetStore()
    groq_lim = ProviderRateLimiter(
        provider="groq",
        rpm_limit=30,
        tpm_limit=8000,
        max_calls_per_run=5,
        daily_budget_usd=Decimal("1.0"),
        budget_store=groq_store,
    )
    gem_lim = ProviderRateLimiter(
        provider="gemini",
        rpm_limit=100,
        tpm_limit=30_000,
        max_calls_per_run=5,
        daily_budget_usd=Decimal("1.0"),
        budget_store=gem_store,
    )

    dummy_req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    long_tpd_err = groq.RateLimitError(
        "Limit 200000 (TPD). Please try again in 2h.",
        response=httpx.Response(429, request=dummy_req),
        body=None,
    )
    groq_create = AsyncMock(side_effect=[long_tpd_err])
    groq_sdk = cast(
        Any,
        SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=groq_create))),
    )
    primary = GroqClient(settings, limiter=groq_lim, sdk_client=groq_sdk)
    fallback = GeminiClient(settings, limiter=gem_lim)

    gem_ok = {
        "parsing_error": None,
        "parsed": NormalizedSkillBatch(items=[]),
        "raw": SimpleNamespace(
            usage_metadata={"input_tokens": 900, "output_tokens": 210, "total_tokens": 1110}
        ),
    }
    gem_ainvoke = AsyncMock(side_effect=[gem_ok])
    monkeypatch.setattr(
        fallback,
        "_build_chat_model",
        lambda **_kw: SimpleNamespace(
            with_structured_output=lambda *_a, **_k: SimpleNamespace(ainvoke=gem_ainvoke)
        ),
    )

    router = LLMRouter(settings, primary=primary, fallback=fallback)
    ctx = LLMCallContext(
        purpose="job_enrich",
        prompt_version="v1",
        privacy_ctx=LLMPrivacyContext(is_real_user_data=False, is_owner_dev=False),
        max_output_tokens=900,
        estimated_reasoning_tokens=500,
        rate_limit_max_wait_seconds=180.0,
    )
    res = await router.extract_structured(
        system_prompt="s", user_content="u", schema=NormalizedSkillBatch, ctx=ctx
    )
    assert res.provider == "gemini"
    assert res.model == settings.llm_fallback_model_fast
    assert groq_create.await_count == 1
    assert gem_ainvoke.await_count == 1
    assert await groq_store.inspect_day("groq") == (Decimal("0"), Decimal("0"))
    _, gem_spent = await gem_store.inspect_day("gemini")
    assert gem_spent == res.usage.estimated_cost_usd
