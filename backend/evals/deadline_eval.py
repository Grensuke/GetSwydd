"""M6 deadline & enrichment evaluation harness + 50-posting labeling sheet exporter."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core.config import Settings, get_settings
from app.core.loop import selector_loop_factory
from app.db.models.job import Job
from app.db.models.profile import Skill
from app.db.repositories.job_repo import JobRepository
from app.db.session import get_engine, get_session_factory
from app.jobs.enrich import enrich_single_job
from app.llm.fake_client import FakeLLMClient
from app.llm.rate_limit import llm_run_scope, reset_provider_rate_limiters
from app.llm.router import LLMRouter
from app.resume.normalizer import SkillNormalizer
from app.resume.taxonomy_seed import load_taxonomy_entries

from evals.gold_set.synthetic_jobs import SYNTHETIC_JOB_CASES, GoldJobCase

_BACKEND_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_PRIVATE_DIR = _BACKEND_DIR.parent / "data" / "private"


def _in_memory_taxonomy() -> list[Skill]:
    return [
        Skill(
            id=uuid4(),
            canonical_name=entry.canonical_name,
            category=entry.category,
            aliases=list(entry.aliases),
        )
        for entry in load_taxonomy_entries()
    ]


@dataclass(frozen=True, slots=True)
class DeadlineEvalRow:
    """Single evaluated posting outcome."""

    case_id: str
    category: str
    expected: date | None
    predicted: date | None
    confidence: float | None
    must_be_low_confidence: bool
    exact_match: bool
    high_conf_ok: bool
    wrongly_expired: bool
    skill_forbidden_hit: int
    tokens_used: int
    reason: str
    evidence: str


class _EvalTelemetryRecorder:
    """In-memory telemetry sink capturing LLM call tokens and spend without DB writes."""

    def __init__(self) -> None:
        self.calls: int = 0
        self.successful_calls: int = 0
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.estimated_cost_usd: Decimal = Decimal("0")
        self.providers_models: set[str] = set()

    async def record_llm_call(
        self,
        *,
        purpose: str,
        provider: str,
        model: str,
        prompt_version: str,
        input_tokens: int,
        output_tokens: int,
        latency_ms: int,
        estimated_cost_usd: Decimal,
        success: bool,
        error_type: str | None = None,
    ) -> None:
        _ = (purpose, prompt_version, latency_ms, error_type)
        self.calls += 1
        if success:
            self.successful_calls += 1
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.estimated_cost_usd += estimated_cost_usd
        self.providers_models.add(f"{provider}:{model}")


@dataclass(frozen=True, slots=True)
class PrivateDeadlineDataset:
    """Loaded private deadline labeling cases with excluded unavailable count."""

    cases: list[GoldJobCase]
    excluded_unavailable: int


def build_labeling_row(
    job: Job,
    source_name: str,
    *,
    existing_page_status: str | None = None,
) -> dict[str, Any]:
    """Serialize one Job + source_name keeping DB job lifecycle separate from webpage status."""
    apply_val = (job.apply_url or "").strip() or None
    raw_meta = job.raw_json if isinstance(job.raw_json, dict) else {}
    hosted_raw = raw_meta.get("hostedUrl")
    orig_val = (
        hosted_raw.strip()
        if isinstance(hosted_raw, str) and hosted_raw.strip() and hosted_raw.strip() != apply_val
        else None
    )
    if apply_val is None:
        url_status = "unavailable_missing_apply_url"
    elif orig_val is not None:
        url_status = "distinct_listing_url_available"
    else:
        url_status = "unavailable_no_distinct_listing_url"

    cleaned_page_status = (existing_page_status or "").strip()
    page_status = cleaned_page_status if cleaned_page_status else "not_checked"

    return {
        "case_id": str(job.id),
        "source_name": source_name,
        "title": job.title,
        "company": job.company,
        "location_raw": job.location_raw,
        "apply_url": apply_val,
        "original_listing_url": orig_val,
        "url_status": url_status,
        "job_status": "active" if job.is_active else "inactive",
        "page_status": page_status,
        "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        "source_deadline": job.deadline.isoformat()
        if job.deadline_source == "source_field" and job.deadline
        else None,
        "description_text": job.description_text,
        "expected_deadline": None,
        "must_be_low_confidence": False,
        "human_verified": False,
        "notes": "",
    }


async def _fetch_labeling_rows(
    count: int,
    *,
    existing_page_statuses: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch active ingested jobs into JSON-serializable labeling dictionaries."""
    engine = get_engine()
    factory = get_session_factory()
    try:
        async with factory() as session:
            rows = await JobRepository(session).list_jobs_for_labeling_sheet(limit=count)
    finally:
        await engine.dispose()

    status_map = existing_page_statuses or {}
    return [
        build_labeling_row(
            job,
            source_name,
            existing_page_status=status_map.get(str(job.id)),
        )
        for job, source_name in rows
    ]


def export_labeling_sheet_sync(*, count: int, out_path: Path) -> Path:
    """Export active ingested jobs into a hand-labeling JSON sheet under data/private/."""
    existing_statuses: dict[str, str] = {}
    if out_path.exists():
        try:
            existing_items = json.loads(out_path.read_text(encoding="utf-8"))
            if isinstance(existing_items, list):
                for item in existing_items:
                    if isinstance(item, dict) and item.get("case_id"):
                        raw_ps = str(item.get("page_status") or "").strip()
                        if raw_ps:
                            existing_statuses[str(item["case_id"])] = raw_ps
        except (OSError, json.JSONDecodeError):
            existing_statuses = {}

    payload = asyncio.run(
        _fetch_labeling_rows(count, existing_page_statuses=existing_statuses),
        loop_factory=selector_loop_factory,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


def load_private_deadline_dataset(
    private_dir: Path,
    *,
    labels_filename: str = "deadline_labels.json",
    require_verified: bool = True,
) -> PrivateDeadlineDataset:
    """Load private deadline labels, excluding page_unavailable rows and requiring verification."""
    labels_file = private_dir / labels_filename
    if not labels_file.exists():
        raise FileNotFoundError(f"Private labels file not found: {labels_file}")
    raw_items: list[dict[str, Any]] = json.loads(labels_file.read_text(encoding="utf-8"))
    cases: list[GoldJobCase] = []
    excluded_unavailable = 0
    unverified_ids: list[str] = []

    for item in raw_items:
        cid = str(item["case_id"])
        page_status = str(item.get("page_status") or "").strip().lower()
        if page_status == "page_unavailable":
            excluded_unavailable += 1
            continue
        if require_verified and item.get("human_verified") is not True:
            unverified_ids.append(cid)
            continue

        exp_raw = item.get("expected_deadline")
        exp_dt = (
            date.fromisoformat(exp_raw) if isinstance(exp_raw, str) and exp_raw.strip() else None
        )
        src_raw = item.get("source_deadline")
        src_dt = (
            date.fromisoformat(src_raw) if isinstance(src_raw, str) and src_raw.strip() else None
        )
        posted_raw = item.get("posted_at")
        posted_dt = (
            datetime.fromisoformat(posted_raw.replace("Z", "+00:00"))
            if isinstance(posted_raw, str) and posted_raw.strip()
            else None
        )
        raw_notes = str(item.get("notes") or "").strip()
        cat = str(
            item.get("category")
            or (
                "real_deadline"
                if exp_dt is not None
                else ("ambiguous_or_trap" if item.get("must_be_low_confidence") else "none")
            )
        )
        cases.append(
            GoldJobCase(
                case_id=cid,
                split="test",
                category=cat,  # type: ignore[arg-type]
                title=str(item["title"]),
                company=str(item["company"]),
                location_raw=str(item.get("location_raw", "")),
                description_text=str(item.get("description_text", "")),
                posted_at=posted_dt,
                source_deadline=src_dt,
                source_deadline_type="source_field" if src_dt is not None else "none",
                expected_deadline=exp_dt,
                must_be_low_confidence=bool(item.get("must_be_low_confidence", False)),
                notes=raw_notes,
            )
        )

    if unverified_ids:
        raise ValueError(
            f"Refusing to evaluate {len(unverified_ids)} unverified private label(s) "
            f"(human_verified != true), e.g. {unverified_ids[:3]}. "
            "Complete manual spot-checking and set human_verified=true before running."
        )
    return PrivateDeadlineDataset(cases=cases, excluded_unavailable=excluded_unavailable)


def _load_private_deadline_cases(private_dir: Path) -> list[GoldJobCase]:
    """Load verified, available private cases cleanly; return [] if file does not exist."""
    if not (private_dir / "deadline_labels.json").exists():
        return []
    return load_private_deadline_dataset(private_dir, require_verified=True).cases


async def evaluate_deadlines(
    cases: Sequence[GoldJobCase],
    *,
    settings: Settings,
    live: bool,
    max_cost_usd: Decimal,
    today_ist: date = date(2026, 12, 4),
) -> str:
    """Evaluate deadline extraction with separate recall, precision, and false-deadline metrics."""
    reset_provider_rate_limiters()
    taxonomy = _in_memory_taxonomy()
    normalizer = SkillNormalizer(taxonomy, fuzzy_threshold=settings.skill_fuzzy_threshold)
    eval_settings = settings.model_copy(
        update={
            "groq_daily_budget_usd": float(max_cost_usd),
            "llm_primary_provider": settings.llm_primary_provider if live else "fake",
            "llm_fallback_provider": settings.llm_fallback_provider if live else "",
        }
    )
    telemetry = _EvalTelemetryRecorder()
    router = (
        LLMRouter(eval_settings, profile_repo=cast(Any, telemetry))
        if live
        else LLMRouter(
            eval_settings,
            primary=FakeLLMClient(eval_settings),
            profile_repo=cast(Any, telemetry),
        )
    )

    rows: list[DeadlineEvalRow] = []
    async with llm_run_scope(
        groq_limit=max(len(cases) + 10, eval_settings.groq_max_calls_per_run),
        gemini_limit=eval_settings.gemini_max_calls_per_run,
    ):
        for case in cases:
            job_obj = Job(
                id=uuid4(),
                source_id=uuid4(),
                external_id=case.case_id,
                canonical_key=case.case_id,
                title=case.title,
                company=case.company,
                location=None,
                location_raw=case.location_raw,
                country="India",
                is_remote="remote" in case.location_raw.lower(),
                opportunity_type="internship" if "intern" in case.title.lower() else "job",
                description_text=case.description_text,
                apply_url="https://example.com/apply",
                posted_at=case.posted_at,
                deadline=case.source_deadline,
                deadline_source=case.source_deadline_type,
                deadline_confidence=1.0 if case.source_deadline is not None else None,
                raw_json={},
                content_hash="eval",
            )
            outcome = await enrich_single_job(
                job_obj,
                taxonomy=taxonomy,
                normalizer=normalizer,
                router=router,
                settings=eval_settings,
                today_ist=today_ist,
                force_llm=True,
            )
            exact_ok = outcome.deadline == case.expected_deadline
            high_conf_ok = True
            if case.must_be_low_confidence:
                high_conf_ok = (
                    outcome.deadline_confidence is None
                    or outcome.deadline_confidence
                    < eval_settings.deadline_high_confidence_threshold
                )
            elif case.expected_deadline is None and outcome.deadline is not None:
                high_conf_ok = False

            pred_is_high_conf = outcome.deadline is not None and (
                outcome.deadline_source == "source_field"
                or (
                    outcome.deadline_confidence is not None
                    and outcome.deadline_confidence
                    >= eval_settings.deadline_high_confidence_threshold
                )
            )
            wrongly_expired = (
                pred_is_high_conf
                and outcome.deadline is not None
                and outcome.deadline < today_ist
                and (case.expected_deadline is None or case.expected_deadline >= today_ist)
            )

            predicted_skills_lower = {
                s.lower() for s in outcome.required_skills + outcome.preferred_skills
            }
            forbidden_hits = sum(
                1 for fs in case.forbidden_skills if fs.lower() in predicted_skills_lower
            )
            evidence_str = str(outcome.eligibility_json.get("deadline_evidence") or "").strip()
            rows.append(
                DeadlineEvalRow(
                    case_id=case.case_id,
                    category=case.category,
                    expected=case.expected_deadline,
                    predicted=outcome.deadline,
                    confidence=outcome.deadline_confidence,
                    must_be_low_confidence=case.must_be_low_confidence,
                    exact_match=exact_ok,
                    high_conf_ok=high_conf_ok,
                    wrongly_expired=wrongly_expired,
                    skill_forbidden_hit=forbidden_hits,
                    tokens_used=outcome.tokens_used,
                    reason=outcome.deadline_reason,
                    evidence=evidence_str,
                )
            )

    total = len(rows) or 1
    exact_hits = sum(1 for r in rows if r.exact_match and r.high_conf_ok)
    overall_accuracy = exact_hits / total

    real_rows = [r for r in rows if r.expected is not None]
    pred_non_null = [r for r in rows if r.predicted is not None]
    true_positives = sum(1 for r in real_rows if r.predicted == r.expected)
    recall_str = (
        f"**{(true_positives / len(real_rows)):.1%}** ({true_positives}/{len(real_rows)})"
        if real_rows
        else "**N/A** (0 positive examples)"
    )
    precision_str = (
        f"**{(true_positives / len(pred_non_null)):.1%}** ({true_positives}/{len(pred_non_null)})"
        if real_rows and pred_non_null
        else ("**0.0%** (0/0 predicted)" if real_rows else "**N/A** (0 positive examples)")
    )

    null_truth_rows = [r for r in rows if r.expected is None]
    false_deadlines = sum(1 for r in null_truth_rows if r.predicted is not None)
    false_deadline_rate = false_deadlines / len(null_truth_rows) if null_truth_rows else 0.0
    false_negatives = sum(1 for r in real_rows if r.predicted is None)
    date_norm_errors = sum(
        1 for r in real_rows if r.predicted is not None and r.predicted != r.expected
    )
    low_conf_rows = [r for r in rows if r.must_be_low_confidence]
    low_conf_ok = sum(1 for r in low_conf_rows if r.high_conf_ok)
    false_high_conf = sum(1 for r in rows if not r.high_conf_ok)
    wrongly_expired_count = sum(1 for r in rows if r.wrongly_expired)
    avg_tokens = sum(r.tokens_used for r in rows) / total
    total_tokens = telemetry.input_tokens + telemetry.output_tokens
    forbidden_total = sum(r.skill_forbidden_hit for r in rows)
    models_str = ", ".join(sorted(telemetry.providers_models)) or "none"

    report = [
        "# Milestone M6 Deadline & Enrichment Evaluation Report",
        "",
        f"- Mode: `{'live' if live else 'fake'}` | Cases: **{len(rows)}** "
        f"(real={len(real_rows)}, null_or_trap={len(null_truth_rows)})",
        f"- **Overall Exact Accuracy (target >= 85%):** "
        f"**{overall_accuracy:.1%}** ({exact_hits}/{len(rows)})",
        f"- **Deadline Recall:** {recall_str}",
        f"- **Deadline Precision:** {precision_str}",
        f"- **False Positives (non-null on null/trap):** `{false_deadlines}`",
        f"- **False Negatives (null on explicit deadline):** `{false_negatives}`",
        f"- **Date-Normalization / Wrong-Date Errors:** `{date_norm_errors}`",
        f"- **False-Deadline Rate (non-null on null/trap):** "
        f"**{false_deadline_rate:.1%}** ({false_deadlines}/{len(null_truth_rows)})",
        f"- **Low-Confidence Handling:** **{low_conf_ok}/{len(low_conf_rows)}** "
        f"(`{false_high_conf}` total high-confidence violation(s))",
        f"- **High-Confidence Ambiguity/Trap Violations:** `{false_high_conf}`",
        f"- **Wrongly Expired Jobs:** `{wrongly_expired_count}`",
        f"- **Forbidden/Injected Skill Leaks:** `{forbidden_total}`",
        f"- **Token Usage & Spend:** calls=`{telemetry.calls}` "
        f"(ok=`{telemetry.successful_calls}`), input=`{telemetry.input_tokens}`, "
        f"output=`{telemetry.output_tokens}`, total=`{total_tokens}`, "
        f"avg/case=`{avg_tokens:.1f}`, spend=`${telemetry.estimated_cost_usd:.6f}` "
        f"(cap=`${max_cost_usd:.2f}`), models=`{models_str}`",
        f"- **Avg LLM Tokens / Call:** `{avg_tokens:.1f}`",
        "",
        "## Mismatches",
        "| Case | Category | Kind | Expected | Predicted | Confidence | Reason | Evidence |",
        "| --- | --- | --- | --- | --- | ---: | --- | --- |",
    ]
    misses = [r for r in rows if not (r.exact_match and r.high_conf_ok)]
    if not misses:
        report.append("| _none_ | - | - | - | - | - | - | - |")
    else:
        for m in misses:
            if m.expected is None and m.predicted is not None:
                kind = "false_positive"
            elif m.expected is not None and m.predicted is None:
                kind = "false_negative"
            elif m.expected is not None and m.predicted != m.expected:
                kind = "date_normalization_error"
            else:
                kind = "high_conf_violation"
            safe_ev = " ".join(m.evidence.split()).replace("|", "\\|")
            report.append(
                f"| `{m.case_id}` | {m.category} | `{kind}` | {m.expected} | "
                f"{m.predicted} | {m.confidence} | `{m.reason}` | {safe_ev} |"
            )

    if low_conf_rows:
        report.extend(
            [
                "",
                "## Low-Confidence Cases Breakdown",
                "| Case | Expected | Predicted | Confidence | Compliant | Reason | Evidence |",
                "| --- | --- | --- | ---: | --- | --- | --- |",
            ]
        )
        for lr in low_conf_rows:
            safe_ev = " ".join(lr.evidence.split()).replace("|", "\\|")
            report.append(
                f"| `{lr.case_id}` | {lr.expected} | {lr.predicted} | {lr.confidence} | "
                f"`{lr.high_conf_ok}` | `{lr.reason}` | {safe_ev} |"
            )
    return "\n".join(report)


async def evaluate_set1_false_deadlines(
    cases: Sequence[GoldJobCase],
    *,
    excluded_unavailable: int,
    settings: Settings,
    live: bool,
    max_cost_usd: Decimal,
    today_ist: date = date(2026, 12, 4),
) -> str:
    """Evaluate negative-only Set 1 exclusively for false deadlines (Precision/Recall N/A)."""
    if any(c.expected_deadline is not None for c in cases):
        raise ValueError(
            "Set 1 false-deadline mode expects a negative-only dataset (expected_deadline=None)."
        )

    reset_provider_rate_limiters()
    taxonomy = _in_memory_taxonomy()
    normalizer = SkillNormalizer(taxonomy, fuzzy_threshold=settings.skill_fuzzy_threshold)
    eval_settings = settings.model_copy(
        update={
            "groq_daily_budget_usd": float(max_cost_usd),
            "llm_primary_provider": settings.llm_primary_provider if live else "fake",
            "llm_fallback_provider": settings.llm_fallback_provider if live else "",
        }
    )
    router = (
        LLMRouter(eval_settings)
        if live
        else LLMRouter(eval_settings, primary=FakeLLMClient(eval_settings))
    )

    false_rows: list[tuple[str, date, float | None, bool, bool, str, str]] = []
    tokens_list: list[int] = []
    async with llm_run_scope(
        groq_limit=max(len(cases) + 10, eval_settings.groq_max_calls_per_run),
        gemini_limit=eval_settings.gemini_max_calls_per_run,
    ):
        for case in cases:
            job_obj = Job(
                id=uuid4(),
                source_id=uuid4(),
                external_id=case.case_id,
                canonical_key=case.case_id,
                title=case.title,
                company=case.company,
                location=None,
                location_raw=case.location_raw,
                country="India",
                is_remote="remote" in case.location_raw.lower(),
                opportunity_type="internship" if "intern" in case.title.lower() else "job",
                description_text=case.description_text,
                apply_url="https://example.com/apply",
                posted_at=case.posted_at,
                deadline=case.source_deadline,
                deadline_source=case.source_deadline_type,
                deadline_confidence=1.0 if case.source_deadline is not None else None,
                raw_json={},
                content_hash="eval",
            )
            outcome = await enrich_single_job(
                job_obj,
                taxonomy=taxonomy,
                normalizer=normalizer,
                router=router,
                settings=eval_settings,
                today_ist=today_ist,
                force_llm=True,
            )
            tokens_list.append(outcome.tokens_used)
            if outcome.deadline is not None:
                is_high_conf = outcome.deadline_source == "source_field" or (
                    outcome.deadline_confidence is not None
                    and outcome.deadline_confidence
                    >= eval_settings.deadline_high_confidence_threshold
                )
                wrongly_expired = bool(is_high_conf and outcome.deadline < today_ist)
                evidence_str = str(outcome.eligibility_json.get("deadline_evidence") or "").strip()
                false_rows.append(
                    (
                        case.case_id,
                        outcome.deadline,
                        outcome.deadline_confidence,
                        is_high_conf,
                        wrongly_expired,
                        outcome.deadline_reason,
                        evidence_str,
                    )
                )

    evaluated = len(cases)
    false_count = len(false_rows)
    false_rate = (false_count / evaluated) if evaluated else 0.0
    high_conf_false = sum(1 for row in false_rows if row[3])
    wrongly_expired_count = sum(1 for row in false_rows if row[4])
    total_tokens = sum(tokens_list)
    avg_tokens = (total_tokens / evaluated) if evaluated else 0.0

    report = [
        "# Milestone M6 Set 1 False-Deadline Safety Report",
        "",
        f"- Mode: `{'live' if live else 'fake'}` | Dataset: `set1` (negative-only private labels)",
        f"- Evaluated Cases: **{evaluated}** | "
        f"Excluded (`page_unavailable`): **{excluded_unavailable}**",
        f"- **False Deadlines:** `{false_count}`",
        f"- **False-Deadline Rate:** **{false_rate:.1%}** ({false_count}/{evaluated})",
        f"- **High-Confidence False Deadlines:** `{high_conf_false}`",
        f"- **Wrongly Expired Jobs:** `{wrongly_expired_count}`",
        "- **Deadline Precision:** **N/A** (negative-only set; 0 positive examples)",
        "- **Deadline Recall:** **N/A** (negative-only set; 0 positive examples)",
        "- **Note:** Accuracy >= 85% gate is not applicable to negative-only Set 1 "
        "(deadline recall remains unproven until Set 2 is evaluated).",
        f"- **Total LLM Tokens:** `{total_tokens}` | **Avg LLM Tokens / Call:** `{avg_tokens:.1f}`",
        "",
        "## Returned Deadlines (False Positives)",
        "| Case | Predicted | Confidence | High-Conf | Wrongly Expired | Reason | Evidence |",
        "| --- | --- | ---: | --- | --- | --- | --- |",
    ]
    if not false_rows:
        report.append("| _none_ | - | - | - | - | - | - |")
    else:
        for cid, pred, conf, hi, w_exp, reason, ev in false_rows:
            safe_ev = " ".join(ev.split()).replace("|", "\\|")
            report.append(
                f"| `{cid}` | {pred} | {conf} | `{hi}` | `{w_exp}` | `{reason}` | {safe_ev} |"
            )
    return "\n".join(report)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for M6 deadline evaluation and labeling sheet export."""
    parser = argparse.ArgumentParser(description="GetSwydd M6 deadline evaluation suite")
    sub = parser.add_subparsers(dest="command")

    exp = sub.add_parser("export-sheet", help="Export active DB jobs to hand-labeling JSON")
    exp.add_argument("--count", type=int, default=50)
    exp.add_argument(
        "--out",
        type=Path,
        default=_DEFAULT_PRIVATE_DIR / "deadline_labeling_sheet.json",
    )

    parser.add_argument("--mode", choices=["fake", "live"], default="fake")
    parser.add_argument(
        "--dataset",
        choices=["synthetic", "set1", "set2", "all"],
        default="synthetic",
        help=(
            "Evaluation dataset: synthetic (48-case suite), set1 (negative-only private), "
            "set2 (real deadline recall private), or all."
        ),
    )
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument(
        "--include-private",
        action="store_true",
        help="Explicitly combine verified private labels (valid only with --dataset all).",
    )
    parser.add_argument(
        "--out-report",
        type=Path,
        default=None,
        help="Optional Markdown file path to save the evaluation report.",
    )
    parser.add_argument("--max-cost-usd", type=Decimal, default=Decimal("0.25"))

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "export-sheet":
        written = export_labeling_sheet_sync(count=args.count, out_path=args.out)
        print(f"Exported labeling sheet to {written}")
        return 0

    if args.dataset == "set1":
        ds = load_private_deadline_dataset(_DEFAULT_PRIVATE_DIR, require_verified=True)
        today_ist = datetime.now(ZoneInfo(settings.default_timezone)).date()
        report = asyncio.run(
            evaluate_set1_false_deadlines(
                ds.cases,
                excluded_unavailable=ds.excluded_unavailable,
                settings=settings,
                live=(args.mode == "live"),
                max_cost_usd=args.max_cost_usd,
                today_ist=today_ist,
            ),
            loop_factory=selector_loop_factory,
        )
        if args.out_report is not None:
            args.out_report.parent.mkdir(parents=True, exist_ok=True)
            args.out_report.write_text(report + "\n", encoding="utf-8")
        print(report)
        return 0

    if args.dataset == "set2":
        ds = load_private_deadline_dataset(
            _DEFAULT_PRIVATE_DIR,
            labels_filename="deadline_set2_labels.json",
            require_verified=True,
        )
        today_ist = datetime.now(ZoneInfo(settings.default_timezone)).date()
        report = asyncio.run(
            evaluate_deadlines(
                ds.cases,
                settings=settings,
                live=(args.mode == "live"),
                max_cost_usd=args.max_cost_usd,
                today_ist=today_ist,
            ),
            loop_factory=selector_loop_factory,
        )
        if args.out_report is not None:
            args.out_report.parent.mkdir(parents=True, exist_ok=True)
            args.out_report.write_text(report + "\n", encoding="utf-8")
        print(report)
        return 0

    if args.include_private and args.dataset != "all":
        raise ValueError(
            "Do not combine private Set 1 labels with synthetic cases implicitly; "
            "pass `--dataset set1` for Set 1 or `--dataset all --include-private` explicitly."
        )

    selected = [c for c in SYNTHETIC_JOB_CASES if args.split == "all" or c.split == args.split]
    if args.dataset == "all" and args.include_private:
        selected.extend(_load_private_deadline_cases(_DEFAULT_PRIVATE_DIR))

    report = asyncio.run(
        evaluate_deadlines(
            selected,
            settings=settings,
            live=(args.mode == "live"),
            max_cost_usd=args.max_cost_usd,
        ),
        loop_factory=selector_loop_factory,
    )
    if args.out_report is not None:
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text(report + "\n", encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
