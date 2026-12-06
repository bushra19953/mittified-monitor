"""Tests for probation.py — tasks 29 (14-day probation) and 30
(graduation after two independent spikes; demotion after five sub-median
uploads)."""

from s03_graph.probation import ProbationWatchlist, view_to_sub_ratio

T0 = "2026-12-06T00:00:00+00:00"
T12H = "2026-12-06T12:00:00+00:00"
T30H = "2026-12-07T06:00:00+00:00"   # T0 + 30h
T15D = "2026-12-21T00:00:00+00:00"   # T0 + 15 days


def test_view_to_sub_ratio():
    assert view_to_sub_ratio(120_000, 15_000) == 8.0
    assert view_to_sub_ratio(100, 0) == 0.0


def test_place_on_spike_outsider_only():
    wl = ProbationWatchlist()
    entry = wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    assert entry is not None
    assert entry.status == "probation"
    assert entry.expires_at.startswith("2026-12-20T00:00:00")  # T0 + 14 days
    # No spike, no probation.
    assert wl.place("quiet", views=500, subscribers=15_000, in_roster=False, at=T0) is None
    # Roster members are covered by the graph, not probation (task 29).
    assert wl.place("rostered", views=120_000, subscribers=15_000, in_roster=True, at=T0) is None
    # Second place() on the same node returns the existing entry.
    assert wl.place("rising", views=200_000, subscribers=15_000, in_roster=False, at=T0) is entry


def test_graduation_needs_two_independent_spikes():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    assert wl.record_spike("rising", "vid_1", T0) == "probation"
    # Same video spiking again is not independent.
    assert wl.record_spike("rising", "vid_1", T12H) == "probation"
    # Different video but inside 24h is not independent either.
    assert wl.record_spike("rising", "vid_2", T12H) == "probation"
    # Different video, 30h after the first spike: independent -> graduate.
    assert wl.record_spike("rising", "vid_2", T30H) == "graduated"
    assert wl.entries["rising"].status == "graduated"
    assert wl.record_spike("rising", "vid_3", T30H) == "unknown"  # closed


def test_demotion_after_five_sub_median_uploads():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    for _ in range(4):
        assert wl.record_upload("rising", views=1_500, baseline_median_views=2_000) == "probation"
    assert wl.record_upload("rising", views=1_500, baseline_median_views=2_000) == "demoted"
    assert wl.entries["rising"].status == "demoted"


def test_at_median_upload_resets_streak():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    for _ in range(4):
        wl.record_upload("rising", views=1_500, baseline_median_views=2_000)
    assert wl.record_upload("rising", views=2_500, baseline_median_views=2_000) == "probation"
    assert wl.entries["rising"].sub_median_streak == 0


def test_expiry_after_14_days():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    assert wl.expire("2026-12-19T00:00:00+00:00") == []  # day 13: still live
    assert wl.expire(T15D) == ["rising"]
    assert wl.entries["rising"].status == "expired"


def test_save_load_round_trip(tmp_path):
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0)
    wl.record_spike("rising", "vid_1", T0)
    wl.save(base=str(tmp_path))
    loaded = ProbationWatchlist.load(base=str(tmp_path))
    entry = loaded.entries["rising"]
    assert entry.spike_video_ids == ["vid_1"]
    assert entry.status == "probation"
    assert loaded.record_spike("rising", "vid_2", T30H) == "graduated"


def test_unknown_node_returns_unknown():
    wl = ProbationWatchlist()
    assert wl.record_spike("ghost", "vid_1", T0) == "unknown"
    assert wl.record_upload("ghost", 100, 1000) == "unknown"
