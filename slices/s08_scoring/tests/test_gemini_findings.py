"""Tests: Gemini Web finding recorder (tasks 78, 99).

Fixture-only: fictional bookmarks/findings in a tmp data dir. No
network, no AI calls — the summary is human-supplied input.
"""

import pytest

from mittified_monitor.core.models import from_dict, AssetPacket
from mittified_monitor.core.store import JsonlStore
from s02_sweep.fallback import BookmarkQueue
from s08_scoring.evidence import classify_packet_evidence
from s08_scoring.gemini_findings import record_gemini_finding

URL = "https://www.example.com/reel/alpha001"


def _enqueue(base, handle="creator_alpha", surface="instagram"):
    return BookmarkQueue(base=base).enqueue(URL, handle, surface,
                                            "login wall")


def _packets(base):
    return [from_dict(AssetPacket, r)
            for r in JsonlStore("packets", base=base).read_all()]


def test_confirmed_finding_writes_finding_resolves_and_packets(tmp_path):
    base = str(tmp_path)
    item = _enqueue(base)

    result = record_gemini_finding(
        base=base, item_id=item["item_id"], verdict="confirmed",
        summary="Creator says the feud is over and shows the messages.",
        submitted_by="zubair",
        receipts=["https://www.example.com/screenshot1"])

    assert result["packet_id"] == f"pkt-gemini-{item['item_id']}"
    finding = result["finding"]
    assert finding["verdict"] == "confirmed"
    assert finding["submitted_by"] == "zubair"
    assert finding["receipts"] == ["https://www.example.com/screenshot1"]
    assert finding["bookmark_url"] == URL
    # Bookmark resolved: it stops being exported.
    assert BookmarkQueue(base=base).open_items() == []
    # Packet: human summary, rumor-level evidence, never a receipt.
    packets = _packets(base)
    assert len(packets) == 1
    packet = packets[0]
    assert packet.source_url == URL
    assert packet.platform == "instagram"
    assert packet.creator_handle == "creator_alpha"
    assert packet.text.startswith("Creator says the feud is over")
    assert packet.metrics["origin"] == "gemini_web_human_reading"
    assert packet.metrics["evidence"] == "rumor"
    assert classify_packet_evidence(packet) == "rumor"


def test_non_confirmed_verdicts_write_no_packet(tmp_path):
    base = str(tmp_path)
    for verdict in ("unconfirmed", "dead", "not_a_story"):
        item = _enqueue(base, handle=f"creator_{verdict}")
        result = record_gemini_finding(
            base=base, item_id=item["item_id"], verdict=verdict,
            summary="Could not verify.", submitted_by="zubair")
        assert result["packet_id"] is None
    assert _packets(base) == []
    assert len(JsonlStore("gemini_findings", base=base).read_all()) == 3


def test_unknown_item_refused(tmp_path):
    with pytest.raises(ValueError, match="no open bookmark"):
        record_gemini_finding(
            base=str(tmp_path), item_id="bm-00000000", verdict="confirmed",
            summary="x", submitted_by="zubair")


def test_duplicate_finding_refused_and_no_second_packet(tmp_path):
    base = str(tmp_path)
    item = _enqueue(base)
    record_gemini_finding(base=base, item_id=item["item_id"],
                          verdict="confirmed", summary="Real post.",
                          submitted_by="zubair")
    with pytest.raises(ValueError, match="already recorded"):
        record_gemini_finding(base=base, item_id=item["item_id"],
                              verdict="confirmed", summary="Real post.",
                              submitted_by="zubair")
    assert len(_packets(base)) == 1


def test_bad_verdict_empty_summary_missing_submitter_refused(tmp_path):
    base = str(tmp_path)
    item = _enqueue(base)
    with pytest.raises(ValueError, match="unknown verdict"):
        record_gemini_finding(base=base, item_id=item["item_id"],
                              verdict="maybe", summary="x",
                              submitted_by="zubair")
    with pytest.raises(ValueError, match="non-empty"):
        record_gemini_finding(base=base, item_id=item["item_id"],
                              verdict="confirmed", summary="  ",
                              submitted_by="zubair")
    with pytest.raises(ValueError, match="submitter"):
        record_gemini_finding(base=base, item_id=item["item_id"],
                              verdict="confirmed", summary="x",
                              submitted_by="  ")
    # Nothing was recorded on any refusal.
    assert JsonlStore("gemini_findings", base=base).read_all() == []
    assert BookmarkQueue(base=base).open_items()
