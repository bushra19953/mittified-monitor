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
