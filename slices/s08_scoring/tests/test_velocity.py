"""Tests: velocity measurement (FIX 4c) + its wiring into the stage.

Fixture-only: fictional leads/packets/clusters in tmp data dirs. No
network, no real handles, no real personal data.

What is proven here:
- the first-window arrival rate is measured from published dates
  (never captured_at), with undated packets counted, never guessed;
- the corpus baseline is median + MAD, and the ratio/z pair follows
  the same gates scoring._velocity_bonus applies (ratio >= 2.0,
  z >= 2.0) — a 2-packet first hour does NOT fire (z 1.0), a
  3-packet first hour DOES (ratio 3.0, z 2.0);
- the stage wires the measurement into derive_early_signals, so a
  fast story scores HIGHER than the same story scores without
  velocity, and the summary reports it;
- the view-delta path is a clean optional input: a measurable series
  supersedes the arrival proxy, an unmeasurable one falls back.
"""

from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import Cluster, Lead, to_dict
from mittified_monitor.core.store import JsonlStore

from s08_scoring.scoring import (
    EarlySignals,
    derive_early_signals,
    run_scoring_stage,
    score_story,
)
from s08_scoring.velocity import (
    FIRST_WINDOW_HOURS,
    first_window_rate,
    measure_arrival_velocities,
    measure_arrival_velocity,
    measure_view_velocities,
    measure_view_velocity,
    parse_published_time,
    robust_baseline,
)
from tests.helpers import clip, packet, rumor_post

T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _dated_clip(pid, at, url=None):
    """A receipt clip whose PUBLISHED date is ``at`` (metrics)."""
    return packet(pid, kind="clip", url=url or f"https://example.invalid/{pid}",
                  metrics={"published": _iso(at)})


def _seed(base, leads, packets, clusters=()):
    for p in packets:
        JsonlStore("packets", base=base).append(to_dict(p))
    for c in clusters:
        JsonlStore("clusters", base=base).append(to_dict(c))
    for lead in leads:
        JsonlStore("leads", base=base).append(to_dict(lead))


def _latest_leads(base):
    latest = {}
    for row in JsonlStore("leads", base=base).read_all():
        latest[row["lead_id"]] = row
    return latest


# --- published-date parsing ---------------------------------------------------

def test_parse_published_accepts_iso_and_rfc822():
    iso = packet("a", metrics={"published": "2026-12-01T10:00:00+00:00"})
    assert parse_published_time(iso) == T0
    rfc = packet("b", metrics={"published": "Tue, 01 Dec 2026 10:00:00 GMT"})
    assert parse_published_time(rfc) == T0


def test_parse_published_returns_none_when_missing_or_garbage():
    assert parse_published_time(packet("a")) is None
    assert parse_published_time(
        packet("b", metrics={"published": "not a date"})) is None
    assert parse_published_time(
        packet("c", metrics={"published": 12345})) is None


# --- first-window rate --------------------------------------------------------

def test_first_window_rate_counts_from_earliest_published():
    packets = [
        _dated_clip("a", T0),
        _dated_clip("b", T0 + timedelta(minutes=20)),
        _dated_clip("c", T0 + timedelta(hours=1)),   # window edge: in
        _dated_clip("d", T0 + timedelta(hours=5)),   # outside the window
    ]
    count, rate, dated, undated = first_window_rate(packets)
    assert count == 3
    assert rate == 3.0 / FIRST_WINDOW_HOURS
    assert dated == 4
    assert undated == 0


def test_first_window_rate_ignores_captured_at():
    # All four captured within minutes, published days apart: the
    # capture clock would call this a burst; the published clock does
    # not — only the first packet falls in the first hour.
    packets = [
        packet("a", kind="clip", url="https://example.invalid/a",
               metrics={"published": _iso(T0)},
               at="2026-12-06T01:31:00+00:00"),
        packet("b", kind="clip", url="https://example.invalid/b",
               metrics={"published": _iso(T0 + timedelta(days=2))},
               at="2026-12-06T01:32:00+00:00"),
    ]
    count, rate, dated, undated = first_window_rate(packets)
    assert count == 1
    assert rate == 1.0
    assert dated == 2
    assert undated == 0


def test_first_window_rate_counts_undated_packets():
    packets = [
        _dated_clip("a", T0),
        clip("b", url="https://example.invalid/b"),  # no published date
    ]
    count, rate, dated, undated = first_window_rate(packets)
    assert count == 1
    assert dated == 1
    assert undated == 1


def test_first_window_rate_empty_and_all_undated():
    assert first_window_rate([]) == (0, 0.0, 0, 0)
    assert first_window_rate([clip("a")]) == (0, 0.0, 0, 1)


# --- baseline -----------------------------------------------------------------

def test_robust_baseline_is_median_plus_mad():
    assert robust_baseline([1.0, 1.0, 1.0, 1.0, 3.0]) == (1.0, 0.0)
    assert robust_baseline([1.0, 2.0, 3.0, 4.0]) == (2.5, 1.0)
    assert robust_baseline([]) == (0.0, 0.0)


# --- arrival velocity: ratio / z / verdict -----------------------------------

def test_three_packets_in_first_hour_spikes():
    # Baseline median 1/hr, MAD 0 (the live corpus shape): rate 3 ->
    # ratio 3.0, z (3-1)/max(0, 1.0) = 2.0 -> spiking, bonus fires.
    v = measure_arrival_velocity("lead-x", [
        _dated_clip("a", T0),
        _dated_clip("b", T0 + timedelta(minutes=10)),
        _dated_clip("c", T0 + timedelta(minutes=20)),
    ], baseline_median=1.0, baseline_mad=0.0)
    assert v.first_window_count == 3
    assert v.first_window_rate_per_hour == 3.0
    assert v.velocity_ratio == 3.0
    assert v.velocity_z == 2.0
    assert v.verdict == "spiking"


def test_two_packets_in_first_hour_does_not_fire():
    # Ratio 2.0 clears the ratio gate, but z = (2-1)/1.0 = 1.0 fails
    # the z gate — the bonus must NOT fire on one packet above typical.
    # The verdict is still "rising" (ratio >= 1.5, s03 shape): rising
    # names the ratio, spiking names the pair that earns the bonus.
    v = measure_arrival_velocity("lead-x", [
        _dated_clip("a", T0),
        _dated_clip("b", T0 + timedelta(minutes=30)),
    ], baseline_median=1.0, baseline_mad=0.0)
    assert v.velocity_ratio == 2.0
    assert v.velocity_z == 1.0
    assert v.verdict == "rising"
    # ... and the scorer agrees: no velocity bonus on this pair.
    packets = [
        _dated_clip("a", T0),
        _dated_clip("b", T0 + timedelta(minutes=30)),
    ]
    assert score_story(
        packets,
        early=derive_early_signals(
            packets, velocity_ratio=v.velocity_ratio,
            velocity_z=v.velocity_z),
    ).velocity_bonus == 0.0


def test_typical_story_is_flat():
    v = measure_arrival_velocity("lead-x", [_dated_clip("a", T0)],
                                 baseline_median=1.0, baseline_mad=0.0)
    assert v.velocity_ratio == 1.0
    assert v.velocity_z == 0.0
    assert v.verdict == "flat"


def test_undated_lead_earns_no_velocity():
    v = measure_arrival_velocity("lead-x", [clip("a"), clip("b")],
                                 baseline_median=1.0, baseline_mad=0.0)
    assert v.velocity_ratio is None
    assert v.velocity_z is None
    assert v.verdict == "undated"


def test_no_baseline_earns_no_velocity():
    v = measure_arrival_velocity("lead-x", [_dated_clip("a", T0)],
                                 baseline_median=0.0, baseline_mad=0.0)
    assert v.velocity_ratio is None
    assert v.velocity_z is None
    assert v.verdict == "no_baseline"


def test_corpus_measurement_baseline_excludes_undated_leads():
    sets = {
        "lead-fast": [
            _dated_clip("a", T0),
            _dated_clip("b", T0 + timedelta(minutes=10)),
            _dated_clip("c", T0 + timedelta(minutes=20)),
        ],
        "lead-slow-1": [_dated_clip("d", T0)],
        "lead-slow-2": [_dated_clip("e", T0)],
        "lead-slow-3": [_dated_clip("f", T0)],
        "lead-undated": [clip("g")],
    }
    baseline, measured = measure_arrival_velocities(sets)
    assert baseline == {
        "median_rate_per_hour": 1.0, "mad": 0.0, "leads_measured": 4,
    }
    assert measured["lead-fast"].verdict == "spiking"
    assert measured["lead-fast"].velocity_ratio == 3.0
    assert measured["lead-slow-1"].verdict == "flat"
    assert measured["lead-undated"].verdict == "undated"


# --- the bonus actually fires on the measured pair ----------------------------

def test_measured_spike_raises_score_above_no_velocity():
    packets = [
        _dated_clip("a", T0),
        _dated_clip("b", T0 + timedelta(minutes=10)),
        _dated_clip("c", T0 + timedelta(minutes=20)),
    ]
    # The baseline needs the slow stories in it: rates [3, 1, 1] ->
    # median 1, MAD 0. A corpus of only the fast story would baseline
    # against itself (median 3) and measure nothing.
    baseline, measured = measure_arrival_velocities({
        "lead-x": packets,
        "lead-slow-1": [_dated_clip("s1", T0)],
        "lead-slow-2": [_dated_clip("s2", T0)],
    })
    assert baseline["median_rate_per_hour"] == 1.0
    v = measured["lead-x"]
    assert v.verdict == "spiking"
    without = score_story(packets)
    with_velocity = score_story(
        packets,
        early=derive_early_signals(
            packets, velocity_ratio=v.velocity_ratio, velocity_z=v.velocity_z),
    )
    assert without.velocity_bonus == 0.0
    assert with_velocity.velocity_bonus == 0.792  # 0.5 * log2(3)
    assert with_velocity.final_score > without.final_score
    assert with_velocity.final_score == 3.792  # snr 3.0 + 0.792


# --- stage wiring ---------------------------------------------------------------

def test_stage_scores_fast_story_above_its_no_velocity_score(tmp_path):
    """FIX 4c end to end: the stage measures velocity from the packets
    and the fast story's stored score beats the score the same packets
    earn with no velocity. The 2-in-first-hour story earns nothing
    (z gate), the slow stories earn nothing."""
    base = str(tmp_path)
    slow = [_dated_clip(f"s{i}", T0) for i in range(5)]
    fast = [
        _dated_clip("f1", T0),
        _dated_clip("f2", T0 + timedelta(minutes=10)),
        _dated_clip("f3", T0 + timedelta(minutes=20)),
    ]
    two = [
        _dated_clip("t1", T0),
        _dated_clip("t2", T0 + timedelta(minutes=30)),
    ]
    packets = slow + fast + two
    clusters = [
        Cluster(cluster_id="lead-fast", packet_ids=["f1", "f2", "f3"]),
        Cluster(cluster_id="lead-two", packet_ids=["t1", "t2"]),
    ] + [
        Cluster(cluster_id=f"lead-slow-{i}", packet_ids=[f"s{i}"])
        for i in range(5)
    ]
    leads = (
        [Lead(lead_id="lead-fast", title="Fast story"),
         Lead(lead_id="lead-two", title="Two in first hour")]
        + [Lead(lead_id=f"lead-slow-{i}", title=f"Slow {i}")
           for i in range(5)]
    )
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    latest = _latest_leads(base)
    # Baseline over 7 leads: rates [3, 2, 1, 1, 1, 1, 1] -> median 1, MAD 0.
    assert result["velocity_baseline"] == {
        "median_rate_per_hour": 1.0, "mad": 0.0, "leads_measured": 7,
    }
    assert result["leads_with_velocity_bonus"] == 1
    assert result["velocity_undated_leads"] == 0
    # Fast: snr 3.0 (3 clips, 0 rumors) + 0.792 velocity = 3.792.
    assert latest["lead-fast"]["score"] == 3.792
    # Same packets with no velocity score 3.0 — the bonus is the delta.
    assert score_story(fast).final_score == 3.0
    # Two in the first hour: ratio 2.0, z 1.0 -> no bonus; snr 2.0.
    assert latest["lead-two"]["score"] == 2.0
    # Slow singletons: snr 1.0, no bonus.
    assert all(latest[f"lead-slow-{i}"]["score"] == 1.0 for i in range(5))


def test_stage_velocity_rerun_is_stable(tmp_path):
    base = str(tmp_path)
    packets = [
        _dated_clip("f1", T0),
        _dated_clip("f2", T0 + timedelta(minutes=10)),
        _dated_clip("f3", T0 + timedelta(minutes=20)),
        _dated_clip("s1", T0),
        _dated_clip("s2", T0),
    ]
    clusters = [
        Cluster(cluster_id="lead-fast", packet_ids=["f1", "f2", "f3"]),
        Cluster(cluster_id="lead-slow-1", packet_ids=["s1"]),
        Cluster(cluster_id="lead-slow-2", packet_ids=["s2"]),
    ]
    leads = [Lead(lead_id="lead-fast", title="Fast"),
             Lead(lead_id="lead-slow-1", title="Slow 1"),
             Lead(lead_id="lead-slow-2", title="Slow 2")]
    _seed(base, leads, packets, clusters)

    first = run_scoring_stage(base=base)
    second = run_scoring_stage(base=base)

    assert first["leads_with_velocity_bonus"] == second["leads_with_velocity_bonus"] == 1
    assert first["avg_score"] == second["avg_score"]
    assert _latest_leads(base)["lead-fast"]["score"] == 3.792
    assert len(JsonlStore("leads", base=base).read_all()) == 3


def test_stage_counts_undated_leads_without_blocking_others(tmp_path):
    base = str(tmp_path)
    packets = [
        _dated_clip("f1", T0),
        _dated_clip("f2", T0 + timedelta(minutes=10)),
        _dated_clip("f3", T0 + timedelta(minutes=20)),
        _dated_clip("s1", T0),
        _dated_clip("s2", T0),
        clip("u1", url="https://example.invalid/u1"),  # undated
    ]
    clusters = [
        Cluster(cluster_id="lead-fast", packet_ids=["f1", "f2", "f3"]),
        Cluster(cluster_id="lead-slow-1", packet_ids=["s1"]),
        Cluster(cluster_id="lead-slow-2", packet_ids=["s2"]),
        Cluster(cluster_id="lead-undated", packet_ids=["u1"]),
    ]
    leads = [Lead(lead_id="lead-fast", title="Fast"),
             Lead(lead_id="lead-slow-1", title="Slow 1"),
             Lead(lead_id="lead-slow-2", title="Slow 2"),
             Lead(lead_id="lead-undated", title="Undated")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_with_velocity_bonus"] == 1
    assert result["velocity_undated_leads"] == 1
    assert _latest_leads(base)["lead-undated"]["score"] == 1.0  # no bonus


def test_early_by_lead_override_still_wins_over_measurement(tmp_path):
    """Precedence unchanged: a caller-supplied EarlySignals is never
    overwritten by the stage's own velocity measurement."""
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1"), rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "r1"])]
    leads = [Lead(lead_id="lead-1", title="Story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(
        base=base,
        early_by_lead={"lead-1": EarlySignals(
            velocity_ratio=4.0, velocity_z=3.0,
            surface_count=2, phase="claim")},
    )

    # snr 1.0 + 0.5 correlation + 1.0 velocity (supplied 4x, not the
    # measured arrival pair, which would be None — undated packets).
    assert result["avg_score"] == 2.5
    assert _latest_leads(base)["lead-1"]["score"] == 2.5
    assert result["leads_with_velocity_bonus"] == 0  # override, not measured


# --- view-delta path (optional input) ------------------------------------------

def test_view_velocity_needs_two_observations_in_window():
    # One observation cannot form a delta — no measurement, no bonus.
    assert measure_view_velocity(
        "lead-x", [(T0, 1000.0)], baseline_median=100.0, baseline_mad=0.0
    ) is None
    # Two observations 30 minutes apart, +900 views -> 1800 views/hr.
    v = measure_view_velocity(
        "lead-x",
        [(T0, 1000.0), (T0 + timedelta(minutes=30), 1900.0)],
        baseline_median=100.0, baseline_mad=0.0,
    )
    assert v is not None
    assert v.first_window_views_per_hour == 1800.0
    assert v.velocity_ratio == 18.0
    assert v.verdict == "spiking"


def test_view_velocity_ignores_observations_after_the_window():
    # The later point is 5 hours out: outside the first window, so the
    # series cannot support a first-window rate.
    assert measure_view_velocity(
        "lead-x",
        [(T0, 1000.0), (T0 + timedelta(hours=5), 50000.0)],
        baseline_median=100.0, baseline_mad=0.0,
    ) is None


def test_view_velocity_negative_gain_clamps_to_zero():
    v = measure_view_velocity(
        "lead-x",
        [(T0, 1000.0), (T0 + timedelta(minutes=30), 900.0)],
        baseline_median=100.0, baseline_mad=0.0,
    )
    assert v is not None
    assert v.first_window_views_per_hour == 0.0
    assert v.velocity_ratio == 0.0
    assert v.verdict == "flat"


def test_view_velocities_baseline_excludes_unmeasurable_series():
    baseline, measured = measure_view_velocities({
        "lead-fast": [(T0, 100.0), (T0 + timedelta(minutes=30), 1000.0)],
        "lead-flat-1": [(T0, 50.0), (T0 + timedelta(minutes=30), 100.0)],
        "lead-flat-2": [(T0, 50.0), (T0 + timedelta(minutes=30), 100.0)],
        "lead-single": [(T0, 500.0)],  # unmeasurable: excluded
    })
    # Rates: fast 1800/hr, flats 100/hr each -> median 100, MAD 0.
    assert baseline == {
        "median_rate_per_hour": 100.0, "mad": 0.0, "leads_measured": 3,
    }
    assert measured["lead-fast"].verdict == "spiking"
    assert "lead-single" not in measured


def test_stage_view_series_supersedes_arrival_proxy(tmp_path):
    """A lead with a slow arrival (1 packet) but a fast view climb
    earns its bonus from the view series; a lead with no series keeps
    its arrival measurement."""
    base = str(tmp_path)
    packets = [
        _dated_clip("v1", T0),
        _dated_clip("a1", T0),
        _dated_clip("a2", T0),
        _dated_clip("f1", T0),
        _dated_clip("f2", T0 + timedelta(minutes=30)),
        _dated_clip("f3", T0 + timedelta(minutes=30)),
    ]
    clusters = [
        Cluster(cluster_id="lead-view", packet_ids=["v1"]),
        Cluster(cluster_id="lead-arr", packet_ids=["a1", "a2"]),
        Cluster(cluster_id="lead-flat", packet_ids=["f1", "f2", "f3"]),
    ]
    leads = [Lead(lead_id="lead-view", title="View climber"),
             Lead(lead_id="lead-arr", title="Arrival only"),
             Lead(lead_id="lead-flat", title="Flat views")]
    _seed(base, leads, packets, clusters)

    series = {
        # 1800 views/hr against the 100/hr baseline -> spiking.
        "lead-view": [(T0, 100.0), (T0 + timedelta(minutes=30), 1000.0)],
        # 100 views/hr -> flat; arrival (1 packet) is flat too.
        "lead-arr": [(T0, 50.0), (T0 + timedelta(minutes=30), 100.0)],
        # 100 views/hr -> flat, so the arrival spike (3 in first hour)
        # is superseded by the flat direct view evidence: no bonus.
        "lead-flat": [(T0, 50.0), (T0 + timedelta(minutes=30), 100.0)],
    }
    result = run_scoring_stage(base=base, view_series_by_lead=series)

    latest = _latest_leads(base)
    assert result["view_velocity_baseline"] == {
        "median_rate_per_hour": 100.0, "mad": 0.0, "leads_measured": 3,
    }
    assert result["leads_with_velocity_bonus"] == 1
    # View climber: snr 1.0 + velocity 1.0 (0.5*log2(18) capped) = 2.0.
    assert latest["lead-view"]["score"] == 2.0
    # Arrival-only lead: flat views, snr 1.0... two clips -> snr 2.0.
    assert latest["lead-arr"]["score"] == 2.0
    # Flat-view lead: 3 clips -> snr 3.0, NO velocity bonus (view
    # evidence supersedes the arrival spike).
    assert latest["lead-flat"]["score"] == 3.0


def test_stage_unmeasurable_view_series_falls_back_to_arrival(tmp_path):
    """A series with a single observation cannot support a rate — the
    lead falls back to its arrival measurement and still earns the
    bonus it measured there."""
    base = str(tmp_path)
    packets = [
        _dated_clip("f1", T0),
        _dated_clip("f2", T0 + timedelta(minutes=10)),
        _dated_clip("f3", T0 + timedelta(minutes=20)),
        _dated_clip("s1", T0),
        _dated_clip("s2", T0),
        _dated_clip("s3", T0),
        _dated_clip("s4", T0),
    ]
    clusters = [
        Cluster(cluster_id="lead-fast", packet_ids=["f1", "f2", "f3"]),
        Cluster(cluster_id="lead-slow-1", packet_ids=["s1"]),
        Cluster(cluster_id="lead-slow-2", packet_ids=["s2"]),
        Cluster(cluster_id="lead-slow-3", packet_ids=["s3"]),
        Cluster(cluster_id="lead-slow-4", packet_ids=["s4"]),
    ]
    leads = [Lead(lead_id="lead-fast", title="Fast"),
             Lead(lead_id="lead-slow-1", title="Slow 1"),
             Lead(lead_id="lead-slow-2", title="Slow 2"),
             Lead(lead_id="lead-slow-3", title="Slow 3"),
             Lead(lead_id="lead-slow-4", title="Slow 4")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(
        base=base,
        view_series_by_lead={"lead-fast": [(T0, 100.0)]},  # unmeasurable
    )

    assert result["leads_with_velocity_bonus"] == 1
    assert _latest_leads(base)["lead-fast"]["score"] == 3.792
