"""Task 20 tests — untouched raw backups."""

import pytest

from raw_backup import RawBackupStore

RAW = b"\x00\x01\x02original evidence bytes"


def test_store_verify_read_round_trip(tmp_path):
    store = RawBackupStore(base=str(tmp_path))
    path = store.store("pkt-alpha-001", RAW, ext=".mp4",
                       now="2026-12-01T08:00:00+00:00")
    assert path.endswith("pkt-alpha-001.mp4")
    assert store.verify("pkt-alpha-001") is True
    assert store.read("pkt-alpha-001") == RAW


def test_second_store_refuses_overwrite(tmp_path):
    store = RawBackupStore(base=str(tmp_path))
    store.store("pkt-alpha-001", RAW)
    with pytest.raises(FileExistsError, match="never overwritten"):
        store.store("pkt-alpha-001", b"different bytes")


def test_tampered_backup_fails_verification(tmp_path):
    store = RawBackupStore(base=str(tmp_path))
    path = store.store("pkt-alpha-001", RAW)
    with open(path, "wb") as f:
        f.write(b"tampered")
    assert store.verify("pkt-alpha-001") is False


def test_verify_unknown_packet_is_false(tmp_path):
    store = RawBackupStore(base=str(tmp_path))
    assert store.verify("pkt-nope") is False
    assert store.read("pkt-nope") is None
