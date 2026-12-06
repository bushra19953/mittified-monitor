"""Tests for the fix-3 wiring in run_gates_stage: comments inherit their
parent's cluster instead of being gated as standalone leads.

Runs against throwaway tmp dirs only — fixtures from tests.helpers,
no network, no real handles, no real data.
"""

from mittified_monitor.core.models import AssetPacket, to_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.gates import run_gates_stage


def _seed_packets(base: str, packets: list[AssetPacket]) -> None:
    store = JsonlStore("packets", base)
    for p in packets:
        store.append(to_dict(p))


def _read(base: str, name: str) -> list[dict]:
    return JsonlStore(name, base).read_all()


def _clip_and_comments() -> list[AssetPacket]:
    """One YouTube clip + two of its comments, NO entities anywhere.

    Without the fix the three packets form three singleton clusters:
    the clip is quarantined as an isolated single clip and each comment
    as no_primary_receipt_quarantine. With the fix they form one
    admitted cluster (the clip is the primary receipt).
    """
    clip = AssetPacket(
        packet_id="rss-0000000001",
        source_url="https://example.test/watch?v=FAKEVID0001",
        captured_at="2026-12-01T10:00:00+00:00",
        creator_handle="CreatorAlpha",
        platform="youtube",
        kind="clip",
        text="CreatorAlpha responds to CreatorBeta",
    )
    comments = [
        AssetPacket(
            packet_id=f"youtube-comment-{i}",
            source_url="https://example.test/watch?v=FAKEVID0001"
                       f"&lc=youtube-comment-{i}",
            captured_at="2026-12-01T12:00:00+00:00",
            creator_handle="FanOne" if i == 1 else "FanTwo",
            platform="youtube",
            kind="comment",
            text="a fan reply",
            metrics={"video_id": "FAKEVID0001"},
        )
        for i in (1, 2)
    ]
    return [clip, *comments]


def test_comments_join_parent_cluster_and_lead_is_admitted(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _clip_and_comments())
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["quarantined"] == 0
    assert result["blocked_reasons"] == {}
    assert result["leads_written"] == 1

    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["status"] == "new"
    assert leads[0]["blocked_reason"] == ""
    assert leads[0]["platforms"] == ["youtube"]

    rows = _read(base, "gated_stories")
    assert len(rows) == 1
    assert rows[0]["passed"] is True
    assert set(rows[0]["packet_ids"]) == {
        "rss-0000000001", "youtube-comment-1", "youtube-comment-2"}


def test_orphan_comment_still_gated_standalone(tmp_path):
    """A comment whose parent is NOT in the store stays standalone and
    is still quarantined — the fix never invents a parent."""
    base = str(tmp_path)
    orphan = AssetPacket(
        packet_id="youtube-comment-9",
        source_url="https://example.test/watch?v=MISSINGVID1&lc=youtube-comment-9",
        captured_at="2026-12-01T12:00:00+00:00",
        creator_handle="FanNine",
        platform="youtube",
        kind="comment",
        text="a reply to a missing video",
        metrics={"video_id": "MISSINGVID1"},
    )
    _seed_packets(base, [orphan])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["quarantined"] == 1
    assert result["blocked_reasons"] == {"no_primary_receipt_quarantine": 1}
    leads = _read(base, "leads")
    assert leads[0]["status"] == "quarantined"
    assert leads[0]["blocked_reason"] == "no_primary_receipt_quarantine"
