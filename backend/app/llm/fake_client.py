"""Deterministic offline FakeLLMClient for unit, integration, and Playwright CI tests."""

import hashlib
import re
from collections.abc import Sequence
from decimal import Decimal
from typing import cast

from app.core.config import Settings
from app.llm.base import (
    EmbeddingResult,
    LLMCallContext,
    LLMResult,
    LLMUsage,
    MultimodalTextResult,
    TModel,
)
from app.llm.gemini_client import l2_normalize_vector
from app.schemas.profile import (
    ContactLinkEntry,
    Education,
    Experience,
    ExtractedSkill,
    LLMContactInfo,
    LLMResumeProfile,
    NormalizedSkillBatch,
    NormalizedSkillDecision,
    Project,
    SkillCategory,
)

_COMMON_SKILL_MAP: list[tuple[str, SkillCategory]] = [
    ("python", "language"),
    ("fastapi", "framework"),
    ("postgresql", "database"),
    ("postgres", "database"),
    ("mysql", "database"),
    ("mongodb", "database"),
    ("docker", "tool"),
    ("kubernetes", "tool"),
    ("k8s", "tool"),
    ("terraform", "tool"),
    ("redis", "database"),
    ("next.js", "framework"),
    ("nextjs", "framework"),
    ("typescript", "language"),
    ("javascript", "language"),
    ("react", "framework"),
    ("reactjs", "framework"),
    ("node.js", "framework"),
    ("nodejs", "framework"),
    ("django", "framework"),
    ("spring boot", "framework"),
    ("flutter", "framework"),
    ("tailwind css", "framework"),
    ("playwright", "framework"),
    ("pandas", "framework"),
    ("pytorch", "framework"),
    ("scikit-learn", "framework"),
    ("prisma", "tool"),
    ("firebase", "database"),
    ("aws", "cloud"),
    ("linux", "tool"),
    ("excel", "tool"),
    ("power bi", "tool"),
    ("figma", "tool"),
    ("sql", "language"),
    ("java", "language"),
    ("c++", "language"),
    ("dart", "language"),
    ("rust", "language"),
    ("go", "language"),
    ("c", "language"),
    ("r", "language"),
    ("verilog", "language"),
    ("git", "tool"),
    ("graphql", "concept"),
    ("kafka", "tool"),
    ("rest apis", "concept"),
    ("ci/cd", "concept"),
    ("agile", "concept"),
    ("embedded systems", "concept"),
    ("communication", "soft_skill"),
]


class FakeLLMClient:
    """Offline deterministic LLM client extracting grounded fields from untrusted resume text."""

    provider_name = "fake"

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @staticmethod
    def _extract_untrusted_text(user_content: str) -> str:
        match = re.search(
            r"<UNTRUSTED_RESUME_TEXT>\s*(.*?)\s*</UNTRUSTED_RESUME_TEXT>",
            user_content,
            flags=re.DOTALL,
        )
        return match.group(1) if match else user_content

    @staticmethod
    def _extract_links(user_content: str) -> list[ContactLinkEntry]:
        match = re.search(
            r"<EXTRACTED_LINKS>\s*(.*?)\s*</EXTRACTED_LINKS>",
            user_content,
            flags=re.DOTALL,
        )
        if not match:
            return []
        entries: list[ContactLinkEntry] = []
        for line in match.group(1).splitlines():
            m = re.match(r"-\s*label=(.*?)\s*\|\s*url=(https?://\S+)", line.strip())
            if m:
                entries.append(
                    ContactLinkEntry(label=m.group(1).strip(), url=m.group(2).strip())
                )
        return entries

    def _fake_parse_resume(self, user_content: str) -> LLMResumeProfile:
        raw_text = self._extract_untrusted_text(user_content)
        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        full_name = lines[0].split("|")[0].strip()[:80] if lines else None
        email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_text)
        phone_val: str | None = None
        for phone_cand in re.finditer(r"\+?\d[\d\s\-]{8,14}\d", raw_text):
            raw_cand = phone_cand.group(0).strip()
            if re.match(
                r"^(?:\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{4}[-/.]\d{1,2}[-/.]\d{1,2})$",
                raw_cand,
            ):
                continue
            prefix_ctx = raw_text[max(0, phone_cand.start() - 24) : phone_cand.start()].lower()
            if any(k in prefix_ctx for k in ("aadhaar", "vid", "dob", "birth", "passport", "pan")):
                continue
            digits_only = re.sub(r"\D", "", raw_cand)
            if (
                len(digits_only) == 12
                and not raw_cand.startswith("+")
                and not digits_only.startswith("91")
            ):
                continue
            phone_val = raw_cand
            break
        links = self._extract_links(user_content)
        contact_links = [
            entry
            for entry in links
            if any(
                k in entry.label.lower() or k in entry.url.lower()
                for k in ("linkedin", "site", "dev")
            )
        ]
        project_links = [
            entry.url
            for entry in links
            if any(k in entry.url.lower() for k in ("github.com", "vercel.app", "demo"))
        ]

        education: list[Education] = []
        for line in lines:
            if any(tok in line.lower() for tok in ("university", "institute", "college", "b.tech")):
                education.append(Education(institution=line[:120], degree="B.Tech"))
                break

        experience: list[Experience] = []
        for line in lines:
            if "intern" in line.lower():
                experience.append(
                    Experience(
                        company="KaveriPay" if "KaveriPay" in line else "Tech Corp",
                        role=line[:100],
                        start="2025-05",
                        end="2025-07",
                        summary=[line[:160]],
                        skills_used=[],
                    )
                )
                break

        projects: list[Project] = []
        if any("portal" in line.lower() or "reconciler" in line.lower() for line in lines):
            projects.append(
                Project(
                    name="Portfolio Engineering Project",
                    description="Built software engineering project described in resume.",
                    tech=[],
                    links=project_links[:2],
                )
            )

        skills: list[ExtractedSkill] = []
        seen_names: set[str] = set()
        for line in lines:
            lower_line = line.lower()
            if any(
                skip in lower_line
                for skip in (
                    "interested in learning",
                    "want to learn",
                    "no experience",
                    "teammate built",
                )
            ):
                continue
            for kw, cat in _COMMON_SKILL_MAP:
                if kw in seen_names:
                    continue
                if re.search(rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])", lower_line):
                    seen_names.add(kw)
                    snippet = line[:195]
                    skills.append(
                        ExtractedSkill(
                            name=kw,
                            category=cat,
                            evidence=snippet,
                            source="explicit",
                            confidence=0.92,
                        )
                    )

        return LLMResumeProfile(
            contact=LLMContactInfo(
                full_name=full_name,
                email=email_m.group(0) if email_m else None,
                phone=phone_val,
                location="Bengaluru, India" if "Bengaluru" in raw_text else None,
                links=contact_links,
            ),
            summary="Computer Science candidate skilled in backend and web systems.",
            education=education,
            experience=experience,
            projects=projects,
            skills=skills,
            inferred_seniority="student",
            target_roles_suggested=["Backend Engineer Intern", "Software Engineer"],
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
        """Return deterministic schema output from FakeLLMClient."""
        del system_prompt, model_override
        if schema is LLMResumeProfile:
            parsed = cast(TModel, self._fake_parse_resume(user_content))
        elif schema is NormalizedSkillBatch:
            parsed = cast(
                TModel,
                NormalizedSkillBatch(
                    items=[NormalizedSkillDecision(raw_name="unknown", canonical_name="unknown")]
                ),
            )
        else:
            parsed = schema.model_validate({})
        return LLMResult(
            data=parsed,
            provider=self.provider_name,
            model="fake-structured-v1",
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(
                input_tokens=max(10, len(user_content) // 4),
                output_tokens=120,
                latency_ms=5,
                estimated_cost_usd=Decimal("0"),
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
        """Execute deterministic judge mock."""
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
        """Produce deterministic unit-norm 1536-dim vectors keyed by SHA-256 of text."""
        del ctx, task_type
        vectors: list[list[float]] = []
        dim = self._settings.embedding_dim
        for txt in texts:
            digest = hashlib.sha256(txt.encode("utf-8")).digest()
            raw = [((digest[i % len(digest)] / 255.0) - 0.5) for i in range(dim)]
            vectors.append(l2_normalize_vector(raw))
        return EmbeddingResult(
            vectors=vectors,
            provider=self.provider_name,
            model="fake-embedding-v1",
            dimension=dim,
            usage=LLMUsage(input_tokens=sum(len(t) // 4 for t in texts), latency_ms=2),
        )

    async def extract_multimodal(
        self,
        *,
        system_prompt: str,
        pdf_bytes: bytes,
        ctx: LLMCallContext,
    ) -> MultimodalTextResult:
        """Return deterministic mock transcription for synthetic scanned PDFs."""
        del system_prompt, pdf_bytes
        return MultimodalTextResult(
            text="Aarav Sharma B.Tech Computer Science student skilled in Python and FastAPI.",
            provider=self.provider_name,
            model="fake-multimodal-v1",
            prompt_version=ctx.prompt_version,
            usage=LLMUsage(input_tokens=200, output_tokens=40, latency_ms=5),
        )
