"""Task 20 — untouched raw backup alongside every trimmed working copy.

For every kept evidence clip the exact bytes as received are stored once
under ``<data>/raw/<packet_id><ext>`` and never overwritten or trimmed.
A sha256 manifest entry lets anyone prove later that the backup is
byte-identical to what was captured. The working (trimmed) copy lives
elsewhere; this module only guards the original.
"""

from __future__ import annotations

import hashlib
import os

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore


class RawBackupStore:
    """Write-once raw evidence backups with sha256 verification."""

    def __init__(self, base: str | None = None):
        from mittified_monitor.core.models import data_dir

        self.dir = os.path.join(base or data_dir(), "raw")
        os.makedirs(self.dir, exist_ok=True)
        self._manifest = JsonlStore("raw_backup_manifest", base or data_dir())

    def _path(self, packet_id: str, ext: str) -> str:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in packet_id)
        if not ext.startswith("."):
            ext = "." + ext
        return os.path.join(self.dir, f"{safe}{ext}")

    def store(self, packet_id: str, raw_bytes: bytes, ext: str = ".bin",
              now: str | None = None) -> str:
        """Store raw bytes once. Raises ``FileExistsError`` on a second store."""
        path = self._path(packet_id, ext)
        if os.path.exists(path):
            raise FileExistsError(
                f"raw backup for {packet_id!r} already exists — "
                "untouched originals are never overwritten"
            )
        with open(path, "wb") as f:
            f.write(raw_bytes)
        self._manifest.append({
            "packet_id": packet_id,
            "path": path,
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "bytes": len(raw_bytes),
            "stored_at": now or utcnow(),
        })
        return path

    def verify(self, packet_id: str) -> bool:
        """True when the stored bytes still match the manifest hash."""
        entries = [e for e in self._manifest.read_all()
                   if e.get("packet_id") == packet_id]
        if not entries:
            return False
        entry = entries[-1]
        path = entry["path"]
        if not os.path.exists(path):
            return False
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        return digest == entry["sha256"]

    def read(self, packet_id: str) -> bytes | None:
        entries = [e for e in self._manifest.read_all()
                   if e.get("packet_id") == packet_id]
        if not entries or not os.path.exists(entries[-1]["path"]):
            return None
        with open(entries[-1]["path"], "rb") as f:
            return f.read()
