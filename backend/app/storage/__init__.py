"""Storage backend and malware scanning abstractions."""

from app.storage.base import MalwareScanner, NoOpMalwareScanner, ScanResult, StorageBackend
from app.storage.local import LocalDiskStorage

__all__ = [
    "LocalDiskStorage",
    "MalwareScanner",
    "NoOpMalwareScanner",
    "ScanResult",
    "StorageBackend",
]
