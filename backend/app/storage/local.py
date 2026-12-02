"""Local filesystem StorageBackend confined strictly under STORAGE_PATH."""

import asyncio
import os
import tempfile
from pathlib import Path


class LocalDiskStorage:
    """Persist uploaded resume binaries outside web roots with random UUID keys."""

    def __init__(self, root_dir: str | Path) -> None:
        self._root = Path(root_dir).resolve()

    def _resolve_key(self, key: str) -> Path:
        clean_key = key.lstrip("/\\")
        target = (self._root / clean_key).resolve()
        if not target.is_relative_to(self._root):
            raise ValueError("Invalid storage key path traversal attempt.")
        return target

    async def save(self, key: str, data: bytes) -> None:
        """Write binary payload atomically under root storage directory."""
        target = self._resolve_key(key)

        def _write() -> None:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_path_str = tempfile.mkstemp(
                prefix=f".{target.name}.",
                suffix=".tmp",
                dir=str(target.parent),
            )
            tmp_path = Path(tmp_path_str)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_path, target)
            except BaseException:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise

        await asyncio.to_thread(_write)

    async def open(self, key: str) -> bytes:
        """Load stored bytes for extraction or re-parsing."""
        target = self._resolve_key(key)
        return await asyncio.to_thread(target.read_bytes)

    async def delete(self, key: str) -> None:
        """Delete stored binary if present."""
        target = self._resolve_key(key)

        def _unlink() -> None:
            if target.exists():
                target.unlink()

        await asyncio.to_thread(_unlink)

    async def exists(self, key: str) -> bool:
        """Return True when the storage key exists on disk."""
        target = self._resolve_key(key)
        return await asyncio.to_thread(target.exists)
