"""Code-enforced per-source ingestion method and kill-switch policy (ADR-040 / ADR-046)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.errors import PolicyViolationError

IngestionMethod = Literal[
    "official_api",
    "public_fetch",
    "public_api",
    "user_capture",
    "manual_csv",
]
SharingPolicy = Literal["full", "minimal_facts", "none"]
PolicyOrigin = Literal["official_api", "user_capture", "manual_csv"]

_BACKEND_ROOT = Path(__file__).resolve().parents[2]


class SourcePolicyEntry(BaseModel):
    """Typed declarative compliance contract for one platform or job-source kind."""

    model_config = ConfigDict(extra="forbid")

    allowed_methods: list[IngestionMethod] = Field(default_factory=list)
    refused_methods: dict[str, str] = Field(default_factory=dict)
    sharing: SharingPolicy
    origin: PolicyOrigin | None = None
    default_source_label: str | None = None
    domains: list[str] = Field(default_factory=list)
    job_url_path_prefixes: list[str] = Field(default_factory=list)
    terms_url: str
    terms_reviewed_on: str
    kill_switch: bool = False
    notes: str = ""


class SourcePolicyFile(BaseModel):
    """Root schema of backend/config/source_policy.json."""

    model_config = ConfigDict(extra="forbid")

    sources: dict[str, SourcePolicyEntry]


def canonicalize_policy_key(source: str) -> str:
    """Map concrete board/feed names (e.g. greenhouse:stripe, adzuna_in) to policy keys."""
    cleaned = source.strip().lower()
    if ":" in cleaned:
        prefix, _ = cleaned.split(":", 1)
        return prefix.strip()
    if cleaned.startswith("adzuna_"):
        return "adzuna"
    return cleaned


class SourcePolicy:
    """Enforces per-source allowed methods, refusals, and kill switches in ingestion paths."""

    def __init__(
        self,
        entries: dict[str, SourcePolicyEntry],
        *,
        disabled_sources: Iterable[str] = (),
    ) -> None:
        self._entries = {k.strip().lower(): v for k, v in entries.items()}
        self._disabled_sources = {
            canonicalize_policy_key(item) for item in disabled_sources if item.strip()
        }

    @classmethod
    def load(
        cls,
        settings: Settings | None = None,
        *,
        config_path: Path | None = None,
        disabled_sources: Iterable[str] | None = None,
    ) -> SourcePolicy:
        """Load source_policy.json and combine any environment kill-switch overrides."""
        resolved_path = config_path
        if resolved_path is None:
            raw_path = (
                settings.source_policy_config_path
                if settings is not None
                else "config/source_policy.json"
            )
            resolved_path = Path(raw_path)
            if not resolved_path.is_absolute():
                resolved_path = _BACKEND_ROOT / resolved_path

        if not resolved_path.exists():
            raise FileNotFoundError(f"Source policy config not found: {resolved_path}")

        loaded_raw = json.loads(resolved_path.read_text(encoding="utf-8"))
        parsed = SourcePolicyFile.model_validate(loaded_raw)

        overrides: list[str] = []
        if settings is not None and settings.source_policy_disabled_sources:
            overrides.extend(settings.source_policy_disabled_sources.split(","))
        if disabled_sources is not None:
            overrides.extend(disabled_sources)

        return cls(parsed.sources, disabled_sources=overrides)

    def get(self, source: str) -> SourcePolicyEntry | None:
        """Look up a policy entry by source/platform key or return None."""
        cleaned = source.strip().lower()
        if cleaned in self._entries:
            return self._entries[cleaned]
        canon = canonicalize_policy_key(cleaned)
        return self._entries.get(canon)

    def match_host(self, host: str) -> tuple[str, SourcePolicyEntry] | None:
        """Resolve a URL hostname (case-insensitive) to a matching platform policy entry."""
        clean = (host or "").strip().lower().rstrip(".")
        if not clean:
            return None
        for key, entry in self._entries.items():
            for domain in entry.domains:
                d = domain.strip().lower().rstrip(".")
                if d and (clean == d or clean.endswith(f".{d}")):
                    return key, entry
        return None

    def all_entries(self) -> dict[str, SourcePolicyEntry]:
        """Return shallow copy of configured policy entries."""
        return dict(self._entries)

    def is_kill_switched(self, source: str) -> bool:
        """Return True when source's kill_switch is True or overridden in env."""
        canon = canonicalize_policy_key(source)
        entry = self._entries.get(canon)
        return bool((entry is not None and entry.kill_switch) or (canon in self._disabled_sources))

    def require(self, source: str, method: str) -> SourcePolicyEntry:
        """Verify that `source` is permitted to run `method`, failing closed otherwise."""
        cleaned = source.strip().lower()
        canon = cleaned if cleaned in self._entries else canonicalize_policy_key(cleaned)
        norm_method = method.strip().lower()

        entry = self._entries.get(canon)
        if entry is None:
            raise PolicyViolationError(
                f"Source '{canon}' has no registered policy entry.",
                details={"source": canon, "method": norm_method, "reason": "unlisted_source"},
            )

        if entry.kill_switch or canon in self._disabled_sources:
            raise PolicyViolationError(
                f"Source '{canon}' is disabled by policy kill switch.",
                details={"source": canon, "method": norm_method, "reason": "kill_switch_enabled"},
            )

        if norm_method in entry.refused_methods:
            reason = entry.refused_methods[norm_method]
            raise PolicyViolationError(
                f"Method '{norm_method}' is refused for '{canon}': {reason}",
                details={"source": canon, "method": norm_method, "reason": reason},
            )

        if norm_method not in entry.allowed_methods:
            reason = f"method '{norm_method}' is not in allowed_methods"
            raise PolicyViolationError(
                f"Method '{norm_method}' is not permitted for '{canon}'.",
                details={"source": canon, "method": norm_method, "reason": reason},
            )

        return entry
