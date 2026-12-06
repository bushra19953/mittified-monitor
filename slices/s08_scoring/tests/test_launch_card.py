"""Tests: 1D Launch Card builder (task 77)."""

import pytest

from s08_scoring.launch_card import build_launch_card, pick_exhibits
from tests.helpers import clip, packet, rumor_post


def _card(**overrides):
    args = {
        "lead_id": "lead-1",
        "hook_line": "The receipt they said did not exist.",
        "exhibits": [{"url": "https://example.invalid/c1", "start_s": 1.0, "end_s": 5.0 - 0.5}],
        "khabri_gap_angle": "Viewers keep asking 'proof?' — no receipt shown yet.",
        "verbatim_text": "yeh suboot hai, dekh lo",
    }
    args.update(overrides)
    return build_launch_card(**args)


def test_valid_card_preserves_verbatim_exactly():
    card = _card(verbatim_text="  yeh suboot hai  \n")
    assert card.card_id == "lc-lead-1"
    assert card.lead_id == "lead-1"
    assert card.verbatim_text == "  yeh suboot hai  \n"  # never rewritten
    assert card.hook_line == "The receipt they said did not exist."
    assert len(card.exhibits) == 1


def test_hook_line_must_be_one_nonempty_line():
    with pytest.raises(ValueError):
        _card(hook_line="  ")
    with pytest.raises(ValueError):
        _card(hook_line="line one\nline two")


def test_exhibits_count_bounds():
    with pytest.raises(ValueError):
        _card(exhibits=[])
    with pytest.raises(ValueError):
        _card(exhibits=[{"url": f"https://example.invalid/{i}", "start_s": 0, "end_s": 1} for i in range(4)])


def test_exhibit_must_be_under_five_seconds():
    with pytest.raises(ValueError):
        _card(exhibits=[{"url": "https://example.invalid/c1", "start_s": 0, "end_s": 5.0}])
    with pytest.raises(ValueError):
        _card(exhibits=[{"url": "https://example.invalid/c1", "start_s": 2, "end_s": 1}])


def test_exhibit_needs_url():
    with pytest.raises(ValueError):
        _card(exhibits=[{"url": " ", "start_s": 0, "end_s": 1}])


def test_gap_angle_and_verbatim_required():
    with pytest.raises(ValueError):
        _card(khabri_gap_angle=" ")
    with pytest.raises(ValueError):
        _card(verbatim_text="   ")


def test_pick_exhibits_takes_earliest_primary_receipts():
    packets = [
        rumor_post("r1", at="2026-12-01T09:00:00+00:00"),
        clip("c2", url="https://example.invalid/c2", at="2026-12-01T11:00:00+00:00"),
        clip("c1", url="https://example.invalid/c1", at="2026-12-01T10:00:00+00:00"),
        clip("c3", url="https://example.invalid/c3", at="2026-12-01T12:00:00+00:00"),
        clip("c4", url="https://example.invalid/c4", at="2026-12-01T13:00:00+00:00"),
    ]
    exhibits = pick_exhibits(packets)
    assert [e["url"] for e in exhibits] == [
        "https://example.invalid/c1",
        "https://example.invalid/c2",
        "https://example.invalid/c3",
    ]
    assert all(e["end_s"] - e["start_s"] < 5.0 for e in exhibits)


def test_pick_exhibits_empty_without_receipts():
    assert pick_exhibits([rumor_post("r1")]) == []
