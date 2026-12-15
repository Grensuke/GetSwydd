"""Zero-PII Layer 3 semantic field matcher (Groq + ZDR primary, BGE-small local alternative)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from app.core.config import Settings
from app.core.errors import AppError, PrivacyGateError
from app.jobs.http import redact_sensitive_text
from app.llm.base import (
    LLMBudgetExceededError,
    LLMCallContext,
    LLMError,
)
from app.llm.local_embedder import LocalEmbeddingClient
from app.llm.privacy import LLMPrivacyContext
from app.llm.prompts.apply_field_match_v1 import (
    PROMPT_VERSION as APPLY_FIELD_MATCH_PROMPT_VERSION,
)
from app.llm.prompts.apply_field_match_v1 import (
    SYSTEM_PROMPT as APPLY_FIELD_MATCH_SYSTEM_PROMPT,
)
from app.llm.prompts.apply_field_match_v1 import (
    ApplyFieldMatchLLMOutput,
    build_apply_field_match_user_content,
)
from app.llm.rate_limit import (
    PostgresDailyBudgetStore,
    TokenBudgetReservation,
    estimate_tokens,
    llm_run_scope,
)
from app.llm.router import LLMRouter, build_default_clients
from app.schemas.apply_kit import ApplicationAnswersPublic
from app.schemas.apply_kit_extension import (
    ExtensionFieldInputType,
    SemanticFieldCandidate,
    SemanticFieldMatchResponse,
    SemanticFieldMatchSuggestion,
    SupportedSiteFamily,
)

APPLY_SEMANTIC_PURPOSE = "apply_semantic_match"
APPLY_SEMANTIC_POOL_KEY = "groq:apply_match"
_SCHEMA_CACHE_VERSION = "v1"
_MAX_CACHE_ENTRIES = 256

# Non-PII structural context for form-label classification only.
_FIELD_SCHEMA_PRIVACY_CTX = LLMPrivacyContext(
    is_real_user_data=True,
    is_owner_dev=False,
)

_DPDP_FORBIDDEN_FIELD_RE = re.compile(
    r"(?i)\b(?:"
    r"date\s+of\s+birth|d\.?o\.?b\.?|birth\s*date|"
    r"gender|sex\b|pronouns?|"
    r"religion|caste|sub\s*-?caste|reservation\s+category|"
    r"marital\s+status|nationality|citizenship|"
    r"aadhaar|aadhar|pan\s+number|pan\s+card|passport|voter\s+id|driving\s+licen[cs]e|"
    r"father'?s?\s+name|mother'?s?\s+name|parent'?s?\s+details?|guardian\s+name|"
    r"passport\s+photo|profile\s+photo|selfie|e\s*-?\s*signature|signature"
    r")\b"
)

_UNSTORED_PROMPT_RE = re.compile(
    r"(?i)\b(?:"
    r"current\s+(?:ctc|salary|compensation|pay)|"
    r"expected\s+(?:ctc|salary|compensation|pay)|"
    r"referrer(?:'s)?\s+(?:name|email|phone)|"
    r"supervisor(?:'s)?\s+(?:name|email|phone)|"
    r"manager(?:'s)?\s+(?:name|email|phone)|"
    r"emergency\s+contact|"
    r"previous\s+employer(?:'s)?\s+(?:address|phone)"
    r")\b"
)

_HIGH_RISK_LABEL_RE = re.compile(
    r"(?i)\b(?:"
    r"visa|sponsor(?:ship)?|work\s+authori[sz]ation|eligible\s+to\s+work|"
    r"relocat|willing\s+to\s+move|background\s+check|criminal|legal"
    r")\b"
)


@dataclass(frozen=True, slots=True)
class AllowlistedKeySpec:
    """Non-PII descriptor of one student-configured profile/Apply Kit answer key."""

    key: str
    label: str
    description: str
    allowed_input_types: frozenset[ExtensionFieldInputType]
    is_sensitive: bool
    is_high_risk: bool
    search_text: str


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=False))


def sanitize_untrusted_field_text(raw: str, *, max_len: int) -> str:
    """Strip control chars & XML-like tag breaks from external DOM field text."""
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", raw or "")
    cleaned = cleaned.replace("</", "[/").replace("<", "[")
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_len]


def build_allowlisted_key_catalog(
    *,
    answers: ApplicationAnswersPublic,
    has_full_name: bool,
    has_email: bool,
    has_education: bool,
    has_skills: bool,
) -> list[AllowlistedKeySpec]:
    """Build strict allowlist of configured non-PII key metadata (never values!)."""
    catalog: list[AllowlistedKeySpec] = []

    def _add(
        key: str,
        label: str,
        description: str,
        types: set[ExtensionFieldInputType],
        *,
        sensitive: bool = False,
        high_risk: bool = False,
        search_text: str | None = None,
    ) -> None:
        catalog.append(
            AllowlistedKeySpec(
                key=key,
                label=label,
                description=description,
                allowed_input_types=frozenset(types),
                is_sensitive=sensitive,
                is_high_risk=high_risk,
                search_text=search_text or f"{label}: {description}",
            )
        )

    if has_full_name:
        _add(
            "full_name",
            "Full name",
            "Candidate's full legal name",
            {"text", "unknown"},
        )
        _add("first_name", "First name", "Candidate's given/first name", {"text", "unknown"})
        _add("last_name", "Last name", "Candidate's surname/family name", {"text", "unknown"})
    if has_email:
        _add("email", "Email address", "Candidate email address", {"email", "text", "unknown"})
    if has_education:
        _add(
            "education_summary",
            "Education / degree",
            "Degree, branch, college/university, and graduation year",
            {"text", "textarea", "unknown"},
        )
    if has_skills:
        _add(
            "skills_summary",
            "Technical skills",
            "Comma-separated confirmed technical skills",
            {"text", "textarea", "unknown"},
            search_text=(
                "Technical skills, core tech stack, programming languages, frameworks, and tools"
            ),
        )

    if answers.phone:
        _add(
            "phone",
            "Phone number",
            "Mobile / contact phone number (sensitive)",
            {"tel", "text", "number", "unknown"},
            sensitive=True,
            high_risk=True,
        )
    if answers.mailing_address:
        _add(
            "mailing_address",
            "Mailing address",
            "Street or hostel mailing address (sensitive)",
            {"textarea", "text", "unknown"},
            sensitive=True,
            high_risk=True,
        )
    if answers.city:
        _add("city", "Current city", "Current city of residence", {"text", "unknown"})
    if answers.postal_code:
        _add(
            "postal_code",
            "Postal / PIN code",
            "Postal code / ZIP / PIN code",
            {"text", "number", "unknown"},
        )
    if answers.work_authorization or answers.work_authorization_note:
        wa_types: set[ExtensionFieldInputType] = {"select", "radio", "checkbox", "text", "unknown"}
        if not answers.work_authorization_note:
            wa_types.add("textarea")
        _add(
            "work_authorization",
            "Work authorization status",
            "Work authorization / visa sponsorship requirement",
            wa_types,
            high_risk=True,
        )
    if answers.work_authorization_note:
        _add(
            "work_authorization_note",
            "Work authorization details",
            "Explanation of work authorization or visa timeline",
            {"textarea", "text", "unknown"},
            high_risk=True,
            search_text=(
                "Detailed explanation, narrative, or timeline for work authorization "
                "or visa sponsorship"
            ),
        )
    if answers.notice_period_days is not None:
        _add(
            "notice_period_days",
            "Notice period (days)",
            "Notice period or days until available to join",
            {"number", "text", "select", "unknown"},
        )
    if answers.earliest_join_date is not None:
        _add(
            "earliest_join_date",
            "Earliest joining date",
            "Earliest date candidate can start",
            {"date", "text", "unknown"},
        )
    if answers.willing_to_relocate is not None:
        _add(
            "willing_to_relocate",
            "Willingness to relocate",
            "Whether candidate is open to relocating to office city",
            {"select", "radio", "checkbox", "text", "unknown"},
            high_risk=True,
        )
    if answers.cgpa_scale_10 is not None:
        _add(
            "cgpa_scale_10",
            "CGPA (/10)",
            "Academic cumulative GPA on a 10-point scale",
            {"number", "text", "unknown"},
        )
    if answers.linkedin_url:
        _add(
            "linkedin_url",
            "LinkedIn profile URL",
            "Link to candidate's LinkedIn profile",
            {"url", "text", "unknown"},
        )
    if answers.github_url:
        _add(
            "github_url",
            "GitHub profile URL",
            "Link to candidate's GitHub or code repository profile",
            {"url", "text", "unknown"},
        )
    if answers.portfolio_url:
        _add(
            "portfolio_url",
            "Portfolio / personal website URL",
            "Link to candidate's personal site, portfolio, or project showcase",
            {"url", "text", "unknown"},
        )

    for qa in answers.custom_answers:
        safe_q = sanitize_untrusted_field_text(qa.question_label, max_len=200)
        if not safe_q:
            continue
        _add(
            f"custom_qa:{qa.id}",
            f"Custom Q&A: {safe_q}",
            f"Student's pre-saved reusable answer for prompt: {safe_q}",
            {"textarea", "text", "unknown"},
            sensitive=True,
            high_risk=True,
            search_text=safe_q,
        )
    return catalog


def classify_field_policy(candidate: SemanticFieldCandidate) -> SemanticFieldMatchSuggestion | None:
    """Block unsupported/DPDP-forbidden/file fields deterministically before calling any LLM."""
    if candidate.input_type == "file":
        return SemanticFieldMatchSuggestion(
            field_id=candidate.field_id,
            suggested_key=None,
            status="manual_only",
            match_source="policy_guard",
            confidence=1.0,
            explanation="File upload inputs (resume/CV) must be attached manually on the page.",
            requires_review=True,
            is_sensitive=False,
            is_high_risk=True,
        )

    combined = f"{candidate.label} {candidate.surrounding_question_text} {candidate.placeholder}"
    if _DPDP_FORBIDDEN_FIELD_RE.search(combined):
        return SemanticFieldMatchSuggestion(
            field_id=candidate.field_id,
            suggested_key=None,
            status="manual_only",
            match_source="policy_guard",
            confidence=1.0,
            explanation=(
                "Protected personal/government attribute prompt is excluded from Apply Kit "
                "autofill and remains manual."
            ),
            requires_review=True,
            is_sensitive=False,
            is_high_risk=True,
        )

    if _UNSTORED_PROMPT_RE.search(combined):
        return SemanticFieldMatchSuggestion(
            field_id=candidate.field_id,
            suggested_key=None,
            status="manual_only",
            match_source="policy_guard",
            confidence=1.0,
            explanation=(
                "Field requests third-party or compensation details not stored in Apply Kit; "
                "complete manually."
            ),
            requires_review=True,
            is_sensitive=False,
            is_high_risk=True,
        )
    return None


def _is_high_risk_or_sensitive(
    spec: AllowlistedKeySpec, candidate: SemanticFieldCandidate
) -> tuple[bool, bool]:
    combined = f"{candidate.label} {candidate.surrounding_question_text}"
    is_sensitive = spec.is_sensitive
    is_high_risk = (
        spec.is_high_risk
        or spec.is_sensitive
        or spec.key.startswith("custom_qa:")
        or candidate.input_type in {"textarea", "select", "radio", "checkbox"}
        or bool(_HIGH_RISK_LABEL_RE.search(combined))
    )
    return is_sensitive, is_high_risk


class _SemanticMatchCache:
    def __init__(self, max_entries: int = _MAX_CACHE_ENTRIES) -> None:
        self._max_entries = max_entries
        self._items: OrderedDict[str, list[SemanticFieldMatchSuggestion]] = OrderedDict()

    def get(self, key: str) -> list[SemanticFieldMatchSuggestion] | None:
        val = self._items.get(key)
        if val is None:
            return None
        self._items.move_to_end(key)
        return [item.model_copy(deep=True) for item in val]

    def set(self, key: str, value: list[SemanticFieldMatchSuggestion]) -> None:
        self._items[key] = [item.model_copy(deep=True) for item in value]
        self._items.move_to_end(key)
        while len(self._items) > self._max_entries:
            self._items.popitem(last=False)


_SHARED_SEMANTIC_CACHE = _SemanticMatchCache()


def clear_semantic_match_cache() -> None:
    """Clear in-memory semantic classification cache (used cleanly between isolated tests)."""
    _SHARED_SEMANTIC_CACHE._items.clear()


class ApplySemanticMatcher:
    """Coordinates zero-PII AI/local field classification with shared Postgres budget guards."""

    def __init__(
        self,
        *,
        settings: Settings,
        budget_store: PostgresDailyBudgetStore | None = None,
        router_override: LLMRouter | None = None,
        local_embedder_override: LocalEmbeddingClient | None = None,
        profile_repo: Any | None = None,
    ) -> None:
        self.settings = settings
        self.budget_store = budget_store or PostgresDailyBudgetStore()
        self._router_override = router_override
        self._local_embedder_override = local_embedder_override
        self._profile_repo = profile_repo

    def _build_groq_only_router(self) -> LLMRouter:
        if self._router_override is not None:
            return self._router_override
        primary, _ = build_default_clients(self.settings)
        # Never permit fallback to Gemini when primary fails (GEMINI_TIER=free privacy guard).
        return LLMRouter(
            self.settings,
            primary=primary,
            fallback=None,
            disable_fallback=True,
            profile_repo=self._profile_repo,
        )

    def _get_local_embedder(self) -> LocalEmbeddingClient:
        if self._local_embedder_override is not None:
            return self._local_embedder_override
        return LocalEmbeddingClient(self.settings)

    async def match_fields(
        self,
        *,
        site_family: SupportedSiteFamily,
        fields: Sequence[SemanticFieldCandidate],
        catalog: Sequence[AllowlistedKeySpec],
        use_cache: bool = True,
    ) -> SemanticFieldMatchResponse:
        """Classify residual unmatched form fields without sending user PII to any model."""
        catalog_by_key = {spec.key: spec for spec in catalog}
        guarded_out: dict[str, SemanticFieldMatchSuggestion] = {}
        escalated: list[SemanticFieldCandidate] = []

        for candidate in fields:
            guarded = classify_field_policy(candidate)
            if guarded is not None:
                guarded_out[candidate.field_id] = guarded
            else:
                escalated.append(candidate)

        if not escalated:
            return SemanticFieldMatchResponse(
                site_family=site_family,
                provider_used="policy_guard",
                cached=False,
                suggestions=[guarded_out[f.field_id] for f in fields],
            )

        provider = self.settings.apply_semantic_match_provider
        if provider == "disabled" or not catalog:
            for cand in escalated:
                guarded_out[cand.field_id] = SemanticFieldMatchSuggestion(
                    field_id=cand.field_id,
                    suggested_key=None,
                    status="manual_only",
                    match_source="none",
                    confidence=0.0,
                    explanation=(
                        "AI field matching is disabled or no Apply Kit keys are configured."
                    ),
                    requires_review=True,
                    is_sensitive=False,
                    is_high_risk=False,
                )
            return SemanticFieldMatchResponse(
                site_family=site_family,
                provider_used="disabled",
                cached=False,
                degraded_reason=(
                    "Semantic matching disabled; fill remaining fields manually."
                    if provider == "disabled"
                    else None
                ),
                suggestions=[guarded_out[f.field_id] for f in fields],
            )

        sanitized_fields = [
            {
                "field_id": c.field_id,
                "label": sanitize_untrusted_field_text(c.label, max_len=250),
                "surrounding_question_text": sanitize_untrusted_field_text(
                    c.surrounding_question_text, max_len=400
                ),
                "placeholder": sanitize_untrusted_field_text(c.placeholder, max_len=160),
                "input_type": c.input_type,
                "tag_name": c.tag_name,
                "options": [
                    sanitize_untrusted_field_text(opt, max_len=80) for opt in c.options[:15]
                ],
                "required": c.required,
            }
            for c in escalated
        ]
        catalog_prompt_items = [
            {
                "key": spec.key,
                "label": spec.label,
                "description": spec.description,
                "input_types": sorted(spec.allowed_input_types),
                "sensitive": spec.is_sensitive,
            }
            for spec in catalog
        ]

        cache_payload = {
            "v": _SCHEMA_CACHE_VERSION,
            "provider": provider,
            "site": site_family,
            "fields": sanitized_fields,
            "catalog": [(s["key"], s["label"]) for s in catalog_prompt_items],
        }
        cache_key = hashlib.sha256(
            json.dumps(cache_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()

        if use_cache:
            cached_suggestions = _SHARED_SEMANTIC_CACHE.get(cache_key)
            if cached_suggestions is not None:
                by_id = {s.field_id: s for s in cached_suggestions}
                return SemanticFieldMatchResponse(
                    site_family=site_family,
                    provider_used=provider,
                    cached=True,
                    suggestions=[guarded_out.get(f.field_id) or by_id[f.field_id] for f in fields],
                )

        ai_suggestions: list[SemanticFieldMatchSuggestion]
        provider_used: str = provider
        degraded_reason: str | None = None

        if provider == "local":
            ai_suggestions = await self._run_local_bge_match(
                escalated=escalated,
                sanitized_fields=sanitized_fields,
                catalog=catalog,
                catalog_by_key=catalog_by_key,
            )
            provider_used = "local_bge"
        else:
            ai_suggestions, provider_used, degraded_reason = await self._run_groq_match(
                site_family=site_family,
                escalated=escalated,
                sanitized_fields=sanitized_fields,
                catalog_prompt_items=catalog_prompt_items,
                catalog_by_key=catalog_by_key,
            )

        if use_cache and degraded_reason is None:
            _SHARED_SEMANTIC_CACHE.set(cache_key, ai_suggestions)

        by_id = {s.field_id: s for s in ai_suggestions}
        return SemanticFieldMatchResponse(
            site_family=site_family,
            provider_used=provider_used,
            cached=False,
            degraded_reason=degraded_reason,
            suggestions=[guarded_out.get(f.field_id) or by_id[f.field_id] for f in fields],
        )

    def _validate_and_wrap_match(
        self,
        *,
        candidate: SemanticFieldCandidate,
        raw_key: str | None,
        confidence: float,
        explanation: str,
        match_source: Literal["ai_semantic", "local_bge"],
        catalog_by_key: dict[str, AllowlistedKeySpec],
    ) -> SemanticFieldMatchSuggestion:
        if not raw_key or raw_key == "UNMATCHED":
            return SemanticFieldMatchSuggestion(
                field_id=candidate.field_id,
                suggested_key=None,
                status="unmatched",
                match_source=match_source,
                confidence=round(min(max(confidence, 0.0), 1.0), 3),
                explanation=explanation or "No matching Apply Kit key found.",
                requires_review=True,
            )

        spec = catalog_by_key.get(raw_key)
        if spec is None:
            return SemanticFieldMatchSuggestion(
                field_id=candidate.field_id,
                suggested_key=None,
                status="unmatched",
                match_source="policy_guard",
                confidence=0.0,
                explanation="Suggested key was not in your allowlisted Apply Kit catalog.",
                requires_review=True,
            )

        if candidate.input_type not in spec.allowed_input_types:
            return SemanticFieldMatchSuggestion(
                field_id=candidate.field_id,
                suggested_key=None,
                status="unmatched",
                match_source="policy_guard",
                confidence=0.0,
                explanation=(
                    f"Blocked {spec.label} because input type '{candidate.input_type}' "
                    "is incompatible."
                ),
                requires_review=True,
                is_sensitive=spec.is_sensitive,
                is_high_risk=True,
            )

        conf_clamped = round(min(max(confidence, 0.0), 1.0), 3)
        if conf_clamped < self.settings.apply_semantic_min_confidence:
            return SemanticFieldMatchSuggestion(
                field_id=candidate.field_id,
                suggested_key=None,
                status="unmatched",
                match_source=match_source,
                confidence=conf_clamped,
                explanation=f"Low confidence ({conf_clamped:.2f}); fill manually.",
                requires_review=True,
            )

        is_sens, is_hr = _is_high_risk_or_sensitive(spec, candidate)
        return SemanticFieldMatchSuggestion(
            field_id=candidate.field_id,
            suggested_key=spec.key,
            status="matched",
            match_source=match_source,
            confidence=conf_clamped,
            explanation=explanation,
            # Mandatory student approval on EVERY AI/local suggestion.
            requires_review=True,
            is_sensitive=is_sens,
            is_high_risk=is_hr,
        )

    async def _run_local_bge_match(
        self,
        *,
        escalated: Sequence[SemanticFieldCandidate],
        sanitized_fields: Sequence[dict[str, Any]],
        catalog: Sequence[AllowlistedKeySpec],
        catalog_by_key: dict[str, AllowlistedKeySpec],
    ) -> list[SemanticFieldMatchSuggestion]:
        embedder = self._get_local_embedder()
        field_texts = [
            f"{sf['label']} {sf['surrounding_question_text']} {sf['placeholder']}".strip()
            for sf in sanitized_fields
        ]
        key_texts = [spec.search_text for spec in catalog]
        ctx = LLMCallContext(
            purpose=APPLY_SEMANTIC_PURPOSE,
            prompt_version="local_bge_v1",
            privacy_ctx=_FIELD_SCHEMA_PRIVACY_CTX,
            model_tier="fast",
        )
        embed_res = await embedder.embed(
            texts=[*field_texts, *key_texts],
            ctx=ctx,
            task_type="RETRIEVAL_DOCUMENT",
        )
        all_vecs = embed_res.vectors
        f_vecs = all_vecs[: len(field_texts)]
        k_vecs = all_vecs[len(field_texts) :]

        results: list[SemanticFieldMatchSuggestion] = []
        for cand, f_vec in zip(escalated, f_vecs, strict=True):
            scored: list[tuple[float, AllowlistedKeySpec]] = []
            for spec, k_vec in zip(catalog, k_vecs, strict=True):
                if cand.input_type not in spec.allowed_input_types:
                    continue
                scored.append((_dot(f_vec, k_vec), spec))
            scored.sort(key=lambda pair: pair[0], reverse=True)
            if not scored or scored[0][0] < max(0.58, self.settings.apply_semantic_min_confidence):
                results.append(
                    self._validate_and_wrap_match(
                        candidate=cand,
                        raw_key=None,
                        confidence=max(0.0, scored[0][0]) if scored else 0.0,
                        explanation="No high-confidence local semantic match; fill manually.",
                        match_source="local_bge",
                        catalog_by_key=catalog_by_key,
                    )
                )
                continue
            best_sim, best_spec = scored[0]
            margin = best_sim - scored[1][0] if len(scored) > 1 else 1.0
            if best_sim < 0.72 and margin < 0.025:
                results.append(
                    self._validate_and_wrap_match(
                        candidate=cand,
                        raw_key=None,
                        confidence=best_sim,
                        explanation="Ambiguous local semantic match; fill manually.",
                        match_source="local_bge",
                        catalog_by_key=catalog_by_key,
                    )
                )
                continue
            results.append(
                self._validate_and_wrap_match(
                    candidate=cand,
                    raw_key=best_spec.key,
                    confidence=best_sim,
                    explanation=(
                        f"Local BGE similarity ({best_sim:.2f}) matched '{best_spec.label}'."
                    ),
                    match_source="local_bge",
                    catalog_by_key=catalog_by_key,
                )
            )
        return results

    async def _run_groq_match(
        self,
        *,
        site_family: SupportedSiteFamily,
        escalated: Sequence[SemanticFieldCandidate],
        sanitized_fields: Sequence[dict[str, Any]],
        catalog_prompt_items: Sequence[dict[str, Any]],
        catalog_by_key: dict[str, AllowlistedKeySpec],
    ) -> tuple[list[SemanticFieldMatchSuggestion], str, str | None]:
        pool_resv: TokenBudgetReservation | None = None
        global_resv: TokenBudgetReservation | None = None
        actual_tokens = 0
        settled = False

        try:
            # Strictly refuse Gemini when tier=free (zero fallback allowed).
            if (
                self._router_override is None
                and self.settings.llm_primary_provider == "gemini"
                and self.settings.gemini_tier == "free"
            ):
                raise PrivacyGateError(
                    "Gemini free tier cannot be used for real-user form matching."
                )

            user_content = build_apply_field_match_user_content(
                site_family=site_family,
                allowlisted_catalog=catalog_prompt_items,
                fields_payload=sanitized_fields,
            )
            est_tokens = (
                estimate_tokens(
                    APPLY_FIELD_MATCH_SYSTEM_PROMPT + user_content,
                    chars_per_token=self.settings.llm_chars_per_token_estimate,
                )
                + 500
            )

            pool_resv = await self.budget_store.reserve_tokens(
                pool_key=APPLY_SEMANTIC_POOL_KEY,
                estimated_tokens=est_tokens,
                daily_token_cap=self.settings.apply_semantic_daily_llm_tokens,
            )
            global_resv = await self.budget_store.reserve_tokens(
                pool_key=self.settings.llm_primary_provider,
                estimated_tokens=est_tokens,
                daily_token_cap=self.settings.groq_tpd_limit,
            )

            router = self._build_groq_only_router()
            ctx = LLMCallContext(
                purpose=APPLY_SEMANTIC_PURPOSE,
                prompt_version=APPLY_FIELD_MATCH_PROMPT_VERSION,
                privacy_ctx=_FIELD_SCHEMA_PRIVACY_CTX,
                model_tier="fast",
                timeout_seconds=min(20.0, self.settings.job_enrich_timeout_seconds),
                max_output_tokens=500,
                estimated_reasoning_tokens=300,
            )
            async with llm_run_scope(
                groq_limit=self.settings.groq_max_calls_per_run,
                gemini_limit=self.settings.gemini_max_calls_per_run,
            ):
                res = await router.extract_structured(
                    system_prompt=APPLY_FIELD_MATCH_SYSTEM_PROMPT,
                    user_content=user_content,
                    schema=ApplyFieldMatchLLMOutput,
                    ctx=ctx,
                )
            actual_tokens = max(0, res.usage.input_tokens + res.usage.output_tokens)
            await self.budget_store.settle_tokens(pool_resv, actual_tokens=actual_tokens)
            await self.budget_store.settle_tokens(global_resv, actual_tokens=actual_tokens)
            settled = True

            by_fid = {item.field_id: item for item in res.data.mappings}
            out: list[SemanticFieldMatchSuggestion] = []
            for cand in escalated:
                item = by_fid.get(cand.field_id)
                if item is None:
                    out.append(
                        SemanticFieldMatchSuggestion(
                            field_id=cand.field_id,
                            suggested_key=None,
                            status="unmatched",
                            match_source="ai_semantic",
                            confidence=0.0,
                            explanation="AI classifier left this field unmatched; fill manually.",
                            requires_review=True,
                        )
                    )
                else:
                    out.append(
                        self._validate_and_wrap_match(
                            candidate=cand,
                            raw_key=item.suggested_key,
                            confidence=item.confidence,
                            explanation=sanitize_untrusted_field_text(
                                item.explanation, max_len=240
                            ),
                            match_source="ai_semantic",
                            catalog_by_key=catalog_by_key,
                        )
                    )
            return out, res.provider, None
        except (LLMBudgetExceededError, LLMError, TimeoutError, ValueError, AppError) as exc:
            msg = str(exc)
            _ = redact_sensitive_text(msg, ())
            if isinstance(exc, LLMBudgetExceededError):
                reason = "Daily AI semantic matching budget reached; remaining fields stay manual."
            elif isinstance(exc, PrivacyGateError):
                reason = (
                    "AI provider blocked by privacy configuration; remaining fields stay manual."
                )
            else:
                reason = (
                    "AI semantic matcher is temporarily unavailable; fill remaining fields "
                    "manually."
                )
            fallback_out = [
                SemanticFieldMatchSuggestion(
                    field_id=c.field_id,
                    suggested_key=None,
                    status="manual_only",
                    match_source="none",
                    confidence=0.0,
                    explanation=reason,
                    requires_review=True,
                )
                for c in escalated
            ]
            return fallback_out, "degraded_manual", reason
        finally:
            if not settled:
                if pool_resv is not None:
                    with contextlib.suppress(AppError):
                        await self.budget_store.release_tokens(pool_resv)
                if global_resv is not None:
                    with contextlib.suppress(AppError):
                        await self.budget_store.release_tokens(global_resv)
