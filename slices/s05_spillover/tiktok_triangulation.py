"""Task 43 — Close the TikTok blind spot by triangulation.

TikTok direct coverage in the historical corpus is only 8/78 transcripts,
so a TikTok-origin event usually has no TikTok packet of its own. This
module triangulates it from the three repost surfaces the SOP names:
YouTube Shorts, Instagram Reels reposts, and X clip accounts.

Collectors tag repost packets in ``metrics`` (owned by slices s01/s02):
``short=True`` (YouTube Short), ``repost=True`` (IG Reels repost),
``clip_account=True`` (X clip account). A corroboration needs shared
entities (roster path) or token similarity, inside the time window.

Two detector layers sit on top of the event-level ``triangulate``:

* ``detect_tiktok_origin`` flags a single packet from ANOTHER surface as
  TikTok-origin from its own text: a TikTok URL embedded in the
  title/description, or an origin marker ("tiktok pe", "from tiktok",
  "reposted from TikTok", ...). It never fetches a TikTok URL and never
  builds a TikTok collector — the URL is handed to the human bookmark
  queue instead (``enqueue_tiktok_urls``).
* ``find_tiktok_spillover`` (task 44 angle) pairs a flagged origin packet
  with same-incident packets on other surfaces (news / long-form /
  Instagram / X) inside the time window, so the jump off TikTok is
  caught the moment it lands elsewhere.

Surface detection reads the metrics tag first and falls back to the
packet's own URL (``/shorts/``, ``/reel/``, ``/p/``): the live YouTube RSS
collector (s02) never sets ``metrics.short``, so without the URL
fallback every real Short would be invisible to triangulation, and the
live Instagram collector likewise surfaces cross-posts as ``/p/`` feed
posts with no ``repost`` tag.
"""

from __future__ import annotations

import re

from mittified_monitor.core.models import AssetPacket

from .models import TikTokOriginSignal, TriangulationResult
from .textutil import hours_between, jaccard, normalize_text, tokenize

# The three triangulation surfaces, in SOP order.
TRIANGULATION_SURFACES = ("youtube_shorts", "instagram_reels", "x_clips")

# TikTok link hosts seen in repost descriptions: full links and the
# vm/vt short-link hosts. Trailing punctuation / brackets are excluded.
TIKTOK_URL_RE = re.compile(
    r"https?://(?:www\.|m\.|vm\.|vt\.)?tiktok\.com/[^\s\"'<>)\]]+",
    re.IGNORECASE,
)

# Origin phrasing in a title/description, matched against NORMALIZED text
# (lower-cased, punctuation stripped). These assert the clip CAME from
# TikTok, so they flag on any surface. A bare "tiktok" token is NOT in
# this list: on its own it is usually the topic ("TikTok ban explained"),
# and it only counts on a repost surface (see detect_tiktok_origin).
# Roman-Urdu forms included: "tiktok pe / par / se" is how reposters
# credit the source in the corpus's language mix.
ORIGIN_PHRASES = (
    "from tiktok",
    "via tiktok",
    "reposted from tiktok",
    "repost from tiktok",
    "tiktok repost",
    "credit tiktok",
    "tiktok credit",
    "source tiktok",
    "tiktok viral",
    "tiktok clip",
    "tiktok video",
    "tiktok live",
    "tiktok pe",
    "tiktok par",
    "tiktok per",
    "tiktok py",
    "tiktok se",
    "tiktok se liya",
    "tiktok par viral",
    "tiktok original",
)

# Confidence ladder (see TikTokOriginSignal docstring).
CONF_URL = 0.95
CONF_PHRASE_ON_SURFACE = 0.9
CONF_PHRASE_OFF_SURFACE = 0.8
CONF_BARE_TOKEN_ON_SURFACE = 0.75


def _surface_of(packet: AssetPacket) -> str | None:
    """Map a packet to one of the three triangulation surfaces, else None.

    Metrics tag first (collector-owned); URL path as fallback, because
    the live RSS collector does not tag Shorts/Reels in metrics.
    Instagram counts on ``/reel/`` AND ``/p/`` URLs: the live IG
    collector surfaces the creator's own cross-posts as ``/p/`` feed
    posts (e.g. Ducky "Reverse", https://www.instagram.com/p/DYRQUCdIOG3/,
    no ``repost`` tag), and a ``/p/`` post is the same cross-post
    target as a Reel for triangulation — the shared-entity / Jaccard
    match and the 48h window in ``triangulate`` still gate it, so an
    unrelated ``/p/`` post cannot corroborate an event it does not
    match. Surface label stays ``instagram_reels`` (the SOP's one
    Instagram triangulation surface); only the URL shapes that map
    onto it widened.
    """
    metrics = packet.metrics or {}
    url = (packet.source_url or "").lower()
    if packet.platform == "youtube" and (
        metrics.get("short") or "/shorts/" in url
    ):
        return "youtube_shorts"
    if packet.platform == "instagram" and (
        metrics.get("repost") or "/reel/" in url or "/p/" in url
    ):
        return "instagram_reels"
    if packet.platform == "x" and metrics.get("clip_account"):
        return "x_clips"
    return None


def find_tiktok_urls(text: str) -> list[str]:
    """TikTok URLs embedded in a packet's text, in order, de-duplicated."""
    seen: list[str] = []
    for url in TIKTOK_URL_RE.findall(text or ""):
        if url not in seen:
            seen.append(url)
    return seen


def find_origin_marker(text: str, on_repost_surface: bool) -> tuple[str, float] | None:
    """Best origin marker in ``text`` -> (phrase, confidence), else None.

    An origin phrase flags anywhere; a bare "tiktok" token flags only on
    a repost surface (a Short/Reel/clip post tagged #tiktok is plausibly
    a TikTok repost, while long-form text mentioning TikTok is usually
    reporting ON TikTok, not reposting FROM it).
    """
    n_text = normalize_text(text)
    if not n_text:
        return None
    # Longest phrase first so "reposted from tiktok" wins over "from tiktok".
    for phrase in sorted(ORIGIN_PHRASES, key=len, reverse=True):
        if phrase in n_text:
            conf = (
                CONF_PHRASE_ON_SURFACE if on_repost_surface
                else CONF_PHRASE_OFF_SURFACE
            )
            return phrase, conf
    if on_repost_surface and "tiktok" in tokenize(text):
        return "tiktok", CONF_BARE_TOKEN_ON_SURFACE
    return None


def detect_tiktok_origin(packet: AssetPacket) -> TikTokOriginSignal | None:
    """Flag one non-TikTok packet as TikTok-origin content, else None.

    Direct TikTok packets return None: they are direct evidence, counted
    by ``tiktok_coverage``, not triangulation. A TikTok URL in the text
    wins over a marker (strongest evidence). Nothing here fetches a
    TikTok URL — see ``enqueue_tiktok_urls`` for the human handoff.
    """
    if packet.platform == "tiktok":
        return None
    urls = find_tiktok_urls(packet.text)
    if urls:
        return TikTokOriginSignal(
            packet_id=packet.packet_id,
            platform=packet.platform,
            source_url=packet.source_url,
            kind="tiktok_url",
            evidence=urls[0],
            confidence=CONF_URL,
            captured_at=packet.captured_at,
        )
    surface = _surface_of(packet)
    marker = find_origin_marker(packet.text, on_repost_surface=bool(surface))
    if marker is None:
        return None
    phrase, conf = marker
    return TikTokOriginSignal(
        packet_id=packet.packet_id,
        platform=packet.platform,
        source_url=packet.source_url,
        kind="origin_marker",
        evidence=phrase,
        confidence=conf,
        captured_at=packet.captured_at,
    )


def scan_packets_for_tiktok_origin(
    packets: list[AssetPacket],
) -> list[TikTokOriginSignal]:
    """Flag every TikTok-origin packet in a list, in packet order."""
    signals = []
    for packet in packets:
        signal = detect_tiktok_origin(packet)
        if signal is not None:
            signals.append(signal)
    return signals


def find_tiktok_spillover(
    packets: list[AssetPacket],
    window_hours: float = 48.0,
    min_jaccard: float = 0.30,
) -> list[dict]:
    """Task 44 angle: TikTok-origin incidents jumping onto other surfaces.

    For each TikTok-origin packet, the same-incident packets on a
    DIFFERENT platform inside the window (token Jaccard >= threshold).
    Only origins with at least one spillover packet are returned, as
    ``{origin_packet_id, origin_url, origin_kind, evidence, confidence,
    origin_at, spillover: [{platform, url, at, similarity}]}``.
    """
    by_id = {p.packet_id: p for p in packets}
    out = []
    for signal in scan_packets_for_tiktok_origin(packets):
        origin = by_id[signal.packet_id]
        hits = []
        for other in packets:
            if other.packet_id == origin.packet_id:
                continue
            if other.platform == origin.platform:
                continue
            if abs(hours_between(origin.captured_at, other.captured_at)) > window_hours:
                continue
            sim = jaccard(origin.text, other.text)
            if sim >= min_jaccard:
                hits.append({
                    "platform": other.platform,
                    "url": other.source_url,
                    "at": other.captured_at,
                    "similarity": round(sim, 3),
                })
        if hits:
            hits.sort(key=lambda h: h["at"])
            out.append({
                "origin_packet_id": signal.packet_id,
                "origin_url": signal.source_url,
                "origin_kind": signal.kind,
                "evidence": signal.evidence,
                "confidence": signal.confidence,
                "origin_at": signal.captured_at,
                "spillover": hits,
            })
    return out


def enqueue_tiktok_urls(packets: list[AssetPacket], queue, now: str | None = None) -> list[dict]:
    """Enqueue every TikTok URL found in other surfaces' packets.

    ``queue`` is any object with the ``BookmarkQueue`` interface
    (``enqueue(url, handle, surface, reason, now=None)`` and
    ``open_items()``) — duck-typed so this slice does not import s02.
    Sources: TikTok URLs embedded in any packet's text, plus the
    ``source_url`` of direct TikTok packets. URLs already open in the
    queue are skipped, never re-enqueued. The TikTok URL itself is
    NEVER fetched here: the bookmark is for human Gemini Web reading
    (SOP tasks 4, 12, 43).
    """
    already_open = {item.get("url") for item in queue.open_items()}
    created: list[dict] = []
    seen: set[str] = set()
    for packet in packets:
        urls = find_tiktok_urls(packet.text)
        if packet.platform == "tiktok":
            src = packet.source_url or ""
            if TIKTOK_URL_RE.search(src):
                urls = urls + [src] if src not in urls else urls
        for url in urls:
            if url in seen or url in already_open:
                continue
            seen.add(url)
            created.append(queue.enqueue(
                url,
                packet.creator_handle,
                "tiktok",
                f"TikTok URL found in {packet.platform} packet "
                f"{packet.packet_id} (task 43 triangulation) — "
                "human Gemini Web reading only; never fetched automatically",
                now=now,
            ))
    return created


def _matches(packet: AssetPacket, event_text: str, entities: list[str],
             min_jaccard: float) -> tuple[bool, float]:
    """True when the packet plausibly republishes the same event.

    Entity path is text first, then creator_handle: a repost caption
    often names nobody (e.g. an Instagram /p/ post whose text is just
    "Reverse @fourpakistan_") while the entity lives only in the
    poster's handle. Handles are spaceless tokens, so the entity is
    compared both as-is and space-compacted ("Creator Alpha" matches
    "@creator_alpha"); both comparisons use the same normalisation
    (``normalize_text``) as the text check. Text matching is unchanged.
    """
    if entities:
        n_text = normalize_text(packet.text)
        n_handle = normalize_text(packet.creator_handle or "")
        n_handle_compact = n_handle.replace(" ", "")
        shared = [
            e for e in entities
            if normalize_text(e) in n_text
            or normalize_text(e) in n_handle
            or normalize_text(e).replace(" ", "") in n_handle_compact
        ]
        if shared:
            return True, jaccard(packet.text, event_text)
        return False, 0.0
    sim = jaccard(packet.text, event_text)
    return sim >= min_jaccard, sim


def triangulate(
    event_id: str,
    event_text: str,
    event_entities: list[str],
    event_at: str,
    packets: list[AssetPacket],
    window_hours: float = 48.0,
    min_jaccard: float = 0.30,
) -> TriangulationResult:
    """Triangulate one (possibly TikTok-origin) event from repost surfaces.

    ``packets`` is the unified-feed output. A corroboration is the earliest
    matching packet per triangulation surface inside the window. Coverage is
    corroborating surfaces / 3. Verdict: corroborated (>= 2 surfaces),
    weak (1 surface), unconfirmed (0).
    """
    tiktok_direct = any(
        p.platform == "tiktok"
        and (not event_entities or any(normalize_text(e) in normalize_text(p.text) for e in event_entities))
        for p in packets
    )
    best: dict[str, dict] = {}
    for packet in packets:
        surface = _surface_of(packet)
        if surface is None:
            continue
        if abs(hours_between(event_at, packet.captured_at)) > window_hours:
            continue
        ok, sim = _matches(packet, event_text, event_entities, min_jaccard)
        if not ok:
            continue
        current = best.get(surface)
        if current is None or packet.captured_at < current["at"]:
            best[surface] = {
                "platform": surface,
                "url": packet.source_url,
                "at": packet.captured_at,
                "similarity": round(sim, 3),
            }
    corroborations = [best[s] for s in TRIANGULATION_SURFACES if s in best]
    coverage = round(len(corroborations) / len(TRIANGULATION_SURFACES), 3)
    verdict = (
        "corroborated" if len(corroborations) >= 2
        else "weak" if corroborations else "unconfirmed"
    )
    return TriangulationResult(
        event_id=event_id,
        tiktok_direct=tiktok_direct,
        corroborations=corroborations,
        coverage=coverage,
        verdict=verdict,
    )


def tiktok_coverage(packets: list[AssetPacket]) -> dict:
    """Blind-spot gauge: share of packets that are direct TikTok evidence.

    Historical baseline is 8/78 transcripts; this is the number the SOP
    wants driven up by triangulation, not by riskier TikTok scraping.
    """
    total = len(packets)
    direct = sum(1 for p in packets if p.platform == "tiktok")
    return {
        "total_packets": total,
        "tiktok_direct": direct,
        "tiktok_direct_share": round(direct / total, 3) if total else 0.0,
    }
