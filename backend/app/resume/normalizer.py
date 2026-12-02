"""Three-tier skill taxonomy normalizer with strict exact-only matching for short names."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from rapidfuzz import fuzz, process

from app.core.config import Settings
from app.db.models.profile import Skill
from app.llm.base import LLMCallContext, LLMError
from app.llm.prompts.skill_normalize_v1 import (
    PROMPT_VERSION as SKILL_NORM_PROMPT_VERSION,
)
from app.llm.prompts.skill_normalize_v1 import (
    SYSTEM_PROMPT as SKILL_NORM_SYSTEM_PROMPT,
)
from app.llm.prompts.skill_normalize_v1 import (
    build_skill_normalize_user_content,
)
from app.llm.router import LLMRouter
from app.schemas.profile import ExtractedSkill, NormalizedSkillBatch


def _clean_key(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip().lower())


def _compact_key(raw: str) -> str:
    return re.sub(r"[\s.\-_/]+", "", raw.strip().lower())


@dataclass(frozen=True)
class NormalizedSkillRecord:
    """Skill persistence DTO pairing raw extracted skill with optional canonical Skill match."""

    skill_id: UUID | None
    raw_name: str
    normalized_name: str | None
    category: str
    evidence: str
    source: str
    confidence: float
    match_tier: str  # "exact_alias" | "fuzzy" | "llm" | "unknown"


class SkillNormalizer:
    """Normalize ExtractedSkill names against canonical skills (len <= 3 uses exact/alias only)."""

    def __init__(
        self,
        taxonomy: Sequence[Skill],
        *,
        fuzzy_threshold: float = 90.0,
        short_skill_max_len: int = 3,
    ) -> None:
        self._skills = list(taxonomy)
        self._fuzzy_threshold = fuzzy_threshold
        self._short_max_len = short_skill_max_len
        self._by_canonical_lower: dict[str, Skill] = {}
        self._exact_lookup: dict[str, Skill] = {}
        self._compact_lookup: dict[str, Skill] = {}
        self._fuzzy_candidates: list[str] = []

        for item in self._skills:
            c_lower = _clean_key(item.canonical_name)
            self._by_canonical_lower[c_lower] = item
            self._exact_lookup[c_lower] = item
            if len(_clean_key(item.canonical_name)) > self._short_max_len:
                self._compact_lookup.setdefault(_compact_key(item.canonical_name), item)
                self._fuzzy_candidates.append(item.canonical_name)

            for alias in item.aliases:
                a_lower = _clean_key(alias)
                self._exact_lookup.setdefault(a_lower, item)
                if len(a_lower) > self._short_max_len:
                    self._compact_lookup.setdefault(_compact_key(alias), item)
                    self._fuzzy_candidates.append(alias)

    def match_deterministic(self, raw_name: str) -> tuple[Skill | None, str]:
        """Match a single skill name against taxonomy using exact/alias & fuzzy (>3 chars) rules."""
        return self._match_deterministic(raw_name)

    def normalize_deterministic(
        self,
        extracted: Sequence[ExtractedSkill],
    ) -> list[NormalizedSkillRecord]:
        """Normalize skills strictly deterministically without calling an LLM."""
        results: list[NormalizedSkillRecord] = []
        for skill in extracted:
            matched, tier = self.match_deterministic(skill.name)
            results.append(
                NormalizedSkillRecord(
                    skill_id=matched.id if matched is not None else None,
                    raw_name=skill.name.strip()[:128],
                    normalized_name=matched.canonical_name if matched is not None else None,
                    category=matched.category if matched is not None else skill.category,
                    evidence=skill.evidence,
                    source=skill.source,
                    confidence=skill.confidence,
                    match_tier=tier,
                )
            )
        return results

    def _match_deterministic(self, raw_name: str) -> tuple[Skill | None, str]:
        cleaned = _clean_key(raw_name)
        if not cleaned:
            return None, "unknown"

        exact = self._exact_lookup.get(cleaned)
        if exact is not None:
            return exact, "exact_alias"

        # Strict guard: short skill tokens (e.g. C, R, Go) NEVER use compact or fuzzy matching.
        if len(cleaned) <= self._short_max_len:
            return None, "unknown"

        compact = self._compact_lookup.get(_compact_key(cleaned))
        if compact is not None:
            return compact, "exact_alias"

        if not self._fuzzy_candidates:
            return None, "unknown"

        hit = process.extractOne(
            cleaned,
            [c.lower() for c in self._fuzzy_candidates],
            scorer=fuzz.WRatio,
            score_cutoff=self._fuzzy_threshold,
        )
        if hit is not None:
            matched_alias_lower = str(hit[0])
            resolved = self._exact_lookup.get(matched_alias_lower)
            if (
                resolved is not None
                and len(_clean_key(resolved.canonical_name)) > self._short_max_len
            ):
                return resolved, "fuzzy"

        return None, "unknown"

    async def normalize_skills(
        self,
        extracted: Sequence[ExtractedSkill],
        *,
        router: LLMRouter | None = None,
        settings: Settings | None = None,
        base_ctx: LLMCallContext | None = None,
    ) -> list[NormalizedSkillRecord]:
        """Normalize extracted skills across exact/alias, RapidFuzz (>3 chars), and LLM fallback."""
        unresolved_long: list[ExtractedSkill] = []
        interim: list[tuple[ExtractedSkill, Skill | None, str]] = []

        for skill in extracted:
            matched, tier = self._match_deterministic(skill.name)
            interim.append((skill, matched, tier))
            if matched is None and len(_clean_key(skill.name)) > self._short_max_len:
                unresolved_long.append(skill)

        llm_map: dict[str, Skill] = {}
        if unresolved_long and router is not None and settings is not None and base_ctx is not None:
            canonical_names = [s.canonical_name for s in self._skills]
            user_prompt = build_skill_normalize_user_content(
                [s.name for s in unresolved_long[:20]],
                canonical_names,
            )
            norm_ctx = LLMCallContext(
                purpose="skill_normalize",
                prompt_version=SKILL_NORM_PROMPT_VERSION,
                privacy_ctx=base_ctx.privacy_ctx,
                model_tier="fast",
                timeout_seconds=settings.llm_parse_timeout_seconds,
                max_output_tokens=600,
                estimated_reasoning_tokens=300,
            )
            try:
                res = await router.extract_structured(
                    system_prompt=SKILL_NORM_SYSTEM_PROMPT,
                    user_content=user_prompt,
                    schema=NormalizedSkillBatch,
                    ctx=norm_ctx,
                )
                for decision in res.data.items:
                    canon_key = _clean_key(decision.canonical_name)
                    if canon_key != "unknown" and canon_key in self._by_canonical_lower:
                        resolved_skill = self._by_canonical_lower[canon_key]
                        if len(_clean_key(resolved_skill.canonical_name)) > self._short_max_len:
                            llm_map[_clean_key(decision.raw_name)] = resolved_skill
            except LLMError:
                # Non-fatal: keep unknown skills cleanly with skill_id=None
                pass

        results: list[NormalizedSkillRecord] = []
        for skill, matched, tier in interim:
            final_match = matched
            final_tier = tier
            if final_match is None and len(_clean_key(skill.name)) > self._short_max_len:
                from_llm = llm_map.get(_clean_key(skill.name))
                if from_llm is not None:
                    final_match = from_llm
                    final_tier = "llm"

            results.append(
                NormalizedSkillRecord(
                    skill_id=final_match.id if final_match is not None else None,
                    raw_name=skill.name.strip()[:128],
                    normalized_name=final_match.canonical_name if final_match is not None else None,
                    category=final_match.category if final_match is not None else skill.category,
                    evidence=skill.evidence,
                    source=skill.source,
                    confidence=skill.confidence,
                    match_tier=final_tier,
                )
            )
        return results
