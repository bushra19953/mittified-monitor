"""Task 95 — lead_minutes and win/loss vs Khabri 2.0 / Soomro Says.

lead_minutes = competitor_upload_ts - mittified_upload_ts (in minutes).
Positive means Mittified led by that many minutes (a win); negative
means the competitor published first. The 1.5x+ breakout trigger flags stories whose
Mittified views are >= 1.5x the competitor's typical video, and the
upstream surface that broke the winner first gets its weight promoted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .learning import Weights

COMPETITORS = ("Khabri 2.0", "Soomro Says")
BREAKOUT_MULTIPLIER = 1.5
FIRST_SURFACE_BOOST = 1.10

#: Handles (lowercased, "@" stripped) that identify Mittified's own
#: uploads and each competitor's uploads in packets.jsonl. "Mitti
#: Fied" is the Mittified YouTube channel's display name; "@mittified"
#: is its Instagram handle.
MITTIFIED_HANDLES = {"mitti fied", "mittified"}
COMPETITOR_HANDLES = {
    "khabri 2.0": "Khabri 2.0",
    "soomro says": "Soomro Says",
    "soomrosays": "Soomro Says",
}

#: Title words that never identify a story on their own (hashtags and
#: generic news words appear on nearly every Mittified short).
GENERIC_TOKENS = {
    "pakistan", "pakistani", "news", "breaking", "breakingnews",
    "celebritynews", "pakistanidrama", "pakistanicelebrities",
    "mittified", "trending", "video", "watch", "latest", "update",
    "exclusive", "viral", "shorts", "celebrity", "celebrities",
    "nayikhabar", "sistology",
}


def _story_tokens(text: str) -> set[str]:
    """Significant title tokens: lowercase alnum words, len >= 4,
    generic/hashtag noise removed. Hashtags are kept as words
    (``#rajabbutt`` -> ``rajabbutt``) so a hashtagged short can still
    match a competitor's plain title. Pure numbers (years like 2026)
    are dropped — a year is not a story topic."""
    import re

    words = re.findall(r"[a-z0-9]{4,}", (text or "").lower())
    return {w for w in words
            if w not in GENERIC_TOKENS and not w.isdigit()}


def _match_tokens(ours: set[str], theirs: set[str]) -> list[str]:
    """Distinct competitor tokens with a substring/equality hit against
    our tokens (see ``_shared_topic`` for the evidence rule)."""
    return [t for t in sorted(theirs)
            if any(t == o or t in o or o in t for o in ours)]


def _shared_topic(ours: set[str], theirs: set[str]) -> str:
    """First shared story token, or "".

    A token matches when it equals the other side's token or is a
    substring of it (``rajab`` in ``rajabbutt``, ``iqra`` in
    ``iqrakanwal``) — Mittified titles are hashtag soup, competitors
    write plain names, so exact-token matching would miss real pairs.
    A match needs real evidence, not one shared first name: either
    one EXACT token in common, or at least TWO distinct substring
    hits (``rajab`` + ``butt`` inside ``rajabbutt``). A single
    substring hit (``momin`` inside ``mominaiqbal`` vs a ``Momin
    Saqib`` video) is a different person with the same first name,
    and must not mint a race.
    """
    hits = _match_tokens(ours, theirs)
    exact = [t for t in hits if t in ours]
    if exact:
        return exact[0]
    if len(hits) >= 2:
        return hits[0]
    return ""


def _upload_ts(row: dict) -> str:
    """A packet's upload timestamp: RSS ``published`` or IG ``posted_at``."""
    metrics = row.get("metrics") or {}
    return str(metrics.get("published") or metrics.get("posted_at") or "")


def _video_id(row: dict) -> str:
    import re

    match = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})",
                      str(row.get("source_url", "")))
    if match:
        return match.group(1)
    return str(row.get("packet_id", ""))


def _handle_key(row: dict) -> str:
    return str(row.get("creator_handle", "")).strip().lower().lstrip("@")


def build_race_records(packets: list[dict]) -> list[RaceRecord]:
    """RaceRecords from RECORDED packets (task 95).

    Matches each Mittified upload against each competitor upload that
    covers the same story (a shared significant title token — see
    ``_shared_topic``). One record per (mittified video, competitor):
    the earliest competitor upload on that story wins the slot, so a
    competitor re-covering the same story does not mint new races.
    Upload timestamps come from the packets' own ``published`` /
    ``posted_at`` metrics — never from fetch time. View counts are
    NOT in RSS packets, so ``competitor_views`` / ``mittified_views``
    stay None and ``is_breakout`` stays False until the performance
    step records real counts; win/loss needs only timestamps.
    """
    ours = []
    competitors: dict[str, list[dict]] = {}
    for row in packets or []:
        if not isinstance(row, dict):
            continue
        ts = _upload_ts(row)
        if not ts:
            continue
        key = _handle_key(row)
        # Races are video-vs-video: our side is Mittified YouTube
        # CLIPS only (an @mittified Instagram caption is not a video
        # upload, and letting it race minted phantom losses against
        # older competitor clips). Competitors may race on a clip, a
        # post or a reel — all are uploads on their surface.
        if key in MITTIFIED_HANDLES:
            if row.get("kind") == "clip":
                ours.append(row)
        elif key in COMPETITOR_HANDLES:
            if row.get("kind") in ("clip", "post", "reel"):
                competitors.setdefault(COMPETITOR_HANDLES[key], []).append(row)
    records: list[RaceRecord] = []
    for our_row in ours:
        our_tokens = _story_tokens(our_row.get("text", ""))
        if not our_tokens:
            continue
        our_vid = _video_id(our_row)
        for competitor, comp_rows in competitors.items():
            best = None
            best_topic = ""
            for comp_row in comp_rows:
                topic = _shared_topic(our_tokens, _story_tokens(comp_row.get("text", "")))
                if not topic:
                    continue
                if best is None or _upload_ts(comp_row) < _upload_ts(best):
                    best, best_topic = comp_row, topic
            if best is None:
                continue
            our_ts, comp_ts = _upload_ts(our_row), _upload_ts(best)
            first_platform = (str(our_row.get("platform", "")) if our_ts <= comp_ts
                              else str(best.get("platform", "")))
            records.append(RaceRecord(
                story_id=f"race-{our_vid}-{competitor.lower().replace(' ', '-')}",
                competitor=competitor,
                competitor_upload_ts=comp_ts,
                mittified_upload_ts=our_ts,
                competitor_views=None,
                mittified_views=None,
                first_surface=first_platform,
                match_tokens=_match_tokens(
                    our_tokens, _story_tokens(best.get("text", ""))),
            ))
    return records


@dataclass
class RaceRecord:
    """One story raced against one competitor (slice-local)."""
    story_id: str
    competitor: str  # "Khabri 2.0" | "Soomro Says"
    competitor_upload_ts: str = ""   # ISO-8601; "" = never covered it
    mittified_upload_ts: str = ""    # ISO-8601; "" = not published yet
    competitor_views: int | None = None
    mittified_views: int | None = None
    first_surface: str = ""  # platform whose receipt broke the story first
    # Tokens the match rests on (auditable: a race is only as good as
    # its shared topic). Empty for hand-built records.
    match_tokens: list = field(default_factory=list)


def _parse(ts: str):
    if not ts:
        return None
    return datetime.fromisoformat(ts)


def lead_minutes(rec: RaceRecord) -> float | None:
    """competitor_upload_ts - mittified_upload_ts, in minutes.

    None when either timestamp is missing (race not run yet). Positive =
    Mittified led by that many minutes; negative = competitor was first.
    """
    comp = _parse(rec.competitor_upload_ts)
    ours = _parse(rec.mittified_upload_ts)
    if comp is None or ours is None:
        return None
    return (comp - ours).total_seconds() / 60.0


def win_loss(rec: RaceRecord) -> str:
    """win | loss | uncontested | pending (task 95)."""
    if not rec.competitor_upload_ts:
        return "uncontested"  # competitor never covered it
    if not rec.mittified_upload_ts:
        return "pending"  # we have not published yet
    minutes = lead_minutes(rec)
    return "win" if minutes is not None and minutes > 0 else "loss"


def is_breakout(rec: RaceRecord, competitor_median_views: float) -> bool:
    """True when our views are >= 1.5x the competitor's typical video."""
    if rec.mittified_views is None or competitor_median_views <= 0:
        return False
    return rec.mittified_views >= BREAKOUT_MULTIPLIER * competitor_median_views


def promote_first_surface(weights: Weights, rec: RaceRecord) -> dict:
    """Boost the weight of the surface that broke the winner first.

    Only applies on a win; returns {feature: (old, new)} or {}.
    """
    if win_loss(rec) != "win" or not rec.first_surface:
        return {}
    from .learning import _clamp

    feature = f"platform:{rec.first_surface.strip().lower()}"
    old = weights.get(feature)
    new = _clamp(old * FIRST_SURFACE_BOOST)
    weights.features[feature] = new
    weights.save()
    return {feature: (old, new)}
