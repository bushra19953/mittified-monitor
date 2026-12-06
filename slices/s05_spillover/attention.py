"""Task 48 — Shift polling attention toward early-breaking surfaces.

When a surface repeatedly breaks stories early that later sweep YouTube,
it earns faster polling and a bigger share of the sweep budget; surfaces
that never break first are backed off. The input is the first-break ledger
(task 45): a list of ``{"platform", "story_id", "at"}`` records. Only
breaks inside ``window_days`` count, so an old crown decays.

Arithmetic only, no I/O: base interval 90 min (the SOP's 1–2h cadence),
fast floor 20 min (active-spike cadence), slow ceiling 1440 min (24h
backoff on stale handles, task 18). Budget shares always sum to 1.0
across the surfaces present in the ledger plus the six known surfaces.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from .textutil import parse_ts

# Flat-file name for the persisted attention map inside a data dir
# (task 5: plain flat files). SweepRunner writes it after every
# attention run and reloads it on the next run, so the polling
# interval a surface earned keeps applying until the ledger changes.
ATTENTION_FILENAME = "attention.json"

SURFACES = ("youtube", "instagram", "x", "facebook", "tiktok", "news")

BASE_INTERVAL_MIN = 90
FAST_INTERVAL_MIN = 20
SLOW_INTERVAL_MIN = 1440
# A surface breaking >= 25% of recent stories first earns fast polling.
FAST_RATE = 0.25


def shift_attention(
    ledger: list[dict],
    window_days: int = 7,
    base_interval_min: int = BASE_INTERVAL_MIN,
) -> dict[str, dict]:
    """Compute per-surface polling attention from first-break history.

    Returns ``{platform: SurfaceAttention-as-dict}``. Surfaces with no
    recent first-breaks are backed off to the slow interval; surfaces
    with a first-break rate >= ``FAST_RATE`` poll at the fast interval.
    Budget share is proportional to (1 + first_breaks), normalised to 1.0.
    """
    from .models import SurfaceAttention

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    counts: dict[str, int] = {s: 0 for s in SURFACES}
    total = 0
    for entry in ledger:
        try:
            at = parse_ts(entry["at"])
        except (KeyError, ValueError):
            continue
        if at < cutoff:
            continue
        platform = entry.get("platform", "")
        if platform not in counts:
            counts[platform] = 0
        counts[platform] += 1
        total += 1

    weights: dict[str, float] = {}
    for platform, n in counts.items():
        weights[platform] = 1.0 + n
    weight_sum = sum(weights.values()) or 1.0

    out: dict[str, dict] = {}
    for platform, n in counts.items():
        rate = round(n / total, 3) if total else 0.0
        if total and rate >= FAST_RATE:
            interval = FAST_INTERVAL_MIN
            reason = f"broke {n}/{total} recent stories first — fast polling"
        elif total and n == 0:
            interval = SLOW_INTERVAL_MIN
            reason = "no recent first-breaks — backed off to 24h"
        else:
            interval = base_interval_min
            reason = "baseline cadence" if total else "no first-break history yet"
        attention = SurfaceAttention(
            platform=platform,
            first_breaks=n,
            first_break_rate=rate,
            poll_interval_min=interval,
            budget_share=round(weights[platform] / weight_sum, 3),
            reason=reason,
        )
        out[platform] = attention.__dict__
    return out


def save_attention(path: str, attention_map: dict[str, dict]) -> None:
    """Persist an attention map as flat JSON (``{"attention": {...}}``)."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"attention": attention_map}, f, ensure_ascii=False, indent=2)


def load_attention(path: str) -> dict[str, dict]:
    """Load a persisted attention map; missing/malformed file -> {}.

    Accepts both the wrapped ``{"attention": {...}}`` form written by
    :func:`save_attention` and a bare ``{platform: {...}}`` map.
    """
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    inner = data.get("attention", data)
    return inner if isinstance(inner, dict) else {}


def attention_interval_min(attention_map: dict | None, platform: str,
                           default: int = BASE_INTERVAL_MIN) -> int:
    """Poll interval (minutes) for one surface from an attention map.

    Accepts the shift_attention dict-of-dicts form
    (``{"tiktok": {"poll_interval_min": 20, ...}}``) and the plain
    ``{"tiktok": 20}`` form. Unknown surface -> ``default`` (90).
    """
    if not attention_map:
        return default
    entry = attention_map.get(platform)
    if isinstance(entry, dict):
        try:
            return int(entry.get("poll_interval_min", default))
        except (TypeError, ValueError):
            return default
    if isinstance(entry, (int, float)):
        return int(entry)
    return default
