"""Tests for task 48 — polling-attention shifting."""

from datetime import datetime, timedelta, timezone

import pytest

from s05_spillover.attention import shift_attention
from s05_spillover.textutil import to_iso


def _ledger(entries):
    now = datetime.now(timezone.utc)
    out = []
    for platform, hours_ago, story in entries:
        out.append({
            "platform": platform,
            "story_id": story,
            "at": to_iso(now - timedelta(hours=hours_ago)),
        })
    return out


def test_fast_surface_gets_20_min_interval():
    ledger = _ledger(
        [("instagram", 1, "s1"), ("instagram", 2, "s2"), ("instagram", 3, "s3"),
         ("instagram", 4, "s4"), ("instagram", 5, "s5"), ("instagram", 6, "s6"),
         ("x", 1, "s7"), ("x", 2, "s8")]
    )
    result = shift_attention(ledger, window_days=7)
    assert result["instagram"]["poll_interval_min"] == 20
    assert result["instagram"]["first_break_rate"] == pytest.approx(0.75)
    assert result["x"]["poll_interval_min"] == 20  # 2/8 = 0.25, at the fast bar
    assert result["youtube"]["poll_interval_min"] == 1440  # no breaks: backed off
    assert "fast polling" in result["instagram"]["reason"]


def test_empty_ledger_is_baseline_for_everyone():
    result = shift_attention([])
    assert all(v["poll_interval_min"] == 90 for v in result.values())
    assert all(v["first_break_rate"] == 0.0 for v in result.values())
    assert sum(v["budget_share"] for v in result.values()) == pytest.approx(1.0, abs=0.01)


def test_budget_shares_sum_to_one_and_favour_breakers():
    ledger = _ledger(
        [("instagram", 1, "s1"), ("instagram", 2, "s2"), ("x", 1, "s3")]
    )
    result = shift_attention(ledger, window_days=7)
    total = sum(v["budget_share"] for v in result.values())
    assert total == pytest.approx(1.0, abs=0.01)
    assert result["instagram"]["budget_share"] > result["youtube"]["budget_share"]


def test_old_breaks_age_out_of_the_window():
    ledger = _ledger([("instagram", 24 * 10, "s-old")])  # 10 days ago
    result = shift_attention(ledger, window_days=7)
    assert result["instagram"]["first_breaks"] == 0
    assert result["instagram"]["poll_interval_min"] == 90


def test_malformed_ledger_entries_are_skipped():
    ledger = [{"platform": "instagram"}, {"platform": "x", "at": "not-a-date"}]
    result = shift_attention(ledger, window_days=7)
    assert result["instagram"]["first_breaks"] == 0
