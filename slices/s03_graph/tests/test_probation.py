"""Tests for probation.py — tasks 29 (14-day probation) and 30
(graduation after two independent spikes; demotion after five sub-median
uploads)."""

from s03_graph.baselines import Baseline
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
    entry = wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    assert entry is not None
    assert entry.status == "probation"
    assert entry.expires_at.startswith("2026-12-20T00:00:00")  # T0 + 14 days
    # No spike, no probation.
    assert wl.place("quiet", views=500, subscribers=15_000, in_roster=False, at=T0, region="PK") is None
    # Roster members are covered by the graph, not probation (task 29).
    assert wl.place("rostered", views=120_000, subscribers=15_000, in_roster=True, at=T0, region="PK") is None
    # Second place() on the same node returns the existing entry.
    assert wl.place("rising", views=200_000, subscribers=15_000, in_roster=False, at=T0, region="PK") is entry


def test_graduation_needs_two_independent_spikes():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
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
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    for _ in range(4):
        assert wl.record_upload("rising", views=1_500, baseline_median_views=2_000) == "probation"
    assert wl.record_upload("rising", views=1_500, baseline_median_views=2_000) == "demoted"
    assert wl.entries["rising"].status == "demoted"


def test_at_median_upload_resets_streak():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    for _ in range(4):
        wl.record_upload("rising", views=1_500, baseline_median_views=2_000)
    assert wl.record_upload("rising", views=2_500, baseline_median_views=2_000) == "probation"
    assert wl.entries["rising"].sub_median_streak == 0


def test_expiry_after_14_days():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    assert wl.expire("2026-12-19T00:00:00+00:00") == []  # day 13: still live
    assert wl.expire(T15D) == ["rising"]
    assert wl.entries["rising"].status == "expired"


def test_save_load_round_trip(tmp_path):
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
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


# --- task 29: Desi (PK/IN) qualifier -----------------------------------------

def test_place_rejects_non_desi_outsider():
    wl = ProbationWatchlist()
    # Same spike that places a Desi creator must NOT place a non-Desi one.
    assert wl.place("outsider_us", views=120_000, subscribers=15_000,
                    in_roster=False, at=T0, region="US") is None
    assert wl.place("outsider_uk", views=120_000, subscribers=15_000,
                    in_roster=False, at=T0, region="UK") is None
    # Unknown / unspecified region never places either.
    assert wl.place("outsider_na", views=120_000, subscribers=15_000,
                    in_roster=False, at=T0, region=None) is None
    assert wl.place("outsider_blank", views=120_000, subscribers=15_000,
                    in_roster=False, at=T0, region="") is None
    assert wl.entries == {}


def test_place_accepts_desi_region_forms():
    wl = ProbationWatchlist()
    for i, region in enumerate(["PK", "pk", "Pakistan", "IN", "in", "India", "PK/IN"]):
        entry = wl.place(f"desi_{i}", views=120_000, subscribers=15_000,
                         in_roster=False, at=T0, region=region)
        assert entry is not None, region
        assert entry.region == region.strip()
    assert len(wl.entries) == 7


# --- task 26: MAD decides the demotion ---------------------------------------

def test_mad_severe_flop_counts_double_toward_demotion():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    # Median 2000, MAD 100: 1500 views is z=-5.0 (severe) -> counts double.
    tight = Baseline(median_views=2000.0, mad_views=100.0, n=20)
    assert wl.record_upload("rising", 1500, 2000, baseline=tight) == "probation"
    assert wl.entries["rising"].sub_median_streak == 2
    assert wl.record_upload("rising", 1500, 2000, baseline=tight) == "probation"
    assert wl.entries["rising"].sub_median_streak == 4
    # Third severe flop: streak 6 >= 5 -> demoted after 3 uploads, not 5.
    assert wl.record_upload("rising", 1500, 2000, baseline=tight) == "demoted"


def test_mad_wide_spread_flop_counts_single():
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False, at=T0, region="PK")
    # Same median 2000 and same 1500-view upload, but MAD 1000: z=-0.5,
    # not severe -> the decision changes with MAD input alone.
    wide = Baseline(median_views=2000.0, mad_views=1000.0, n=20)
    assert wl.record_upload("rising", 1500, 2000, baseline=wide) == "probation"
    assert wl.entries["rising"].sub_median_streak == 1
    # And a mild sub-median upload (z=-1) counts single even on a tight MAD.
    tight = Baseline(median_views=2000.0, mad_views=100.0, n=20)
    assert wl.record_upload("rising", 1900, 2000, baseline=tight) == "probation"
    assert wl.entries["rising"].sub_median_streak == 2
