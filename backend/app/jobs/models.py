"""Domain dataclasses for job ingestion adapters, normalization, and run summaries."""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

JobSourceKind = Literal["adzuna", "greenhouse", "lever", "manual_csv", "user_capture"]
JobOrigin = Literal["official_api", "user_capture", "manual_csv"]
OpportunityType = Literal["internship", "job"]
DeadlineSource = Literal["source_field", "llm_extracted", "none"]
CompensationPeriod = Literal["monthly", "annual", "hourly", "unknown"]
DeactivationReason = Literal["stale", "expired", "superseded"]

SOURCE_PRIORITY: dict[str, int] = {
    "greenhouse": 40,
    "lever": 35,
    "unstop": 30,
    "manual_csv": 25,
    "adzuna": 10,
}


def get_source_priority(kind: str) -> int:
    """Return fixed source-priority rank (ATS > unstop > manual > aggregator) for tie-breaking."""
    return SOURCE_PRIORITY.get(kind, 0)


@dataclass(frozen=True, slots=True)
class RawJob:
    """Unnormalized job payload yielded by a JobSource adapter."""

    external_id: str
    title: str
    company: str
    location_raw: str | None
    description_html_or_text: str
    apply_url: str | None
    raw_payload: dict[str, Any]
    country_hint: str | None = None
    workplace_type: str | None = None
    commitment: str | None = None
    posted_at_raw: datetime | str | int | float | None = None
    deadline_raw: date | datetime | str | None = None
    deadline_source: DeadlineSource = "none"
    deadline_confidence: float | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    compensation_period: CompensationPeriod = "unknown"
    is_estimated: bool = False
    source_attribution: str | None = None
    origin: JobOrigin | None = None
    source_label: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedJob:
    """Sanitized, validated, deduplicable job record ready for database persistence."""

    external_id: str
    canonical_key: str
    title: str
    company: str
    location: str | None
    location_raw: str
    country: str | None
    is_remote: bool
    india_eligible: bool
    opportunity_type: OpportunityType
    description_text: str
    description_truncated: bool
    apply_url: str
    source_attribution: str | None
    posted_at: datetime | None
    deadline: date | None
    deadline_source: DeadlineSource
    deadline_confidence: float | None
    stipend_min: int | None
    stipend_max: int | None
    salary_min: int | None
    salary_max: int | None
    currency: str | None
    compensation_period: CompensationPeriod
    is_estimated: bool
    raw_json: dict[str, Any]
    content_hash: str
    origin: JobOrigin = "official_api"
    source_label: str | None = None


@dataclass(slots=True)
class SourceRunStats:
    """Mutable per-source ingestion counters recorded into pipeline_runs.stats_json."""

    source_name: str
    kind: str
    fetched: int = 0
    filtered_geo: int = 0
    filtered_seniority: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    deduped_cross_source: int = 0
    record_errors: int = 0
    deactivated_stale: int = 0
    deactivated_expired: int = 0
    fetch_complete: bool = False
    circuit_open: bool = False
    suspicious_empty_feed: bool = False
    forced_stale_sweep: bool = False
    consecutive_drop_count: int = 0
    skipped_reason: str | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize source counters cleanly into a JSON-safe dictionary."""
        return {
            "source_name": self.source_name,
            "kind": self.kind,
            "fetched": self.fetched,
            "filtered_geo": self.filtered_geo,
            "filtered_seniority": self.filtered_seniority,
            "inserted": self.inserted,
            "updated": self.updated,
            "unchanged": self.unchanged,
            "deduped_cross_source": self.deduped_cross_source,
            "record_errors": self.record_errors,
            "deactivated_stale": self.deactivated_stale,
            "deactivated_expired": self.deactivated_expired,
            "fetch_complete": self.fetch_complete,
            "circuit_open": self.circuit_open,
            "suspicious_empty_feed": self.suspicious_empty_feed,
            "forced_stale_sweep": self.forced_stale_sweep,
            "consecutive_drop_count": self.consecutive_drop_count,
            "skipped_reason": self.skipped_reason,
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }
