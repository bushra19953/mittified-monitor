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


def _flood(text, n=15):
    return [
        {"author": f"fan_{i}", "text": text, "platform": "youtube",
         "section_url": "https://www.youtube.com/watch?v=FAKE0001",
         "at": f"2026-12-05T10:{i:02d}:00+00:00"}
        for i in range(n)
    ]


def test_saboot_variant_flood_spikes_like_suboot_flood():
    # Task 49 fix (verifier probe): 15x "saboot dikhao" used to yield
    # 0 spikes while the identical "suboot dikhao" flood spiked at 15.0.
    suboot = detect_spikes(_flood("suboot dikhao"), [])
    saboot = detect_spikes(_flood("saboot dikhao"), [])
    assert {s.phrase: s for s in suboot}["suboot"].ratio == 15.0
    assert {s.phrase: s for s in saboot}["suboot"].ratio == 15.0
    assert {s.phrase: s for s in saboot}["suboot"].current_count == 15


def test_sabot_and_fek_variant_floods_spike_too():
    sabot = detect_spikes(_flood("sabot dikhao, full clip kahan hai"), [])
    assert {s.phrase for s in sabot} == {"suboot"}
    fek = detect_spikes(_flood("yeh fek video hai"), [])
    assert {s.phrase for s in fek} == {"fake"}


def test_variant_flood_still_needs_minimum_count():
    assert detect_spikes(_flood("saboot dikhao", n=2), []) == []
