"""Tests: task 97 weekly miss-audit. Fixture peer items only, no network."""

import json
import os

import pytest

from mittified_monitor.core.store import JsonlStore
from s10_learning.learning import Weights
from s10_learning.miss_audit import (
    PeerItem,
    apply_miss_report,
    audit_due,
    audit_misses,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _peers():
    with open(os.path.join(FIXTURES, "peer_coverage.json"), encoding="utf-8") as f:
        return [PeerItem(**item) for item in json.load(f)["items"]]


def test_miss_finds_uncovered_entities():
    report = audit_misses(
        our_lead_entities=["fixture creator alpha"],
        peer_items=_peers(),
        known_entities=["fixture creator alpha"],
        known_slang=[],
    )
    assert report.missed_items == 2  # beta/gamma story + delta story
    assert "fixture creator beta" in report.missed_creators
    assert "fixture creator gamma" in report.missed_creators
    assert "fixture creator delta" in report.missed_creators
    assert "fixture creator alpha" not in report.missed_creators


def test_miss_collects_slang_and_clusters():
    report = audit_misses([], _peers(), [], [])
    assert "fixture slang two" in report.missed_slang
    assert set(report.missed_clusters) == {"gaming", "rap", "civic"}


def test_no_miss_when_all_covered():
    peers = _peers()
    ours = [e for item in peers for e in item.entities]
    report = audit_misses(ours, peers, [], [])
    assert report.missed_items == 0
    assert report.missed_creators == []


def test_audit_due_weekly():
    assert audit_due("") is True
    assert audit_due("2026-12-05T00:00:00+00:00", "2026-12-05T12:00:00+00:00") is False
    assert audit_due("2026-11-28T00:00:00+00:00", "2026-12-05T12:00:00+00:00") is True
    assert audit_due("not-a-date") is True


def test_apply_feeds_learner_and_ledgers(tmp_path):
    report = audit_misses([], _peers(), [], [])
    w = Weights(path=str(tmp_path / "w.json"))
    cand = JsonlStore("miss_candidates", base=str(tmp_path))
    audit = JsonlStore("miss_audit", base=str(tmp_path))
    summary = apply_miss_report(w, report, candidate_store=cand, audit_store=audit)
    assert summary["missed_creators"] == 4
    assert w.get("slang:fixture slang one") == pytest.approx(1.15)
    assert len(cand.read_all()) == 4
    assert len(audit.read_all()) == 1
    assert audit.read_all()[0]["week_of"] == report.week_of


# --- Task 97 producer: peer_items built from the recorded store --------

def _packet(handle, text, platform="youtube", kind="clip",
            published="2026-12-01T10:00:00+00:00", url=""):
    return {
        "packet_id": f"pkt-{handle}-{abs(hash(text)) % 10**6}",
        "source_url": url or "https://example.invalid/" + handle,
        "captured_at": "2026-12-06T06:00:00+00:00",
        "creator_handle": handle, "platform": platform, "kind": kind,
        "text": text,
        "metrics": {"published": published},
    }


def test_build_peer_items_from_store_packets():
    from s10_learning.miss_audit import build_peer_items

    packets = [
        _packet("KHABRI 2.0", "Rajab Butt ANGRY REPLY to the actress"),
        _packet("@soomrosays", "Soomro Says on the big match",
                platform="instagram", kind="post",
                published="2026-12-02T10:00:00+00:00"),
        _packet("@duckybhai", "Ducky Bhai reacts to the GTA video",
                platform="tiktok"),
        _packet("RajabButt.pk", "Rajab Butt store drop",
                platform="facebook", kind="post"),
        _packet("Mitti Fied", "Our own Mittified short"),  # not a peer
        _packet("KHABRI 2.0", "a viewer comment", kind="comment"),  # not a story
    ]
    items = build_peer_items(packets)
    assert {i.peer for i in items} == {
        "Khabri 2.0", "Soomro Says", "Ducky", "Rajab"}
    assert len(items) == 4
    khabri = next(i for i in items if i.peer == "Khabri 2.0")
    assert "rajab" in khabri.entities and "butt" in khabri.entities
    assert khabri.published_at == "2026-12-01T10:00:00+00:00"


def test_write_peer_items_persists_and_dedupes(tmp_path):
    from s10_learning.miss_audit import write_peer_items

    base = str(tmp_path)
    store = JsonlStore("packets", base=base)
    store.append(_packet("KHABRI 2.0", "Rajab Butt ANGRY REPLY"))
    store.append(_packet("@duckybhai", "Ducky Bhai reacts"))
    first = write_peer_items(base)
    assert first == {"built": 2, "recorded": 2}
    assert len(JsonlStore("peer_items", base=base).read_all()) == 2
    second = write_peer_items(base)
    assert second == {"built": 2, "recorded": 0}
    assert len(JsonlStore("peer_items", base=base).read_all()) == 2


def test_write_peer_items_empty_store_writes_nothing(tmp_path):
    from s10_learning.miss_audit import write_peer_items

    assert write_peer_items(str(tmp_path)) == {"built": 0, "recorded": 0}
    assert JsonlStore("peer_items", base=str(tmp_path)).read_all() == []


def test_build_peer_items_grounds_entities_in_graph_names():
    """Task 97: with graph names given, entities are real recorded
    names (Rajab Butt), not bare title words (angry, reply)."""
    from s10_learning.miss_audit import build_peer_items

    items = build_peer_items(
        [_packet("KHABRI 2.0", "Rajab Butt ANGRY REPLY To This Actress!!")],
        known_entities=["Rajab Butt", "Ducky Bhai", "Iqra Kanwal"])
    assert len(items) == 1
    assert items[0].entities == ["Rajab Butt"]


def test_build_peer_items_falls_back_to_keywords_without_graph():
    from s10_learning.miss_audit import build_peer_items

    items = build_peer_items(
        [_packet("KHABRI 2.0", "Rajab Butt ANGRY REPLY To This Actress!!")])
    assert "rajab" in items[0].entities
    assert "angry" in items[0].entities  # fallback is keywords, labelled so
