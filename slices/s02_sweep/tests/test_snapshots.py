"""Task 14 tests — write-once snapshots."""

from mittified_monitor.core.models import AssetPacket
from snapshots import SnapshotStore


def _packet():
    return AssetPacket(
        packet_id="pkt-alpha-001",
        source_url="https://www.example.com/watch?v=alpha001",
        captured_at="2026-12-01T08:00:00+00:00",
        creator_handle="creator_alpha",
        platform="youtube",
        kind="post",
        text="original caption",
        metrics={"views": 12000},
    )


def test_capture_and_read(tmp_path):
    store = SnapshotStore(base=str(tmp_path))
    path = store.capture(_packet(), now="2026-12-01T08:00:00+00:00")
    record = store.read("pkt-alpha-001")
    assert record is not None
    assert record["text"] == "original caption"
    assert record["metrics"]["views"] == 12000
    assert record["snapshot_at"] == "2026-12-01T08:00:00+00:00"
    assert path.endswith("pkt-alpha-001.json")


def test_capture_is_write_once(tmp_path):
    store = SnapshotStore(base=str(tmp_path))
    store.capture(_packet())
    edited = _packet()
    edited.text = "edited caption after the fact"
    edited.metrics = {"views": 99999}
    store.capture(edited)  # must not overwrite the first capture
    record = store.read("pkt-alpha-001")
    assert record["text"] == "original caption"
    assert record["metrics"]["views"] == 12000


def test_read_missing_returns_none(tmp_path):
    store = SnapshotStore(base=str(tmp_path))
    assert store.read("pkt-does-not-exist") is None
