"""Shared freshness selection for the comments adapters (2026-12-09).

The 2026-12-09 morning sweep ground into the Reddit comments adapter:
``post_ids_from_packets`` returned ALL 165 Reddit post ids in the store,
so every sweep re-attempted comments for the entire history — and with
Arctic Shift 422-timing-out on every request (~3 posts/min) the phase
alone would have taken ~50 min for zero packets.

Rule (one place, used by the reddit / youtube / tiktok comments
selectors): a parent post/clip is eligible only while its ``captured_at``
is within ``window_hours`` of the sweep time, newest first, capped at
``max_items`` per sweep. ``captured_at`` is the ingest time — the same
clock the sweep's 7-day attention window uses (sweep.py) — not the
post's publish time: a post captured 2h ago is fresh even if it was
published 3 days ago. Rows without a parseable ``captured_at`` are
excluded, same convention as the first-breaks backfill: an entry that
cannot be placed in time would pollute the window.

Why newest-first, not oldest-first: with a cap, oldest-first would
re-attempt the same stale backlog every sweep and starve new arrivals
behind it. Newest-first means each post/clip is attempted in the
sweep(s) right after capture, while its discussion is fresh. The
trade-off is explicit: a post that times out on its attempt may not be
retried if newer arrivals push it out of the cap — bounded by the
24h window, and the comments circuit breaker (reddit_arctic) stops a
422 storm early instead of grinding through the backlog.

Defaults: 24h window, 30 items per sweep. 30 covers a full 2h sweep's
arrivals (~25 new Reddit posts per sweep on the live store) with
headroom, and costs ~60s healthy (2s pacing) or ~60s in a 422 storm
(3 consecutive timeouts trip the breaker) — far inside the 900s sweep
budget either way.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

# Only parents captured within this long of the sweep time are
# attempted (hours). Sweeps run every ~2h, so a post gets up to ~12
# sweep chances inside the window.
DEFAULT_COMMENTS_WINDOW_HOURS = 24

# Hard cap on parents attempted per sweep (after dedupe). Covers one
# sweep's arrivals with headroom; see module docstring for the budget.
DEFAULT_COMMENTS_MAX_ITEMS = 30


def parse_captured_at(value) -> datetime | None:
    """ISO-8601 ``captured_at`` -> aware UTC datetime, else None.

    Accepts dict rows and AssetPacket objects (``captured_at``
    attribute). A missing, empty, or unparseable value returns None —
    the row is undatable and excluded from fresh selection, never
    guessed into the window.
    """
    if value is None:
        return None
    if not isinstance(value, str):
        value = getattr(value, "captured_at", None)
        if value is None:
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _row_captured_at(row) -> datetime | None:
    """``captured_at`` of a dict row or an AssetPacket, parsed."""
    if isinstance(row, dict):
        return parse_captured_at(row.get("captured_at"))
    return parse_captured_at(getattr(row, "captured_at", None))


def fresh_rows(rows, now: str, window_hours: int = DEFAULT_COMMENTS_WINDOW_HOURS) -> list:
    """Rows captured within ``window_hours`` of ``now``, newest first.

    ``now`` is the sweep time (ISO-8601 UTC, as produced by
    ``utcnow()``). An unparseable ``now`` falls back to the current
    UTC time so the filter stays live instead of failing the sweep.
    Rows without a parseable ``captured_at`` are dropped. The input
    order is otherwise preserved only as a tiebreak: rows sort by
    captured_at descending, stable.
    """
    try:
        moment = datetime.fromisoformat(str(now).replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        moment = datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    earliest = moment - timedelta(hours=max(0, int(window_hours)))
    fresh: list[tuple[datetime, int, object]] = []
    for index, row in enumerate(rows or []):
        captured = _row_captured_at(row)
        if captured is None:
            continue
        # No upper bound: a row stamped seconds after ``now`` (runner
        # ctx time vs wall-clock ingest skew) is still fresh, and
        # captured_at always comes from our own ingest clock.
        if captured >= earliest:
            fresh.append((captured, index, row))
    fresh.sort(key=lambda item: (-item[0].timestamp(), item[1]))
    return [row for _, _, row in fresh]
