"""Manual CSV import job source adapter for campus placement or hand-copied roles."""

import csv
import hashlib
import io
import re
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any

from app.jobs.models import CompensationPeriod, RawJob
from app.jobs.normalize import parse_deadline_date, validate_apply_url
from app.jobs.policy import SourcePolicy
from app.jobs.sources.base import JobSource

_VALID_COMP_PERIODS: frozenset[str] = frozenset({"monthly", "annual", "hourly", "unknown"})


def derive_csv_external_id(*, company: str, title: str, apply_url: str) -> str:
    """Derive deterministic external_id when a CSV row omits external_id."""
    norm_company = re.sub(r"\s+", " ", company.strip()).lower()
    norm_title = re.sub(r"\s+", " ", title.strip()).lower()
    norm_url = apply_url.strip()
    material = f"{norm_company}|{norm_title}|{norm_url}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _parse_opt_int(raw: str | None) -> int | None:
    cleaned = (raw or "").strip()
    if not cleaned:
        return None
    val = int(float(cleaned))
    return val if val >= 0 else None


class ManualCsvSource(JobSource):
    """Read and validate job rows from a local CSV file cleanly."""

    def __init__(
        self,
        *,
        csv_path: Path | None = None,
        csv_text: str | None = None,
        source_name: str = "manual_csv",
        max_raw_bytes: int = 16_384,
        max_description_chars: int = 30_000,
        target_timezone: str = "Asia/Kolkata",
        source_policy: SourcePolicy | None = None,
    ) -> None:
        super().__init__(
            max_raw_bytes=max_raw_bytes,
            max_description_chars=max_description_chars,
            target_timezone=target_timezone,
            source_policy=source_policy,
        )
        self.csv_path = csv_path
        self.csv_text = csv_text
        self.source_name = source_name
        self.kind = "manual_csv"

    async def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Stream validated rows from a CSV file or text buffer cleanly."""
        del since
        self.require_policy("manual_csv")
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []

        if self.csv_text is not None:
            raw_content = self.csv_text
        elif self.csv_path is not None:
            if not self.csv_path.exists():
                self.last_fetch_complete = False
                self.last_fetch_errors.append(f"CSV file not found: {self.csv_path}")
                return
            raw_content = self.csv_path.read_text(encoding="utf-8-sig")
        else:
            self.last_fetch_warnings.append("skipped_unconfigured: no CSV path supplied")
            return

        reader = csv.DictReader(io.StringIO(raw_content))
        for idx, row in enumerate(reader, start=2):
            cleaned: dict[str, Any] = {
                str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
                for k, v in row.items()
                if k is not None
            }
            title = str(cleaned.get("title") or "").strip()
            company = str(cleaned.get("company") or "").strip()
            apply_url = str(cleaned.get("apply_url") or "").strip()
            if not title or not company or not apply_url:
                self.last_fetch_errors.append(
                    f"CSV row {idx}: missing required title/company/apply_url"
                )
                continue

            try:
                validated_url = validate_apply_url(apply_url)
            except ValueError as exc:
                self.last_fetch_errors.append(f"CSV row {idx}: {exc}")
                continue

            ext_id = str(cleaned.get("external_id") or "").strip()
            if not ext_id:
                ext_id = derive_csv_external_id(
                    company=company,
                    title=title,
                    apply_url=validated_url,
                )

            location_raw = str(cleaned.get("location") or "").strip()
            is_remote_flag = str(cleaned.get("is_remote") or "").strip().lower() in {
                "1",
                "true",
                "yes",
            }
            workplace_type = "remote" if is_remote_flag else None
            opp_hint = str(cleaned.get("opportunity_type") or "").strip().lower()
            commitment = "Internship" if opp_hint == "internship" else None

            deadline_raw = cleaned.get("deadline") or None
            has_deadline = (
                parse_deadline_date(deadline_raw, target_timezone=self.target_timezone) is not None
            )

            try:
                comp_min = _parse_opt_int(
                    cleaned.get("stipend_min") or cleaned.get("salary_min") or None
                )
                comp_max = _parse_opt_int(
                    cleaned.get("stipend_max") or cleaned.get("salary_max") or None
                )
            except ValueError:
                self.last_fetch_errors.append(f"CSV row {idx}: invalid numeric compensation")
                continue

            raw_period = str(cleaned.get("compensation_period") or "").strip().lower()
            if raw_period in _VALID_COMP_PERIODS:
                period: CompensationPeriod = raw_period  # type: ignore[assignment]
            elif cleaned.get("stipend_min") or cleaned.get("stipend_max"):
                period = "monthly"
            elif cleaned.get("salary_min") or cleaned.get("salary_max"):
                period = "annual"
            else:
                period = "unknown"

            currency = (
                str(cleaned.get("currency") or "").strip().upper()
                or ("INR" if (comp_min is not None or comp_max is not None) else "")
                or None
            )

            yield RawJob(
                external_id=ext_id,
                title=title,
                company=company,
                location_raw=location_raw,
                country_hint=(str(cleaned.get("country") or "").strip() or None),
                workplace_type=workplace_type,
                commitment=commitment,
                description_html_or_text=str(cleaned.get("description") or title),
                apply_url=validated_url,
                raw_payload=cleaned,
                posted_at_raw=cleaned.get("posted_at") or None,
                deadline_raw=deadline_raw,
                deadline_source="source_field" if has_deadline else "none",
                deadline_confidence=1.0 if has_deadline else None,
                salary_min=comp_min,
                salary_max=comp_max,
                currency=currency,
                compensation_period=period,
                source_attribution=str(cleaned.get("source_attribution") or "").strip()
                or "Manual CSV",
            )
