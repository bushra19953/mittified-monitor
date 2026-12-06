"""Tests: task 95 lead_minutes / win-loss. Fixture timestamps only."""

import pytest

from s10_learning.learning import Weights
from s10_learning.race import (
    RaceRecord,
    is_breakout,
    lead_minutes,
    promote_first_surface,
    win_loss,
)


def _rec(comp_ts="2026-12-01T12:00:00+00:00", ours_ts="2026-12-01T10:00:00+00:00",
         comp_views=None, ours_views=None, first_surface="youtube"):
    return RaceRecord(story_id="S1", competitor="Khabri 2.0",
                      competitor_upload_ts=comp_ts, mittified_upload_ts=ours_ts,
                      competitor_views=comp_views, mittified_views=ours_views,
                      first_surface=first_surface)


def test_lead_minutes_positive_when_we_are_first():
    assert lead_minutes(_rec()) == pytest.approx(120.0)


def test_lead_minutes_negative_when_competitor_first():
    rec = _rec(comp_ts="2026-12-01T09:00:00+00:00")
    assert lead_minutes(rec) == pytest.approx(-60.0)


def test_lead_minutes_none_when_unpublished():
    assert lead_minutes(_rec(ours_ts="")) is None
    assert lead_minutes(_rec(comp_ts="")) is None


def test_win_loss_states():
    assert win_loss(_rec()) == "win"
    assert win_loss(_rec(comp_ts="2026-12-01T09:00:00+00:00")) == "loss"
    assert win_loss(_rec(comp_ts="")) == "uncontested"
    assert win_loss(_rec(ours_ts="")) == "pending"


def test_breakout_at_1_5x():
    rec = _rec(ours_views=90000)
    assert is_breakout(rec, 60000) is True
    assert is_breakout(rec, 60001) is False
    assert is_breakout(_rec(ours_views=None), 60000) is False
    assert is_breakout(_rec(ours_views=90000), 0) is False


def test_promote_first_surface_only_on_win(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    changes = promote_first_surface(w, _rec())
    assert changes["platform:youtube"][1] == pytest.approx(1.10)
    assert promote_first_surface(w, _rec(comp_ts="2026-12-01T09:00:00+00:00")) == {}


def test_promote_needs_first_surface(tmp_path):
    w = Weights(path=str(tmp_path / "w.json"))
    assert promote_first_surface(w, _rec(first_surface="")) == {}
