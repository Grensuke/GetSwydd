"""Abstract interface for all job-source adapters."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator, Sequence
from datetime import datetime

from app.jobs.models import NormalizedJob, RawJob
from app.jobs.normalize import normalize_raw_job


class JobSource(ABC):
    """Shared contract implemented by every job-source adapter."""

    source_name: str
    kind: str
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
    ) -> None:
        self.max_raw_bytes = max_raw_bytes
        self.max_description_chars = max_description_chars
        self.target_timezone = target_timezone
        self.last_fetch_complete = True
        self.last_fetch_warnings = []
        self.last_fetch_errors = []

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
        return normalize_raw_job(
            raw,
            extra_secrets=secrets,
            max_raw_bytes=self.max_raw_bytes,
            max_description_chars=self.max_description_chars,
            target_timezone=self.target_timezone,
        )
