"""Arrival-rate + view-delta velocity for Mittified Monitor — SOP tasks 25–27,
feeding the s08 velocity bonus (tasks 71–72, ``scoring._velocity_bonus``).

THE MISSING MEASUREMENT (2026-12-06, blocker 4c): ``scoring.py`` has
always known how to *reward* a velocity spike — ``_velocity_bonus`` pays
``0.5 * log2(ratio)`` (capped at 1.0) when ``ratio >= 2.0`` and ``z >=
2.0`` — but nothing ever *measured* a ratio or a z, so
``derive_early_signals`` always carried ``velocity_ratio=None`` and the
bonus never fired on live data. This module supplies the measurement,
from the packets themselves. No bonus value or threshold changes here:
the thresholds stay exactly where ``scoring.py`` put them.

TWO MEASUREMENTS, ONE PAIR
---------------------------
Both measurements produce the same ``(velocity_ratio, velocity_z)``
pair ``scoring._velocity_bonus`` consumes:

1. ARRIVAL RATE (primary — always available). For one story (one
   lead's packets), the first window after first sighting: how many
   packets arrived per hour in the first hour after the story's
   earliest published date. The baseline is the CORPUS median + MAD
   of that same rate across every lead with at least one dated
   packet — "how fast do stories typically arrive?" — so a story is
   compared against the corpus, never against its own past. That is
   the key difference from s03's per-entity mention velocity (daily
   windows, per-entity baseline, first sighting = no baseline): here
   a first sighting *can* spike, because the baseline is the corpus.
   Ratio = this story's first-window rate / corpus median rate;
   z = (rate - median) / max(MAD, MAD_FLOOR).

2. VIEW DELTAS (optional — only when a view time series exists).
   Views gained per hour in the first window after the first
   observation of the story's primary video, against the same
   corpus-median/MAD baseline computed over every lead that carries
   a series. The headless-learning worker is building that series
   as a separate module; this module CONSUMES it (``view_series_by_lead``)
   and never builds it. With no series supplied, arrival rate alone
   drives the bonus. When a measurable view series IS supplied for a
   lead, it supersedes the arrival proxy for that lead — direct
   view-count evidence beats packet counting. The series contract is
   ``{lead_id: [(observed_at, views), ...]}`` with ``observed_at`` a
   timezone-aware ``datetime`` and ``views`` a cumulative view count.

THE CLOCK IS THE PUBLISHED DATE, NOT THE CAPTURE DATE (same rule as
s03 ``mention_velocity``): every packet carries
``metrics["published"]`` (RSS ``pubDate`` / YouTube ``published``);
``captured_at`` is when our sweep happened to fetch the backfill,
and on the live data thousands of packets were captured inside
minutes — a capture-time velocity would be meaningless. Packets
with no parseable published date contribute to neither the rate
nor the baseline; they are counted in coverage so the gap stays
visible. A lead with no dated packets earns no velocity bonus
(``velocity_ratio=None``), never a guessed one.

HONEST LIMITS, STATED WHERE THEY BITE
--------------------------------------
- The arrival rate counts PACKETS, not views. A story that draws
  many packets fast is accelerating in coverage; whether it is
  accelerating in views needs the view series (path 2 above).
- The baseline MAD is 0 on the live corpus (82% of admitted leads
  have exactly 1 packet in their first hour), so the z-score rides
  on ``MAD_FLOOR = 1.0`` — one packet per hour of noise — the same
  floor s03 ``baselines.MAD_FLOOR`` uses. A 2-packet first hour
  (ratio 2.0, z 1.0) therefore does NOT fire: the z gate holds it
  back. The bonus fires from a 3-packet first hour (ratio 3.0,
  z 2.0) upward. That is the measurement speaking, not a tuned
  threshold: two packets in an hour is one packet above typical,
  and one packet of noise is not a spike.
- A single observation can never yield a view rate (a delta needs
  two points); a series with fewer than two observations inside the
  first window returns ``None`` — no measurement, no bonus.

Pure arithmetic + parsing only — no I/O, no network.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from mittified_monitor.core.models import AssetPacket

# --- windows / floors (inspectable constants, SOP task 16) ------------------
FIRST_WINDOW_HOURS = 1.0  # task 27: the 1st-hour acceleration window
MAD_FLOOR = 1.0           # same convention as s03 baselines.MAD_FLOOR:
                          # one packet/hour (or one view/hour) of noise
                          # is the smallest meaningful deviation, so a
                          # zero-spread baseline never divides by zero.
RISING_RATIO = 1.5        # below spike, above flat: "rising" (s03 shape)

#: The ratio / z gates in scoring._velocity_bonus. Duplicated here only
#: so the verdict labels ("spiking" / "rising" / "flat") name exactly
#: what the scorer will pay; the scorer stays the authority and these
#: constants must track it.
VELOCITY_SPIKE_RATIO = 2.0
VELOCITY_SPIKE_Z = 2.0

_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T")


def parse_published_time(packet: AssetPacket) -> datetime | None:
    """Published timestamp of a packet (``metrics["published"]``).

    Accepts ISO-8601 (YouTube RSS) and RFC-822 (news/podcast RSS).
    Returns None when the packet carries no parseable published date —
    callers must count those packets as undated, never guess a date.
    This mirrors s03 ``mention_velocity.parse_published`` line for
    line; it is duplicated here rather than imported because slice
    ownership forbids s08 importing s03 internals, and the parser is
    15 lines. The ISO check is anchored (``^YYYY-MM-DDT``): a bare
    ``"T" in value`` test would misroute every RFC-822 date, because
    "GMT" contains a T.
    """
    raw = (packet.metrics or {}).get("published", "")
    if not raw or not isinstance(raw, str):
        return None
    try:
        if _ISO_RE.match(raw):
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        else:
            dt = parsedate_to_datetime(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def first_window_rate(
    packets: list[AssetPacket],
    window_hours: float = FIRST_WINDOW_HOURS,
) -> tuple[int, float, int, int]:
    """Packets per hour in the first window after first sighting.

    ``t0`` is the earliest parseable published date among the packets;
    the window is the closed interval ``[t0, t0 + window_hours]``.
    Returns ``(count_in_window, rate_per_hour, dated, undated)`` where
    ``dated`` / ``undated`` count packets with / without a parseable
    published date. A story with no dated packets returns
    ``(0, 0.0, 0, len(packets))`` — no rate, never a guessed one.
    """
    times: list[datetime] = []
    undated = 0
    for packet in packets:
        published = parse_published_time(packet)
        if published is None:
            undated += 1
        else:
            times.append(published)
    if not times:
        return 0, 0.0, 0, undated
    t0 = min(times)
    end = t0 + timedelta(hours=window_hours)
    count = sum(1 for t in times if t0 <= t <= end)
    return count, count / window_hours, len(times), undated


def robust_baseline(rates: list[float]) -> tuple[float, float]:
    """Corpus baseline: (median, MAD) of first-window rates.

    Median + MAD only — mean and standard deviation are banned here,
    same as s03 ``baselines.py``: one old viral fluke must never hide
    a typical story's real baseline. Empty input returns (0.0, 0.0):
    no data, no baseline.
    """
    if not rates:
        return 0.0, 0.0
    med = float(statistics.median(rates))
    mad = float(statistics.median([abs(r - med) for r in rates]))
    return med, mad


@dataclass
class ArrivalVelocity:
    """Measured arrival velocity of one story (one lead)."""

    lead_id: str
    first_window_count: int = 0
    first_window_rate_per_hour: float = 0.0
    dated_packets: int = 0
    undated_packets: int = 0
    baseline_median_rate: float = 0.0
    baseline_mad: float = 0.0
    velocity_ratio: float | None = None  # rate / baseline median
    velocity_z: float | None = None      # (rate - median) / max(MAD, floor)
    verdict: str = "undated"  # undated | no_baseline | flat | rising | spiking


def measure_arrival_velocity(
    lead_id: str,
    packets: list[AssetPacket],
    baseline_median: float,
    baseline_mad: float,
    window_hours: float = FIRST_WINDOW_HOURS,
) -> ArrivalVelocity:
    """Arrival velocity of one lead against a precomputed baseline.

    ``velocity_ratio`` / ``velocity_z`` are None when the lead has no
    dated packets (``verdict="undated"``) or the baseline median is
    not positive (``verdict="no_baseline"``) — in both cases the scorer
    pays no bonus, by design. ``verdict="spiking"`` names exactly the
    pair ``scoring._velocity_bonus`` pays on (ratio >= 2.0, z >= 2.0).
    """
    count, rate, dated, undated = first_window_rate(packets, window_hours)
    result = ArrivalVelocity(
        lead_id=lead_id,
        first_window_count=count,
        first_window_rate_per_hour=round(rate, 3),
        dated_packets=dated,
        undated_packets=undated,
        baseline_median_rate=round(baseline_median, 3),
        baseline_mad=round(baseline_mad, 3),
    )
    if dated == 0:
        result.verdict = "undated"
        return result
    if baseline_median <= 0:
        result.verdict = "no_baseline"
        return result
    ratio = rate / baseline_median
    z = (rate - baseline_median) / max(baseline_mad, MAD_FLOOR)
    result.velocity_ratio = round(ratio, 3)
    result.velocity_z = round(z, 3)
    if ratio >= VELOCITY_SPIKE_RATIO and z >= VELOCITY_SPIKE_Z:
        result.verdict = "spiking"
    elif ratio >= RISING_RATIO:
        result.verdict = "rising"
    else:
        result.verdict = "flat"
    return result


def measure_arrival_velocities(
    packet_sets: dict[str, list[AssetPacket]],
    window_hours: float = FIRST_WINDOW_HOURS,
) -> tuple[dict, dict[str, ArrivalVelocity]]:
    """Baseline + per-lead arrival velocity for a whole corpus.

    The baseline is the median + MAD of the first-window rate across
    every lead with at least one dated packet (admitted and
    quarantined alike — the baseline is "how fast do stories
    typically arrive", and gating must not move it). Leads with no
    dated packets are measured as ``verdict="undated"`` and excluded
    from the baseline. Returns ``(baseline, {lead_id: ArrivalVelocity})``
    where baseline is ``{"median_rate_per_hour", "mad", "leads_measured"}``.
    """
    rates: list[float] = []
    for packets in packet_sets.values():
        _, rate, dated, _ = first_window_rate(packets, window_hours)
        if dated > 0:
            rates.append(rate)
    median, mad = robust_baseline(rates)
    baseline = {
        "median_rate_per_hour": round(median, 3),
        "mad": round(mad, 3),
        "leads_measured": len(rates),
    }
    measured = {
        lead_id: measure_arrival_velocity(
            lead_id, packets, median, mad, window_hours
        )
        for lead_id, packets in packet_sets.items()
    }
    return baseline, measured


@dataclass
class ViewVelocity:
    """Measured view velocity of one story from a view time series.

    ``observations`` are ``(observed_at, views)`` points with
    ``views`` a cumulative count. The rate is views gained per hour
    inside the first window after the first observation — a delta,
    so it needs at least two in-window observations; anything less
    is ``None`` (no measurement, no bonus), never a single-point
    guess. ``None`` is also returned when the series is empty.
    """

    lead_id: str
    first_window_views_per_hour: float = 0.0
    observations_in_window: int = 0
    baseline_median_rate: float = 0.0
    baseline_mad: float = 0.0
    velocity_ratio: float | None = None
    velocity_z: float | None = None
    verdict: str = "unmeasured"  # unmeasured | no_baseline | flat | rising | spiking


def _first_window_view_rate(
    observations: list[tuple[datetime, float]],
    window_hours: float = FIRST_WINDOW_HOURS,
) -> tuple[float | None, int]:
    """Views gained per hour inside the first window, or (None, n).

    Window is ``[t0, t0 + window_hours]`` from the earliest
    observation; rate = (last views - first views) / (last t - first
    t) in hours. A negative gain (a view recount) clamps to 0.0.
    Fewer than two in-window observations, or two observations at
    the same instant, cannot form a delta — (None, n).
    """
    if not observations:
        return None, 0
    ordered = sorted(observations, key=lambda p: p[0])
    t0 = ordered[0][0]
    end = t0 + timedelta(hours=window_hours)
    in_window = [p for p in ordered if t0 <= p[0] <= end]
    if len(in_window) < 2:
        return None, len(in_window)
    first_t, first_v = in_window[0]
    last_t, last_v = in_window[-1]
    hours = (last_t - first_t).total_seconds() / 3600.0
    if hours <= 0:
        return None, len(in_window)
    return max(0.0, (last_v - first_v) / hours), len(in_window)


def measure_view_velocity(
    lead_id: str,
    observations: list[tuple[datetime, float]],
    baseline_median: float,
    baseline_mad: float,
    window_hours: float = FIRST_WINDOW_HOURS,
) -> ViewVelocity | None:
    """View velocity of one lead against a precomputed view baseline.

    Returns None when the series cannot support a rate (fewer than
    two observations in the first window) — the caller then falls
    back to the arrival proxy for that lead. Otherwise the same
    ratio/z pair as the arrival measurement, against the view-rate
    baseline, with the same spiking gates.
    """
    rate, n_in_window = _first_window_view_rate(observations, window_hours)
    if rate is None:
        return None
    result = ViewVelocity(
        lead_id=lead_id,
        first_window_views_per_hour=round(rate, 3),
        observations_in_window=n_in_window,
        baseline_median_rate=round(baseline_median, 3),
        baseline_mad=round(baseline_mad, 3),
    )
    if baseline_median <= 0:
        result.verdict = "no_baseline"
        return result
    ratio = rate / baseline_median
    z = (rate - baseline_median) / max(baseline_mad, MAD_FLOOR)
    result.velocity_ratio = round(ratio, 3)
    result.velocity_z = round(z, 3)
    if ratio >= VELOCITY_SPIKE_RATIO and z >= VELOCITY_SPIKE_Z:
        result.verdict = "spiking"
    elif ratio >= RISING_RATIO:
        result.verdict = "rising"
    else:
        result.verdict = "flat"
    return result


def measure_view_velocities(
    series_by_lead: dict[str, list[tuple[datetime, float]]],
    window_hours: float = FIRST_WINDOW_HOURS,
) -> tuple[dict, dict[str, ViewVelocity]]:
    """Baseline + per-lead view velocity for every supplied series.

    The baseline is the median + MAD of the first-window view rate
    across every lead whose series supports a rate. Leads whose
    series cannot support a rate are absent from the result (the
    caller falls back to arrival velocity for them). Returns
    ``(baseline, {lead_id: ViewVelocity})`` with baseline shaped
    like the arrival one.
    """
    rates: list[float] = []
    for observations in series_by_lead.values():
        rate, _ = _first_window_view_rate(observations, window_hours)
        if rate is not None:
            rates.append(rate)
    median, mad = robust_baseline(rates)
    baseline = {
        "median_rate_per_hour": round(median, 3),
        "mad": round(mad, 3),
        "leads_measured": len(rates),
    }
    measured: dict[str, ViewVelocity] = {}
    for lead_id, observations in series_by_lead.items():
        velocity = measure_view_velocity(
            lead_id, observations, median, mad, window_hours
        )
        if velocity is not None:
            measured[lead_id] = velocity
    return baseline, measured
