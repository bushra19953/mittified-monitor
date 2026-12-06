"""Task 45 — Trace a trending story back to its earliest spark.

For every trending YouTube / TV story, find the earliest packet that
started it — usually an Instagram Story, an X post, or a Facebook post —
so the system learns which surfaces break leads first.

The first-break ledger is a flat JSON list of ``{"platform", "story_id",
"at"}`` records (task 5: plain flat files). ``record_first_break`` appends
one entry per traced story; ``first_break_ranking`` counts entries inside a
rolling window. Surfaces known to break early (Stories / X / Facebook)
raise the trace confidence to 1.0; a story whose earliest packet is
already on YouTube/TV scores 0.7 — it may have an earlier spark the
collectors missed, and the trace says so instead of hiding it.
"""

from __future__ import annotations

import json
import os

from mittified_monitor.core.models import AssetPacket

from .models import TraceResult
from .textutil import normalize_text, parse_ts, to_iso

# Surfaces that historically break a story before YouTube/TV picks it up.
EARLY_BREAK_SURFACES = ("instagram", "x", "facebook")


def trace_origin(
    story_id: str,
    packets: list[AssetPacket],
    entity_roster: list[str],
) -> TraceResult:
    """Return the earliest packet matching any roster entity.

    ``packets`` is the story's packet set (one cluster / one incident).
    Packets matching no roster entity are ignored. An empty match returns
    a zero-confidence trace with no spark — the caller must not treat it
    as a traced story.
    """
    matching = []
    for packet in packets:
        n_text = normalize_text(packet.text)
        if any(normalize_text(e) in n_text for e in entity_roster):
            matching.append(packet)
    if not matching:
        return TraceResult(story_id=story_id, packet_count=0)
    matching.sort(key=lambda p: parse_ts(p.captured_at))
    spark = matching[0]
    confidence = 1.0 if spark.platform in EARLY_BREAK_SURFACES else 0.7
    return TraceResult(
        story_id=story_id,
        spark_packet_id=spark.packet_id,
        spark_platform=spark.platform,
        spark_at=spark.captured_at,
        spark_url=spark.source_url,
        confidence=confidence,
        packet_count=len(matching),
    )


def record_first_break(
    ledger: list[dict], platform: str, story_id: str, at: str
) -> list[dict]:
    """Append one first-break record (pure: returns a new ledger list)."""
    entry = {"platform": platform, "story_id": story_id, "at": at}
    if entry in ledger:
        return ledger
    return ledger + [entry]


def load_ledger(path: str) -> list[dict]:
    """Load the first-break ledger; a missing/malformed file is an empty ledger."""
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def save_ledger(path: str, ledger: list[dict]) -> None:
    """Persist the ledger as flat JSON (Windows-safe via pathlib-style path)."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ledger, f, ensure_ascii=False, indent=2)


def first_break_ranking(ledger: list[dict], window_days: int = 30) -> dict:
    """Count first-breaks per surface inside the rolling window.

    ``window_days`` defaults to 30, matching the graph's 30-day half-life
    horizon (task 21): a surface that broke stories early a month ago does
    not keep its crown forever.
    """
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)
    counts: dict[str, int] = {}
    for entry in ledger:
        try:
            at = parse_ts(entry["at"])
        except (KeyError, ValueError):
            continue
        if at >= cutoff:
            counts[entry.get("platform", "")] = counts.get(entry.get("platform", ""), 0) + 1
    ranked = dict(sorted(counts.items(), key=lambda kv: kv[1], reverse=True))
    return {"window_days": window_days, "counts": ranked,
            "first_break_leader": next(iter(ranked), "")}
