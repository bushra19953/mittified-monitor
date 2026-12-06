"""Tests for ingest.py — tasks 5 + 10 (flat JSONL, text-first)."""

from mittified_monitor.core.store import JsonlStore
from feeds import FeedItem
from ingest import ingest_items, packet_id_for


def _items():
    return [
        FeedItem(guid="g1", url="https://example.invalid/p/1", title="one",
                 text="first text", published_at="2026-12-01T10:00:00+00:00",
                 reply_count=4, creator_handle=""),
        FeedItem(guid="g2", url="https://example.invalid/p/2", title="two",
                 text="second text", reply_count=None),
        FeedItem(guid="g3", url="", title="no url", text="unattributable"),
    ]


def test_ingest_writes_attributed_packets(tmp_path):
    store = JsonlStore("packets", base=str(tmp_path))
    packets = ingest_items(_items(), "news", store=store, now="2026-12-06T00:00:00Z")
    assert len(packets) == 2  # the URL-less item is skipped
    p = packets[0]
    assert p.source_url == "https://example.invalid/p/1"
    assert p.captured_at == "2026-12-06T00:00:00Z"
    assert p.creator_handle == ""
    assert p.platform == "news"
    assert p.kind == "post"
    assert p.text == "first text"
    assert p.metrics == {"reply_count": 4}
    assert packets[1].metrics == {}
    rows = store.read_all()
    assert len(rows) == 2
    assert rows[0]["packet_id"] == p.packet_id


def test_packet_ids_are_stable_and_content_derived():
    assert packet_id_for("news", "g1", "https://example.invalid/p/1") == \
        packet_id_for("news", "g1", "https://example.invalid/p/1")
    assert packet_id_for("news", "g1", "https://example.invalid/p/1") != \
        packet_id_for("x", "g1", "https://example.invalid/p/1")


def test_text_is_truncated_to_the_cap(tmp_path):
    store = JsonlStore("packets", base=str(tmp_path))
    long_text = "x" * 5000
    item = FeedItem(guid="g9", url="https://example.invalid/p/9", text=long_text)
    packets = ingest_items([item], "news", store=store, max_text_chars=100)
    assert len(packets[0].text) == 100


def test_default_store_is_flat_jsonl_under_data_dir():
    packets = ingest_items(
        [FeedItem(guid="g1", url="https://example.invalid/p/1", text="t")],
        "news", now="2026-12-06T00:00:00Z")
    assert len(packets) == 1
    # MITTIFIED_DATA is tmp-isolated by conftest; read the file back.
    import os
    from mittified_monitor.core.models import data_dir
    path = os.path.join(data_dir(), "packets.jsonl")
    assert os.path.exists(path)
    assert "example.invalid/p/1" in open(path, encoding="utf-8").read()
