"""Batch deduplication utilities for job ingestion feeds."""

from app.jobs.models import RawJob


def dedupe_raw_jobs_by_external_id(raw_jobs: list[RawJob]) -> list[RawJob]:
    """Deduplicate identical external_id rows returned across multiple query pages in one fetch."""
    deduped: list[RawJob] = []
    seen: set[str] = set()
    for item in raw_jobs:
        ext = item.external_id.strip()
        if ext in seen:
            continue
        seen.add(ext)
        deduped.append(item)
    return deduped
