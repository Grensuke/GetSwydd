"""Abstract interface for all job-source adapters."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from datetime import datetime

from app.jobs.models import JobOrigin, NormalizedJob, RawJob
from app.jobs.normalize import normalize_raw_job
from app.jobs.policy import SourcePolicy, SourcePolicyEntry

_ORIGIN_BY_KIND: dict[str, JobOrigin] = {
    "adzuna": "official_api",
    "greenhouse": "official_api",
    "lever": "official_api",
    "manual_csv": "manual_csv",
    "user_capture": "user_capture",
}
_DEFAULT_LABEL_BY_KIND: dict[str, str | None] = {
    "adzuna": "Jobs by Adzuna",
    "greenhouse": None,
    "lever": None,
    "manual_csv": None,
    "user_capture": "Added by you",
}


class JobSource(ABC):
    """Shared contract implemented by every job-source adapter."""

    source_name: str
    kind: str = ""
    last_fetch_complete: bool = True
    last_fetch_warnings: list[str]
    last_fetch_errors: list[str]
    extra_secrets: tuple[str, ...] = ()

    def __init__(
        self,
        *,
        max_raw_bytes: int = 16_384,
        max_description_chars: int = 30_000,
        target_timezone: str = "Asia/Kolkata",
        source_policy: SourcePolicy | None = None,
    ) -> None:
        self.max_raw_bytes = max_raw_bytes
        self.max_description_chars = max_description_chars
        self.target_timezone = target_timezone
        self.source_policy = source_policy
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []

    def require_policy(self, method: str) -> SourcePolicyEntry | None:
        """Validate this adapter's ingestion method against SourcePolicy when configured."""
        if self.source_policy is None:
            return None
        source_key = self.kind.strip() or self.source_name.strip()
        return self.source_policy.require(source_key, method)

    @abstractmethod
    def fetch(self, since: datetime | None = None) -> AsyncIterator[RawJob]:
        """Yield RawJob objects fetched from the upstream feed or file."""

    def normalize(
        self,
        raw: RawJob,
        *,
        extra_secrets: Sequence[str] | None = None,
    ) -> NormalizedJob:
        """Normalize a RawJob using standard shared pipeline validation and hashing."""
        secrets = extra_secrets if extra_secrets is not None else self.extra_secrets
        kind = getattr(self, "kind", "").strip().lower()
        default_origin = _ORIGIN_BY_KIND.get(kind, "official_api")
        default_label = _DEFAULT_LABEL_BY_KIND.get(kind)
        return normalize_raw_job(
            raw,
            extra_secrets=secrets,
            max_raw_bytes=self.max_raw_bytes,
            max_description_chars=self.max_description_chars,
            target_timezone=self.target_timezone,
            default_origin=default_origin,
            default_source_label=default_label,
        )
