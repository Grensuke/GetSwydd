"""Protocols for resume binary storage and upload malware scanning."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ScanResult:
    """Result returned by an upload MalwareScanner hook."""

    clean: bool
    reason: str | None = None


class StorageBackend(Protocol):
    """Abstract binary object store keyed by opaque relative storage_key."""

    async def save(self, key: str, data: bytes) -> None:
        """Persist raw bytes at the given storage key."""
        ...

    async def open(self, key: str) -> bytes:
        """Read raw bytes stored at the given storage key."""
        ...

    async def delete(self, key: str) -> None:
        """Remove object at the given storage key (no-op if already missing)."""
        ...

    async def exists(self, key: str) -> bool:
        """Return True if the object exists in storage."""
        ...


class MalwareScanner(Protocol):
    """Hook interface for scanning uploaded binaries prior to storage."""

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        """Return clean=True if safe to store, otherwise clean=False and reason."""
        ...


class NoOpMalwareScanner:
    """Default dev scanner approving uploads when no AV daemon is attached."""

    async def scan(self, data: bytes, content_type: str) -> ScanResult:
        """Accept uploaded bytes cleanly in development."""
        del data, content_type
        return ScanResult(clean=True)
