"""Task 14 — lightweight local snapshots of volatile posts/captions/counts.

A snapshot is taken at discovery and written once, never overwritten:
if the tweet is deleted or the Reel is edited later, the snapshot still
holds the original text, caption, and counts. Snapshots live as flat
JSON files under ``<data>/snapshots/<packet_id>.json``.
"""

from __future__ import annotations

import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow


class SnapshotStore:
    """Write-once JSON snapshots, keyed by packet id."""

    def __init__(self, base: str | None = None):
        from mittified_monitor.core.models import data_dir

        self.dir = os.path.join(base or data_dir(), "snapshots")
        os.makedirs(self.dir, exist_ok=True)

    def _path(self, packet_id: str) -> str:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in packet_id)
        return os.path.join(self.dir, f"{safe}.json")

    def capture(self, packet: AssetPacket, now: str | None = None) -> str:
        """Write the snapshot unless it already exists; return its path."""
        path = self._path(packet.packet_id)
        if os.path.exists(path):
            return path  # write-once: the first capture is the truth
        record = to_dict(packet)
        record["snapshot_at"] = now or utcnow()
        record["snapshot_kind"] = "discovery"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
        return path

    def read(self, packet_id: str) -> dict | None:
        path = self._path(packet_id)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return json.load(f)
