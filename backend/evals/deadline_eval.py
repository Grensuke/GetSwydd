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
from typing import Any
from uuid import uuid4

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
    exact_match: bool
    high_conf_ok: bool
    wrongly_expired: bool
    skill_forbidden_hit: int
    tokens_used: int


async def _fetch_labeling_rows(count: int) -> list[dict[str, Any]]:
    """Fetch active ingested jobs into JSON-serializable labeling dictionaries."""
    engine = get_engine()
    factory = get_session_factory()
    try:
        async with factory() as session:
            rows = await JobRepository(session).list_jobs_for_labeling_sheet(limit=count)
    finally:
        await engine.dispose()

    payload: list[dict[str, Any]] = []
    for job, source_name in rows:
        payload.append(
            {
                "case_id": str(job.id),
                "source_name": source_name,
                "title": job.title,
                "company": job.company,
                "location_raw": job.location_raw,
                "posted_at": job.posted_at.isoformat() if job.posted_at else None,
                "source_deadline": job.deadline.isoformat()
                if job.deadline_source == "source_field" and job.deadline
                else None,
                "description_text": job.description_text,
                "expected_deadline": None,
                "must_be_low_confidence": False,
                "notes": "",
            }
        )
    return payload


def export_labeling_sheet_sync(*, count: int, out_path: Path) -> Path:
    """Export active ingested jobs into a hand-labeling JSON sheet under data/private/."""
    payload = asyncio.run(_fetch_labeling_rows(count), loop_factory=selector_loop_factory)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


def _load_private_deadline_cases(private_dir: Path) -> list[GoldJobCase]:
    labels_file = private_dir / "deadline_labels.json"
    if not labels_file.exists():
        return []
    raw_items: list[dict[str, Any]] = json.loads(labels_file.read_text(encoding="utf-8"))
    cases: list[GoldJobCase] = []
    for item in raw_items:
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
                case_id=str(item["case_id"]),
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
            )
        )
    return cases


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
    router = (
        LLMRouter(eval_settings)
        if live
        else LLMRouter(eval_settings, primary=FakeLLMClient(eval_settings))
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
            rows.append(
                DeadlineEvalRow(
                    case_id=case.case_id,
                    category=case.category,
                    expected=case.expected_deadline,
                    predicted=outcome.deadline,
                    confidence=outcome.deadline_confidence,
                    exact_match=exact_ok,
                    high_conf_ok=high_conf_ok,
                    wrongly_expired=wrongly_expired,
                    skill_forbidden_hit=forbidden_hits,
                    tokens_used=outcome.tokens_used,
                )
            )

    total = len(rows) or 1
    exact_hits = sum(1 for r in rows if r.exact_match and r.high_conf_ok)
    overall_accuracy = exact_hits / total

    real_rows = [r for r in rows if r.expected is not None]
    pred_non_null = [r for r in rows if r.predicted is not None]
    true_positives = sum(1 for r in real_rows if r.predicted == r.expected)
    deadline_recall = true_positives / len(real_rows) if real_rows else 1.0
    deadline_precision = true_positives / len(pred_non_null) if pred_non_null else 1.0

    null_truth_rows = [r for r in rows if r.expected is None]
    false_deadlines = sum(1 for r in null_truth_rows if r.predicted is not None)
    false_deadline_rate = false_deadlines / len(null_truth_rows) if null_truth_rows else 0.0
    false_high_conf = sum(1 for r in rows if not r.high_conf_ok)
    wrongly_expired_count = sum(1 for r in rows if r.wrongly_expired)
    avg_tokens = sum(r.tokens_used for r in rows) / total
    forbidden_total = sum(r.skill_forbidden_hit for r in rows)

    report = [
        "# Milestone M6 Deadline & Enrichment Evaluation Report",
        "",
        f"- Mode: `{'live' if live else 'fake'}` | Cases: **{len(rows)}** "
        f"(real={len(real_rows)}, null_or_trap={len(null_truth_rows)})",
        f"- **Overall Exact Accuracy (target >= 85%):** "
        f"**{overall_accuracy:.1%}** ({exact_hits}/{len(rows)})",
        f"- **Deadline Recall:** **{deadline_recall:.1%}** ({true_positives}/{len(real_rows)})",
        f"- **Deadline Precision:** **{deadline_precision:.1%}** "
        f"({true_positives}/{len(pred_non_null)})",
        f"- **False-Deadline Rate (non-null on null/trap):** "
        f"**{false_deadline_rate:.1%}** ({false_deadlines}/{len(null_truth_rows)})",
        f"- **High-Confidence Ambiguity/Trap Violations:** `{false_high_conf}`",
        f"- **Wrongly Expired Jobs:** `{wrongly_expired_count}`",
        f"- **Forbidden/Injected Skill Leaks:** `{forbidden_total}`",
        f"- **Avg LLM Tokens / Call:** `{avg_tokens:.1f}`",
        "",
        "## Mismatches",
        "| Case | Category | Expected | Predicted | Confidence |",
        "| --- | --- | --- | --- | ---: |",
    ]
    misses = [r for r in rows if not (r.exact_match and r.high_conf_ok)]
    if not misses:
        report.append("| _none_ | - | - | - | - |")
    else:
        for m in misses:
            report.append(
                f"| `{m.case_id}` | {m.category} | {m.expected} | {m.predicted} | {m.confidence} |"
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
    parser.add_argument("--split", choices=["dev", "test", "all"], default="all")
    parser.add_argument("--include-private", action="store_true")
    parser.add_argument("--max-cost-usd", type=Decimal, default=Decimal("0.25"))

    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "export-sheet":
        written = export_labeling_sheet_sync(count=args.count, out_path=args.out)
        print(f"Exported labeling sheet to {written}")
        return 0

    selected = [c for c in SYNTHETIC_JOB_CASES if args.split == "all" or c.split == args.split]
    if args.include_private:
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
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
