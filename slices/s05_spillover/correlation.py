"""Cross-surface correlation — SOP tasks 44, 57, deep layer.

The same name/entity spiking on YouTube + news + podcasts at the same
time is a real story. This module extends the task-42 news pairing
(``news_pairing.pair_with_news``) to ALL live surfaces: a correlated
story is a set of packets sharing a roster entity whose PUBLISHED
timestamps span at most ``window_hours`` (default 12h — the task-57
convergence-lock window) and which appear on at least ``min_surfaces``
distinct platforms.

THE CLOCK IS THE PUBLISHED DATE. ``spillover.detect_spillover`` groups
by ``captured_at``; on the live backfill every packet was captured
inside 17 minutes, so a capture-time window would call ANY shared
entity a "spillover" — including a two-year-old news drumbeat. That is
why this module parses ``metrics["published"]`` (via
``s03_graph.mention_velocity.parse_published``) and why its window is a
STRICT span (latest minus earliest <= window), not a chained gap: a
slow news drumbeat that mentions "Rajab Butt" every few days for a
month is not a 12-hour convergence, however many packets it has.

Entity matching reuses the graph roster (``s03_graph`` owns it) through
``mention_velocity.packet_mentioned_entities`` — same generic-name
stoplist, same own-handle exclusion — so velocity and correlation agree
on what counts as a mention of an entity.

No network, no AI: dumb arithmetic over already-captured packets.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from mittified_monitor.core.models import AssetPacket
from mittified_monitor.core.store import JsonlStore

from s03_graph.mention_velocity import (
    packet_mentioned_entities,
    parse_published,
)

from .models import CorrelatedStory, to_dict
from .news_pairing import pair_with_news
from .textutil import to_iso

# Task 57 convergence lock: same event on 2+ high-signal surfaces in 12h.
CONVERGENCE_WINDOW_HOURS = 12.0
# News-pairing parity window (task 42): 72h, for the slower news drumbeat.
NEWS_WINDOW_HOURS = 72.0
MIN_SURFACES = 2

STORE_NAME = "correlated_stories"


def _story_id(entities: list[str], first_at: str) -> str:
    digest = hashlib.sha256(
        ("|".join(sorted(entities)) + "@" + first_at).encode("utf-8")
    ).hexdigest()[:12]
    return f"corr-{digest}"


def _per_surface(packets: list[AssetPacket]) -> dict:
    """Per-platform evidence: packet ids, counts, earliest time, URLs."""
    surfaces: dict[str, dict] = {}
    for packet in packets:
        entry = surfaces.setdefault(packet.platform, {
            "packet_ids": [], "count": 0, "earliest_at": "", "sample_urls": [],
        })
        entry["packet_ids"].append(packet.packet_id)
        entry["count"] += 1
        published = parse_published(packet)
        at = to_iso(published) if published else (packet.captured_at or "")
        if not entry["earliest_at"] or at < entry["earliest_at"]:
            entry["earliest_at"] = at
        if packet.source_url and len(entry["sample_urls"]) < 3:
            entry["sample_urls"].append(packet.source_url)
    return surfaces


def find_correlated_stories(
    packets: list[AssetPacket],
    entity_roster: list[str],
    window_hours: float = CONVERGENCE_WINDOW_HOURS,
    min_surfaces: int = MIN_SURFACES,
) -> tuple[list[CorrelatedStory], dict]:
    """Correlated stories across all live surfaces (tasks 44/57).

    Per entity, packets are sorted by published time and scanned with a
    sliding window: a window is a maximal run whose span (latest minus
    earliest published) fits inside ``window_hours``. A window becomes a
    story only when it spans >= ``min_surfaces`` distinct platforms.
    Windows are greedy and non-overlapping — once a story is taken, the
    scan resumes after its last packet, so one long drumbeat cannot
    produce a story per packet.

    Packets with no parseable published date are excluded from matching
    and counted in the coverage report (``undated_packets``) — a story
    can never be built on a guessed date.

    Returns (stories, coverage) with stories newest-first. Coverage
    reports packets seen, dated, undated, entities matched, and windows
    rejected for being single-surface (the common case on backfill data).
    """
    dated: list[tuple[AssetPacket, datetime]] = []
    undated = 0
    for packet in packets:
        published = parse_published(packet)
        if published is None:
            undated += 1
            continue
        dated.append((packet, published))

    by_entity: dict[str, list[tuple[AssetPacket, datetime]]] = {}
    for packet, published in dated:
        for entity in packet_mentioned_entities(packet, entity_roster):
            by_entity.setdefault(entity, []).append((packet, published))

    stories: list[CorrelatedStory] = []
    single_surface_windows = 0
    for entity in sorted(by_entity):
        group = sorted(by_entity[entity], key=lambda item: (item[1], item[0].packet_id))
        i = 0
        while i < len(group):
            # Maximal run starting at i whose span fits the window.
            j = i
            while (
                j + 1 < len(group)
                and (group[j + 1][1] - group[i][1]).total_seconds() / 3600.0
                <= window_hours
            ):
                j += 1
            window = group[i:j + 1]
            platforms = {p.platform for p, _ in window}
            if len(window) >= 2 and len(platforms) >= min_surfaces:
                first_at = to_iso(window[0][1])
                last_at = to_iso(window[-1][1])
                span = round((window[-1][1] - window[0][1]).total_seconds() / 3600.0, 2)
                members = [p for p, _ in window]
                stories.append(
                    CorrelatedStory(
                        story_id=_story_id([entity], first_at),
                        entities=[entity],
                        origin_platform=window[0][0].platform,
                        first_seen_at=first_at,
                        last_seen_at=last_at,
                        span_hours=span,
                        window_hours=window_hours,
                        surfaces=_per_surface(members),
                        packet_ids=[p.packet_id for p in members],
                    )
                )
            elif len(window) >= 2:
                single_surface_windows += 1
            i = j + 1

    stories.sort(key=lambda s: s.first_seen_at, reverse=True)
    coverage = {
        "packets": len(packets),
        "dated_packets": len(dated),
        "undated_packets": undated,
        "entities_matched": len(by_entity),
        "single_surface_windows": single_surface_windows,
        "stories": len(stories),
    }
    return stories, coverage


def attach_news_pairs(
    stories: list[CorrelatedStory],
    packets: list[AssetPacket],
    entity_roster: list[str],
    window_hours: float = NEWS_WINDOW_HOURS,
) -> list[CorrelatedStory]:
    """Attach the task-42 creator<->news pair count to each story.

    Runs ``pair_with_news`` on the story's own packets vs the news
    packets in the same set, inside the news window. A story with
    creator packets and news packets sharing an entity earns pairs;
    a story whose packets are all news (no creator side) earns 0 —
    news pairing needs a creator side by definition, and the count
    says so instead of pretending otherwise.
    """
    by_id = {p.packet_id: p for p in packets}
    news_packets = [p for p in packets if p.platform == "news"]
    for story in stories:
        members = [by_id[pid] for pid in story.packet_ids if pid in by_id]
        creators = [p for p in members if p.platform != "news"]
        if not creators:
            story.news_pairs = 0
            continue
        pairs = pair_with_news(
            creators, news_packets,
            entity_roster=entity_roster, window_hours=window_hours,
        )
        story_ids = {p.packet_id for p in members}
        story.news_pairs = sum(
            1 for pair in pairs
            if pair.creator_packet_id in story_ids
            and pair.news_packet_id in story_ids
        )
    return stories


def write_correlated_stories(stories: list[CorrelatedStory], path: str) -> str:
    """Write stories as JSONL (one row per story, per-surface evidence
    inline). Returns the path written."""
    with open(path, "w", encoding="utf-8") as f:
        for story in stories:
            f.write(json.dumps(to_dict(story), ensure_ascii=False))
            f.write("\n")
    return path


def run_correlation_stage(
    base: str | None = None,
    window_hours: float = CONVERGENCE_WINDOW_HOURS,
    out_name: str = STORE_NAME,
) -> dict:
    """Stage entry point: packets.jsonl + graph roster -> correlated
    stories file. Reads the graph roster from the latest graph_state
    snapshot in ``base`` (nodes' canonical names); when no snapshot
    exists the roster is empty and no stories can be found — the
    coverage report says so instead of guessing entities from bare
    keywords.

    Writes ``<base>/correlated_stories.jsonl`` (append-only store
    semantics are NOT used here: the file is a derived snapshot,
    rewritten deterministically on every run, so a re-run never
    duplicates stories). Returns the coverage + story count.
    """
    from mittified_monitor.core.models import from_dict

    rows = JsonlStore("packets", base=base).read_all()
    packets = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            packets.append(from_dict(AssetPacket, row))
        except TypeError:
            continue
    roster: list[str] = []
    for record in JsonlStore("graph_state", base=base).read_all():
        if isinstance(record, dict) and record.get("type") == "snapshot":
            roster = [
                str(n.get("canonical_name", ""))
                for n in (record.get("nodes") or [])
                if isinstance(n, dict) and n.get("canonical_name")
            ]
    stories, coverage = find_correlated_stories(packets, roster, window_hours)
    attach_news_pairs(stories, packets, roster)
    import os

    out_path = os.path.join(base or "", f"{out_name}.jsonl")
    write_correlated_stories(stories, out_path)
    return {
        **coverage,
        "window_hours": window_hours,
        "out_path": out_path,
    }
