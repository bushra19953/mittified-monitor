"""Tests for task 49 — accusation-phrase comment spikes."""

from s05_spillover.tests.helpers import load_comments
from s05_spillover.comment_spikes import detect_spikes, scan_sections


def test_spikes_detected_for_fake_suboot_views_k_liye():
    data = load_comments()
    spikes = detect_spikes(data["current_alpha"], data["baseline_alpha"])
    by_phrase = {s.phrase: s for s in spikes}
    assert set(by_phrase) == {"fake", "suboot", "views k liye"}
    assert by_phrase["fake"].ratio == 5.0       # 0.5 current vs 0.1 baseline
    assert by_phrase["fake"].current_count == 5
    assert by_phrase["suboot"].ratio == 3.0     # emerged from a zero baseline
    assert by_phrase["views k liye"].ratio == 3.0
    assert spikes[0].phrase == "fake"           # sorted highest ratio first


def test_scripted_below_minimum_count_is_not_a_spike():
    data = load_comments()
    spikes = detect_spikes(data["current_alpha"], data["baseline_alpha"])
    assert "scripted" not in {s.phrase for s in spikes}  # only 2 current comments


def test_no_spike_when_current_matches_baseline():
    data = load_comments()
    assert detect_spikes(data["baseline_alpha"], data["baseline_alpha"]) == []


def test_rival_handle_as_phrase():
    current = [
        {"author": "fan_1", "text": "rival_gamma is here", "platform": "x",
         "section_url": "https://x.example.com/s/1", "at": "2026-12-05T10:00:00+00:00"},
        {"author": "fan_2", "text": "rival_gamma again", "platform": "x",
         "section_url": "https://x.example.com/s/1", "at": "2026-12-05T10:01:00+00:00"},
        {"author": "fan_3", "text": "rival_gamma spotted", "platform": "x",
         "section_url": "https://x.example.com/s/1", "at": "2026-12-05T10:02:00+00:00"},
        {"author": "fan_4", "text": "nice post", "platform": "x",
         "section_url": "https://x.example.com/s/1", "at": "2026-12-05T10:03:00+00:00"},
    ]
    spikes = detect_spikes(current, [], rival_handles=("rival_gamma",))
    assert len(spikes) == 1
    assert spikes[0].phrase == "rival_gamma"


def test_scan_sections_reports_per_section():
    data = load_comments()
    result = scan_sections(
        {"alpha": data["current_alpha"], "beta": data["baseline_alpha"]},
        {"alpha": data["baseline_alpha"], "beta": data["baseline_alpha"]},
    )
    assert len(result["alpha"]) == 3
    assert result["beta"] == []


def test_empty_comments_never_spike():
    assert detect_spikes([], []) == []
