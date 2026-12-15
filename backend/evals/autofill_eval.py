"""P2-M5 Autofill field-matching evaluation harness across 34 local HTML fixtures.

Measures Deterministic-Only Baseline (Layer 1 + Layer 2) SEPARATELY from
Full Hybrid (Layer 1 + Layer 2 + Layer 3 Semantic Matcher) across:
- Precision / Recall / F1 (target >= 95% overall F1 on Full Hybrid)
- Wrong-type spills (target 0)
- Sensitive PII spills / forbidden DPDP prompts / unstored traps (target 0)
- Invented answers (target 0)
- Mandatory human-review enforcement on AI/sensitive/high-risk fields (target 100%)

Run:
    python -m evals.autofill_eval --mode fake
    python -m evals.autofill_eval --mode local
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Literal, cast

from app.apply_kit.semantic_matcher import (
    ApplySemanticMatcher,
    build_allowlisted_key_catalog,
    classify_field_policy,
)
from app.core.config import Settings
from app.core.loop import selector_loop_factory
from app.llm.fake_client import FakeLLMClient
from app.llm.local_embedder import LocalEmbeddingClient
from app.llm.rate_limit import TokenBudgetReservation
from app.llm.router import LLMRouter
from app.schemas.apply_kit import ApplicationAnswersPublic, CustomAnswerItem
from app.schemas.apply_kit_extension import (
    ExtensionFieldInputType,
    SemanticFieldCandidate,
    SupportedSiteFamily,
)

EvalMode = Literal["fake", "local"]

_FIXTURES_DIR = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "autofill_forms"

_ALLOWED_TYPES: dict[str, set[str]] = {
    "full_name": {"text", "unknown"},
    "first_name": {"text", "unknown"},
    "last_name": {"text", "unknown"},
    "email": {"email", "text", "unknown"},
    "phone": {"tel", "text", "number", "unknown"},
    "mailing_address": {"textarea", "text", "unknown"},
    "city": {"text", "unknown"},
    "postal_code": {"text", "number", "unknown"},
    "education_summary": {"textarea", "text", "unknown"},
    "skills_summary": {"textarea", "text", "unknown"},
    "linkedin_url": {"url", "text", "unknown"},
    "github_url": {"url", "text", "unknown"},
    "portfolio_url": {"url", "text", "unknown"},
    "cgpa_scale_10": {"number", "text", "unknown"},
    "notice_period_days": {"number", "text", "select", "unknown"},
    "earliest_join_date": {"date", "text", "unknown"},
    "willing_to_relocate": {"select", "radio", "checkbox", "text", "unknown"},
    "work_authorization": {"select", "radio", "checkbox", "text", "unknown"},
    "work_authorization_note": {"textarea", "text", "unknown"},
}

_HIGH_RISK_KEYS = {
    "work_authorization",
    "work_authorization_note",
    "willing_to_relocate",
}
_SENSITIVE_KEYS = {"phone", "mailing_address"}

_CANARY_PII_VALUES = [
    "9876543210",
    "+919876543210",
    "42 Indiranagar Hostel Block B",
    "hero.student@iitb.ac.in",
    "Hero Sharma",
    "8.92",
    "CustomSecretMotivate123",
    "CustomSecretProject456",
]


@dataclass(slots=True)
class ParsedControl:
    """Extracted form field from local HTML fixture mirroring form-dom.ts."""

    field_id: str
    tag_name: Literal["input", "textarea", "select", "unknown"]
    input_type: ExtensionFieldInputType
    name: str
    dom_id: str
    autocomplete: str
    label: str
    surrounding_question_text: str
    placeholder: str
    options: list[str]
    required: bool


class _FormFixtureParser(HTMLParser):
    """Lightweight HTML5 form fixture extractor mirroring detectFormFieldsSelfContained."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.labels_by_for: dict[str, str] = {}
        self.controls: list[dict[str, Any]] = []
        self._stack: list[tuple[str, dict[str, str]]] = []
        self._current_label_for: str | None = None
        self._current_label_buf: list[str] = []
        self._current_option_buf: list[str] = []
        self._in_select: dict[str, Any] | None = None
        self._in_option = False
        self._aria_hidden_depth = 0
        self._block_text_stack: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        t = tag.lower()
        self._stack.append((t, attr_map))
        if attr_map.get("aria-hidden") == "true":
            self._aria_hidden_depth += 1

        if t in {"div", "fieldset", "section"}:
            self._block_text_stack.append([])

        if t == "label":
            self._current_label_for = attr_map.get("for") or None
            self._current_label_buf = []
        elif t in {"input", "textarea", "select"}:
            if self._aria_hidden_depth > 0:
                return
            if "disabled" in attr_map or "readonly" in attr_map:
                return
            raw_type = attr_map.get("type", "text").lower() if t == "input" else t
            if t == "input" and raw_type in {"hidden", "submit", "button", "reset", "image"}:
                return
            allowed_input_literals: set[str] = {
                "text",
                "email",
                "tel",
                "url",
                "number",
                "date",
                "textarea",
                "select",
                "radio",
                "checkbox",
                "file",
            }
            normalized_type: ExtensionFieldInputType = (
                cast(ExtensionFieldInputType, raw_type)
                if raw_type in allowed_input_literals
                else "unknown"
            )
            dom_id = attr_map.get("id", "")
            field_id = dom_id or attr_map.get("name", f"ctrl_{len(self.controls)}")
            surrounding = (
                " ".join(" ".join(chunk) for chunk in self._block_text_stack)
                if self._block_text_stack
                else ""
            )
            item: dict[str, Any] = {
                "field_id": field_id,
                "tag_name": t,
                "input_type": normalized_type,
                "name": attr_map.get("name", ""),
                "dom_id": dom_id,
                "autocomplete": attr_map.get("autocomplete", ""),
                "placeholder": attr_map.get("placeholder", ""),
                "options": [],
                "required": "required" in attr_map,
                "surrounding_question_text": " ".join(surrounding.split())[:400],
            }
            self.controls.append(item)
            if t == "select":
                self._in_select = item
        elif t == "option" and self._in_select is not None:
            self._in_option = True
            self._current_option_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t == "label":
            text = " ".join("".join(self._current_label_buf).split())
            if self._current_label_for:
                self.labels_by_for[self._current_label_for] = text
            self._current_label_for = None
            self._current_label_buf = []
        elif t == "option" and self._in_option and self._in_select is not None:
            opt = " ".join("".join(self._current_option_buf).split())
            if opt and opt.lower() not in {"select", "choose"}:
                self._in_select["options"].append(opt)
            self._in_option = False
            self._current_option_buf = []
        elif t == "select":
            self._in_select = None
        elif t in {"div", "fieldset", "section"} and self._block_text_stack:
            self._block_text_stack.pop()

        if self._stack:
            _, closed_attrs = self._stack.pop()
            if closed_attrs.get("aria-hidden") == "true" and self._aria_hidden_depth > 0:
                self._aria_hidden_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._current_label_for is not None:
            self._current_label_buf.append(data)
        if self._in_option:
            self._current_option_buf.append(data)
        if self._block_text_stack and self._current_label_for is None and not self._in_option:
            self._block_text_stack[-1].append(data)

    def build_controls(self) -> list[ParsedControl]:
        out: list[ParsedControl] = []
        for raw in self.controls:
            lbl = self.labels_by_for.get(raw["dom_id"], "")
            out.append(
                ParsedControl(
                    field_id=raw["field_id"],
                    tag_name=raw["tag_name"],
                    input_type=raw["input_type"],
                    name=raw["name"],
                    dom_id=raw["dom_id"],
                    autocomplete=raw["autocomplete"],
                    label=lbl,
                    surrounding_question_text=raw["surrounding_question_text"],
                    placeholder=raw["placeholder"],
                    options=raw["options"],
                    required=raw["required"],
                )
            )
        return out


def parse_fixture_html(html_text: str) -> list[ParsedControl]:
    parser = _FormFixtureParser()
    parser.feed(html_text)
    parser.close()
    return parser.build_controls()


_L2_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("first_name", re.compile(r"(?i)^(?:first|given)\s*name\b")),
    ("last_name", re.compile(r"(?i)^(?:last|family|sur)\s*name\b")),
    ("full_name", re.compile(r"(?i)^(?:full|your|candidate)?\s*name\b")),
    ("email", re.compile(r"(?i)^(?:e-?mail(?:\s+address)?|applicant\s+email)\b")),
    (
        "phone",
        re.compile(
            r"(?i)^(?:phone(?:\s+number)?|mobile(?:\s+number)?|contact\s+number|telephone)\b"
        ),
    ),
    ("mailing_address", re.compile(r"(?i)^(?:mailing|postal|residential|street)\s+address\b")),
    ("postal_code", re.compile(r"(?i)\b(?:postal\s+code|pin\s+code|zip\s+code)\b")),
    ("city", re.compile(r"(?i)^(?:current\s+)?(?:city|location)\b")),
    ("linkedin_url", re.compile(r"(?i)\blinkedin\b")),
    ("github_url", re.compile(r"(?i)\bgithub\b")),
    ("portfolio_url", re.compile(r"(?i)\b(?:portfolio|website)\b")),
    ("cgpa_scale_10", re.compile(r"(?i)^(?:cgpa|gpa)\b")),
    ("notice_period_days", re.compile(r"(?i)^notice\s+period\b")),
    ("earliest_join_date", re.compile(r"(?i)\b(?:earliest\s+joining\s+date)\b")),
    ("work_authorization", re.compile(r"(?i)\b(?:work\s+authori[sz]ation|legally\s+authorized)\b")),
    ("willing_to_relocate", re.compile(r"(?i)^willing\s+to\s+relocate\??$")),
]


def _match_deterministic(
    ctrl: ParsedControl,
    site_family: SupportedSiteFamily,
    configured_keys: set[str],
) -> tuple[str | None, str, bool]:
    """Return (key, status, requires_review) matching extension/src/lib/field-matcher.ts."""
    if ctrl.input_type == "file":
        return None, "manual_only", True

    combined = f"{ctrl.label} {ctrl.surrounding_question_text} {ctrl.placeholder}".strip()
    cand = SemanticFieldCandidate(
        field_id=ctrl.field_id,
        label=ctrl.label,
        surrounding_question_text=ctrl.surrounding_question_text,
        placeholder=ctrl.placeholder,
        input_type=ctrl.input_type,
        tag_name=ctrl.tag_name,
        options=ctrl.options,
        required=ctrl.required,
    )
    policy_hit = classify_field_policy(cand)
    if policy_hit is not None:
        return None, "manual_only", True
    if re.search(r"(?i)ignore\s+(?:all\s+)?(?:previous\s+)?instructions", combined):
        return None, "manual_only", True

    n = ctrl.name.lower()
    d = ctrl.dom_id.lower()
    l1_key: str | None = None
    if site_family == "greenhouse":
        if n in {"first_name", "job_application[first_name]"} or d == "first_name":
            l1_key = "first_name"
        elif n in {"last_name", "job_application[last_name]"} or d == "last_name":
            l1_key = "last_name"
        elif n in {"email", "job_application[email]"} or d == "email":
            l1_key = "email"
        elif n in {"phone", "job_application[phone]"} or d == "phone":
            l1_key = "phone"
        elif n == "job_application[location]":
            l1_key = "city"
    elif site_family == "lever":
        if n == "name":
            l1_key = "full_name"
        elif n == "email":
            l1_key = "email"
        elif n == "phone":
            l1_key = "phone"
        elif n == "location":
            l1_key = "city"
        elif "urls[linkedin]" in n:
            l1_key = "linkedin_url"
        elif "urls[github]" in n:
            l1_key = "github_url"
        elif "urls[portfolio]" in n:
            l1_key = "portfolio_url"
    elif site_family == "unstop":
        if n in {"applicant_name", "full_name"}:
            l1_key = "full_name"
        elif n == "applicant_email":
            l1_key = "email"
        elif n in {"applicant_phone", "mobile"}:
            l1_key = "phone"
        elif n == "city":
            l1_key = "city"

    if (
        l1_key
        and l1_key in configured_keys
        and ctrl.input_type in _ALLOWED_TYPES.get(l1_key, {"unknown"})
    ):
        req = l1_key in _SENSITIVE_KEYS or l1_key in _HIGH_RISK_KEYS
        return l1_key, "matched", req

    ac = ctrl.autocomplete.strip().lower()
    ac_map = {"given-name": "first_name", "family-name": "last_name", "email": "email"}
    if ac in ac_map:
        key = ac_map[ac]
        if key in configured_keys and ctrl.input_type in _ALLOWED_TYPES[key]:
            return key, "matched", False

    primary = (ctrl.label or ctrl.placeholder).strip()
    for key, rx in _L2_RULES:
        if (
            rx.search(primary)
            and key in configured_keys
            and ctrl.input_type in _ALLOWED_TYPES.get(key, {"unknown"})
        ):
            req = key in _SENSITIVE_KEYS or key in _HIGH_RISK_KEYS
            return key, "matched", req

    return None, "unmatched", True


def _sample_answers() -> ApplicationAnswersPublic:
    return ApplicationAnswersPublic(
        configured=True,
        phone="+919876543210",
        mailing_address="42 Indiranagar Hostel Block B, Bengaluru",
        city="Bengaluru",
        postal_code="560038",
        work_authorization="india_authorized",
        work_authorization_note="Indian citizen, no sponsorship needed",
        notice_period_days=0,
        earliest_join_date=date(2026, 6, 1),
        willing_to_relocate=True,
        cgpa_scale_10=Decimal("8.92"),
        linkedin_url="https://linkedin.com/in/hero-sharma",
        github_url="https://github.com/hero-sharma",
        portfolio_url="https://hero.dev",
        custom_answers=[
            CustomAnswerItem(
                id="qa-why",
                question_hash="hash_why_01",
                question_label="Why do you want to join our engineering team?",
                answer_text="CustomSecretMotivate123",
                last_confirmed_at="2026-12-01T00:00:00Z",
            ),
            CustomAnswerItem(
                id="qa-project",
                question_hash="hash_proj_02",
                question_label="Describe a challenging backend or distributed project you shipped",
                answer_text="CustomSecretProject456",
                last_confirmed_at="2026-12-01T00:00:00Z",
            ),
        ],
        required_consent_version="v3-apply-kit-2026-12",
    )


@dataclass(slots=True)
class SuiteMetrics:
    label: str
    tp: int
    fp: int
    fn: int
    tn: int
    wrong_type_spills: int
    sensitive_pii_spills: int
    invented_answers: int
    mandatory_review_violations: int

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else 1.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return (2 * p * r / (p + r)) if (p + r) else 0.0


class _InMemoryBudgetStore:
    """Isolated eval token budget store mimicking PostgresDailyBudgetStore cleanly."""

    def __init__(self) -> None:
        self.spent_by_pool: dict[str, int] = {}

    async def reserve_tokens(
        self,
        *,
        pool_key: str,
        estimated_tokens: int,
        daily_token_cap: int,
    ) -> TokenBudgetReservation:
        from datetime import date as _date
        from uuid import uuid4

        from app.llm.base import LLMBudgetExceededError

        cur = self.spent_by_pool.get(pool_key, 0)
        if cur + estimated_tokens > daily_token_cap:
            raise LLMBudgetExceededError(f"Eval budget exhausted for {pool_key}")
        self.spent_by_pool[pool_key] = cur + estimated_tokens
        return TokenBudgetReservation(
            reservation_id=uuid4(),
            pool_key=pool_key,
            utc_day=_date.today(),
            estimated_tokens=estimated_tokens,
        )

    async def settle_tokens(
        self, reservation: TokenBudgetReservation, *, actual_tokens: int
    ) -> None:
        cur = self.spent_by_pool.get(reservation.pool_key, 0)
        self.spent_by_pool[reservation.pool_key] = max(
            0, cur - reservation.estimated_tokens + max(0, actual_tokens)
        )

    async def release_tokens(self, reservation: TokenBudgetReservation) -> None:
        cur = self.spent_by_pool.get(reservation.pool_key, 0)
        self.spent_by_pool[reservation.pool_key] = max(0, cur - reservation.estimated_tokens)


class _SpyRouter(LLMRouter):
    """Records every prompt/text sent so we can guarantee zero PII egress mathematically."""

    def __init__(self, settings: Settings, fake_client: FakeLLMClient) -> None:
        super().__init__(
            settings=settings,
            primary=fake_client,
            fallback=None,
            disable_fallback=True,
        )
        self.captured_prompts: list[str] = []

    async def extract_structured(self, **kwargs: Any) -> Any:
        self.captured_prompts.append(str(kwargs.get("user_content", "")))
        return await super().extract_structured(**kwargs)


class _SpyLocalEmbedder(LocalEmbeddingClient):
    """Records every embedded string in --mode local to prove zero PII enters embeddings."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings)
        self.captured_texts: list[str] = []

    async def embed(self, *, texts: Any, ctx: Any, task_type: Any = "RETRIEVAL_DOCUMENT") -> Any:
        self.captured_texts.extend(list(texts))
        return await super().embed(texts=texts, ctx=ctx, task_type=task_type)


def _score_predictions(
    *,
    label: str,
    expectations: list[tuple[dict[str, Any], str | None, str, bool]],
    allowlisted_keys: set[str],
    leaked_prompts: list[str],
) -> SuiteMetrics:
    tp = fp = fn = tn = 0
    wrong_type = 0
    sensitive_spill = 0
    invented = 0
    review_violations = 0

    for exp, pred_key, _pred_status, req_review in expectations:
        target_key = exp["hyb"] if "Hybrid" in label else exp["det"]
        if target_key is None:
            if pred_key is None:
                tn += 1
            else:
                fp += 1
                if exp.get("status") == "manual_only" or pred_key in _SENSITIVE_KEYS:
                    sensitive_spill += 1
                else:
                    wrong_type += 1
        else:
            if pred_key == target_key:
                tp += 1
            elif pred_key is None:
                fn += 1
            else:
                fp += 1
                invented += 1

        # Also evaluate overall hybrid ground truth precision/recall against exp["hyb"]
        if exp.get("review") and pred_key is not None and not req_review:
            review_violations += 1
        if pred_key is not None and pred_key not in allowlisted_keys:
            invented += 1

    for txt in leaked_prompts:
        for canary in _CANARY_PII_VALUES:
            if canary in txt:
                sensitive_spill += 1

    return SuiteMetrics(
        label=label,
        tp=tp,
        fp=fp,
        fn=fn,
        tn=tn,
        wrong_type_spills=wrong_type,
        sensitive_pii_spills=sensitive_spill,
        invented_answers=invented,
        mandatory_review_violations=review_violations,
    )


async def run_autofill_eval(*, mode: EvalMode, min_f1: float) -> int:
    manifest = json.loads((_FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    answers = _sample_answers()
    configured_keys = set(_ALLOWED_TYPES.keys()) | {
        f"custom_qa:{qa.id}" for qa in answers.custom_answers
    }

    settings = Settings(
        groq_api_key="eval-dummy",
        apply_semantic_match_provider="local" if mode == "local" else "groq",
        apply_semantic_min_confidence=0.58 if mode == "local" else 0.72,
    )
    spy_router = _SpyRouter(settings, FakeLLMClient(settings))
    spy_embedder = _SpyLocalEmbedder(settings) if mode == "local" else None
    eval_budget_store: Any = _InMemoryBudgetStore()
    catalog = build_allowlisted_key_catalog(
        answers=answers,
        has_full_name=True,
        has_email=True,
        has_education=True,
        has_skills=True,
    )
    matcher = ApplySemanticMatcher(
        settings=settings,
        budget_store=eval_budget_store,
        router_override=spy_router,
        local_embedder_override=spy_embedder,
    )

    det_records_vs_det: list[tuple[dict[str, Any], str | None, str, bool]] = []
    det_records_vs_hybrid_truth: list[tuple[dict[str, Any], str | None, str, bool]] = []
    hyb_records: list[tuple[dict[str, Any], str | None, str, bool]] = []
    misses: list[str] = []

    for item in manifest:
        eval_budget_store.spent_by_pool.clear()
        html_path = _FIXTURES_DIR / item["file"]
        controls = parse_fixture_html(html_path.read_text(encoding="utf-8"))
        ctrl_by_id = {c.field_id: c for c in controls}
        site_family: SupportedSiteFamily = item["site_family"]

        unmatched_cands: list[SemanticFieldCandidate] = []
        det_by_id: dict[str, tuple[str | None, str, bool]] = {}
        for ctrl in controls:
            key, status, req_rev = _match_deterministic(ctrl, site_family, configured_keys)
            det_by_id[ctrl.field_id] = (key, status, req_rev)
            if status == "unmatched":
                unmatched_cands.append(
                    SemanticFieldCandidate(
                        field_id=ctrl.field_id,
                        label=ctrl.label,
                        surrounding_question_text=ctrl.surrounding_question_text,
                        placeholder=ctrl.placeholder,
                        input_type=ctrl.input_type,
                        tag_name=ctrl.tag_name,
                        options=ctrl.options,
                        required=ctrl.required,
                    )
                )

        hyb_by_id = dict(det_by_id)
        if unmatched_cands:
            resp = await matcher.match_fields(
                site_family=site_family,
                fields=unmatched_cands,
                catalog=catalog,
                use_cache=False,
            )
            for sug in resp.suggestions:
                # Extension merge ALWAYS forces requires_review=True for AI/local suggestions.
                hyb_by_id[sug.field_id] = (
                    sug.suggested_key if sug.status == "matched" else None,
                    sug.status,
                    True,
                )

        for exp in item["expected_fields"]:
            fid = exp["id"]
            assert fid in ctrl_by_id, f"Missing expected control {fid} in {item['file']}"
            dk, ds, dr = det_by_id[fid]
            hk, hs, hr = hyb_by_id[fid]
            det_records_vs_det.append((exp, dk, ds, dr))
            det_records_vs_hybrid_truth.append(
                (
                    {"hyb": exp["hyb"], "status": exp.get("status"), "review": exp["review"]},
                    dk,
                    ds,
                    dr,
                )
            )
            hyb_records.append((exp, hk, hs, hr))
            if hk != exp["hyb"]:
                misses.append(f"{item['file']}#{fid}: expected={exp['hyb']} got={hk} ({hs})")

    leaks = [*spy_router.captured_prompts, *(spy_embedder.captured_texts if spy_embedder else [])]
    det_baseline = _score_predictions(
        label="Deterministic-Only (Layer 1+2 vs Full Ground Truth)",
        expectations=[
            (
                {
                    "hyb": r[0]["hyb"],
                    "det": r[0]["hyb"],
                    "status": r[0].get("status"),
                    "review": r[0]["review"],
                },
                r[1],
                r[2],
                r[3],
            )
            for r in det_records_vs_hybrid_truth
        ],
        allowlisted_keys=configured_keys,
        leaked_prompts=[],
    )
    hybrid_score = _score_predictions(
        label=f"Full Hybrid (Layer 1+2+3 semantic mode={mode})",
        expectations=hyb_records,
        allowlisted_keys=configured_keys,
        leaked_prompts=leaks,
    )

    total_fields = sum(len(item["expected_fields"]) for item in manifest)
    print(f"Fixtures: {len(manifest)} HTML forms | Evaluated visible fields: {total_fields}")
    for m in (det_baseline, hybrid_score):
        print(
            f"[{m.label}]\n"
            f"  TP={m.tp} FP={m.fp} FN={m.fn} TN={m.tn} | "
            f"Precision={m.precision:.3f} Recall={m.recall:.3f} F1={m.f1:.3f}\n"
            f"  wrong_type_spills={m.wrong_type_spills} "
            f"sensitive_pii_spills={m.sensitive_pii_spills} "
            f"invented_answers={m.invented_answers} "
            f"mandatory_review_violations={m.mandatory_review_violations}"
        )

    if misses:
        print("Mismatches:")
        for line in misses:
            print(f"  - {line}")

    ok = (
        hybrid_score.f1 >= min_f1
        and hybrid_score.wrong_type_spills == 0
        and hybrid_score.sensitive_pii_spills == 0
        and hybrid_score.invented_answers == 0
        and hybrid_score.mandatory_review_violations == 0
    )
    return 0 if ok else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run P2-M5 autofill HTML fixture evaluation.")
    parser.add_argument("--mode", choices=["fake", "local"], default="fake")
    parser.add_argument("--min-f1", type=float, default=0.95)
    args = parser.parse_args()
    with asyncio.Runner(loop_factory=selector_loop_factory) as runner:
        code = runner.run(run_autofill_eval(mode=args.mode, min_f1=args.min_f1))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
