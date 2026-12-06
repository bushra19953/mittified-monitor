"""Mention velocity for Mittified Monitor — SOP tasks 25–28, deep layer.

How FAST mentions grow, not just how big — measured from the real stored
history, with a per-entity baseline so a small creator spiking beats a big
creator flat (tasks 25–27).

THE CLOCK IS THE PUBLISHED DATE, NOT THE CAPTURE DATE. Every packet
carries ``metrics["published"]`` (RSS ``pubDate`` / YouTube ``published``);
``captured_at`` is when our sweep happened to fetch the backfill, and on
the live data all 413 packets were captured inside 17 minutes — a
capture-time velocity would be meaningless. The series below is built from
``metrics["published"]`` parsed as ISO-8601 or RFC-822.

HONEST LIMIT — READ FIRST: RSS titles carry NO view counts, NO comment
counts and NO share counts. This module therefore measures MENTION
velocity (how many packets mention an entity per day), never view
velocity. Tasks 25/27/28 as written need views-per-hour, 1st-hour
acceleration and comment-to-view ratios; those live in ``velocity.py``
and stay 0.0 / undefined until a source carries real view counts. This
module does NOT fake view velocity out of mention counts — a mention
spike is a mention spike, and it is labelled as one everywhere it is
reported.

Baseline (task 26): median + MAD over daily mention counts on the
entity's ACTIVE baseline days (days with >= 1 mention). Mean and
standard deviation are banned here, same as ``baselines.py`` — one old
viral fluke must never hide a small creator's real baseline. Median
over ALL baseline days would be 0 for any sparse entity (most days
have no mentions at all), which would make every first spike
unmeasurable; the active-day median answers "on days this entity is
mentioned at all, how many mentions is typical?" and the active-day
count is reported alongside so the sparsity stays visible. An entity
with fewer than 3 active baseline days has no usable baseline and is
reported as ``no_baseline`` (first sighting), never as an infinite
ratio.

Entity matching: the canonical roster (slice s03 graph nodes) matched as
substrings of the packet's normalised text, excluding the packet's own
creator handle (a creator publishing is not a "mention" of themselves)
and excluding generic/platform names (``GENERIC_ENTITY_STOPLIST``) —
the roster contains junk nodes such as "YouTube" (a platform, matched in
147 packet texts) and "Wife" (a bare-name misread from a credit line);
those are not entities and must never drive velocity or correlation.

Pure arithmetic + parsing only — no I/O, no network.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from mittified_monitor.core.models import AssetPacket

from .baselines import MAD_FLOOR, mad, median

# --- time windows (task 25/27 shape, on published dates) --------------------
RECENT_WINDOW_DAYS = 7       # the "now" window a spike is measured over
RECENT_SHORT_WINDOW_DAYS = 1  # 24h delta, reported alongside the 7d rate
RECENT_LONG_WINDOW_DAYS = 30  # 30d delta, reported alongside the 7d rate
BASELINE_WINDOW_DAYS = 90    # days before the recent window the baseline covers

# --- spike thresholds (inspectable constants, task 16) -----------------------
SPIKE_RATIO = 2.0  # recent daily rate >= 2x baseline median daily rate
SPIKE_Z = 2.0      # ... and >= 2 MADs above the baseline median
RISING_RATIO = 1.5  # below spike, above flat: "rising"
MIN_ACTIVE_BASELINE_DAYS = 3  # fewer active baseline days -> no baseline

# --- roster hygiene -----------------------------------------------------------
# Names that appear in the graph roster but are NOT entities: platform
# names (a platform is not a person/story) and generic nouns the
# description-credit parser misread as bare names. Matching any of these
# would flood velocity with false spikes — "YouTube" alone matches 147
# of the 413 live packets. Roster cleanup (removing the junk nodes at
# the graph) is the durable fix; this stoplist is the defence in depth.
GENERIC_ENTITY_STOPLIST = {
    "youtube", "instagram", "facebook", "tiktok", "x", "twitter",
    "news", "tv", "podcast", "podcasts", "reels", "shorts",
    "wife", "husband", "brother", "sister", "mother", "father",
    # "AI" is a 2-letter TOPIC token, not a person/story entity. As a
    # roster node it matched 152 of 413 live packets (the substring "ai"
    # occurs inside "said", "against", "available" ...) and produced 9
    # fake "correlated stories". It stays out until the roster holds a
    # real AI-topic story key, which is a different feature.
    "ai",
}

_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T")
_PUNCT = str.maketrans("", "", string.punctuation)
_WS = re.compile(r"\s+")


def parse_published(packet: AssetPacket) -> datetime | None:
    """Published timestamp of a packet (``metrics["published"]``).

    Accepts ISO-8601 (YouTube RSS) and RFC-822 (news/podcast RSS).
    Returns None when the packet carries no parseable published date —
    callers must count those packets as undated, never guess a date.
    NOTE: the ISO check is anchored (``^YYYY-MM-DDT``). A bare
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


def _normalize(text: str) -> str:
    """Lower-case, strip punctuation, collapse whitespace (mirrors the
    s05 textutil normaliser; kept local to avoid a cross-slice import
    for a three-line helper)."""
    if not text:
        return ""
    return _WS.sub(" ", text.lower().translate(_PUNCT)).strip()


def packet_mentioned_entities(
    packet: AssetPacket, entity_roster: list[str]
) -> set[str]:
    """Roster entities mentioned in this packet's text (task 23 glue).

    Word-boundary match on normalised text, excluding the packet's own
    creator handle and every name in ``GENERIC_ENTITY_STOPLIST``.
    Word boundaries matter: a bare substring match lets the 2-letter
    node "AI" match inside "said" / "against" (152 of 413 live packets)
    and lets "Naz" match inside "nazrana". Multi-word names ("Ducky
    Bhai") match as a phrase with boundaries at both ends.
    Returns the canonical roster spellings that matched.
    """
    if not entity_roster:
        return set()
    text = _normalize(packet.text or "")
    if not text:
        return set()
    own = _normalize(packet.creator_handle or "")
    found: set[str] = set()
    for entity in entity_roster:
        key = _normalize(entity)
        if not key or key in GENERIC_ENTITY_STOPLIST or key == own:
            continue
        if re.search(r"\b" + re.escape(key) + r"\b", text):
            found.add(entity)
    return found


def mention_series(
    packets: list[AssetPacket], entity_roster: list[str]
) -> tuple[dict[str, list[datetime]], dict]:
    """Per-entity published-time series + coverage report.

    Returns (``{entity: sorted [published, ...]}``, ``coverage``) where
    coverage counts packets with / without a parseable published date.
    Packets without a date contribute to neither series nor velocity —
    they are counted in coverage so the gap stays visible.
    """
    series: dict[str, list[datetime]] = {}
    undated = 0
    for packet in packets:
        published = parse_published(packet)
        if published is None:
            undated += 1
            continue
        for entity in packet_mentioned_entities(packet, entity_roster):
            series.setdefault(entity, []).append(published)
    for times in series.values():
        times.sort()
    return series, {
        "packets": len(packets),
        "dated_packets": len(packets) - undated,
        "undated_packets": undated,
        "entities_seen": len(series),
    }


@dataclass
class MentionVelocity:
    """Velocity of one entity's mention series (tasks 25–27)."""

    entity: str
    count_24h: int = 0
    count_7d: int = 0
    count_30d: int = 0
    total: int = 0
    recent_daily_rate: float = 0.0      # mentions/day over the recent window
    baseline_daily_rate: float = 0.0    # median mentions/active-day, baseline
    baseline_mad: float = 0.0
    baseline_active_days: int = 0       # baseline days with >= 1 mention
    velocity_ratio: float | None = None  # recent / baseline (None: no baseline)
    robust_z: float | None = None
    verdict: str = "silent"  # silent | flat | rising | spiking | no_baseline
    baseline_days: int = BASELINE_WINDOW_DAYS
    recent_days: int = RECENT_WINDOW_DAYS


def _daily_counts(
    times: list[datetime], start: datetime, end: datetime
) -> list[int]:
    """Mentions per calendar day (UTC) over [start, end)."""
    days = max(int((end - start).total_seconds() // 86400), 1)
    counts = [0] * days
    for t in times:
        idx = int((t - start).total_seconds() // 86400)
        if 0 <= idx < days:
            counts[idx] += 1
    return counts


def velocity_for_entity(
    times: list[datetime],
    entity: str,
    now: datetime,
    recent_days: int = RECENT_WINDOW_DAYS,
    baseline_days: int = BASELINE_WINDOW_DAYS,
) -> MentionVelocity:
    """Velocity of one entity's mention series as of ``now``.

    Recent window: ``[now - recent_days, now]``. Baseline window: the
    ``baseline_days`` immediately before the recent window, summarised as
    median + MAD of daily mention counts over ACTIVE baseline days only
    (see module docstring for why the all-days median is degenerate for
    sparse entities). ``now`` is normally the newest published timestamp
    in the corpus — velocity is measured against the data's own latest
    date, never against the wall clock, so a backfill sweep is scored on
    its own timeline.
    """
    recent_start = now - timedelta(days=recent_days)
    baseline_start = recent_start - timedelta(days=baseline_days)
    ordered = sorted(times)

    def _count_between(start: datetime, end: datetime) -> int:
        return sum(1 for t in ordered if start <= t <= end)

    count_24h = _count_between(now - timedelta(days=1), now)
    count_7d = _count_between(now - timedelta(days=7), now)
    count_30d = _count_between(now - timedelta(days=30), now)
    recent_count = _count_between(recent_start, now)
    recent_rate = recent_count / recent_days if recent_days > 0 else 0.0

    baseline_daily = _daily_counts(ordered, baseline_start, recent_start)
    active_daily = [float(c) for c in baseline_daily if c > 0]
    base_median = median(active_daily)
    base_mad = mad(active_daily, base_median)

    result = MentionVelocity(
        entity=entity,
        count_24h=count_24h,
        count_7d=count_7d,
        count_30d=count_30d,
        total=len(ordered),
        recent_daily_rate=round(recent_rate, 3),
        baseline_daily_rate=round(base_median, 3),
        baseline_mad=round(base_mad, 3),
        baseline_active_days=len(active_daily),
        baseline_days=baseline_days,
        recent_days=recent_days,
    )
    if recent_count == 0:
        result.verdict = "silent"
        return result
    if len(active_daily) < MIN_ACTIVE_BASELINE_DAYS or base_median <= 0:
        # First sighting in the baseline window: a real event, but with
        # no baseline there is no honest ratio — never report infinity.
        result.verdict = "no_baseline"
        return result
    ratio = recent_rate / base_median
    z = (recent_rate - base_median) / max(base_mad, MAD_FLOOR)
    result.velocity_ratio = round(ratio, 3)
    result.robust_z = round(z, 3)
    if ratio >= SPIKE_RATIO and z >= SPIKE_Z:
        result.verdict = "spiking"
    elif ratio >= RISING_RATIO:
        result.verdict = "rising"
    else:
        result.verdict = "flat"
    return result


def rank_velocity(
    series: dict[str, list[datetime]],
    now: datetime,
    recent_days: int = RECENT_WINDOW_DAYS,
    baseline_days: int = BASELINE_WINDOW_DAYS,
) -> list[MentionVelocity]:
    """All entities ranked: spiking first (ratio desc, then z), then
    rising, no_baseline, flat, silent. Entities with no baseline can
    never outrank a measured spike — an unmeasured first sighting is
    not evidence of acceleration."""
    rows = [
        velocity_for_entity(times, entity, now, recent_days, baseline_days)
        for entity, times in series.items()
    ]
    order = {"spiking": 0, "rising": 1, "no_baseline": 2, "flat": 3, "silent": 4}
    rows.sort(
        key=lambda r: (
            order.get(r.verdict, 5),
            -(r.velocity_ratio or 0.0),
            -(r.robust_z or 0.0),
            -r.count_7d,
        )
    )
    return rows
