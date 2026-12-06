"""Public RSS/Atom adapter (task 13 support).

Reads a public feed with stdlib ``urllib`` only — no paid API, no login.
The opener and the sleep function are injectable so tests run entirely
offline against fixture bytes. A minimum per-host interval (default
2s, SOP pacing) is enforced between fetches.
"""

from __future__ import annotations

import hashlib
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from mittified_monitor.core.models import AssetPacket, utcnow

ATOM_NS = "{http://www.w3.org/2005/Atom}"

# Per-host last-fetch times (monotonic), shared across ALL adapter
# instances. The 2026-12-06 NEWS wiring put five feeds on one host
# (news.google.com); instance-level pacing alone let them fire
# back-to-back, breaking the SOP >= 2s per-host rule. The host clock
# is enforced in _pace() alongside the instance clock. Tests reset
# this dict directly (see s05 test_news_feeds.py).
_HOST_LAST_FETCH: dict[str, float] = {}
# Podcast RSS feeds name the show/author in namespaced tags, not plain
# <author>: Dublin Core <dc:creator> and <itunes:author>. Without these,
# every podcast packet carried an empty creator_handle and the sweep's
# attribution gate (task 17) blocked it as missing_attribution.
DC_NS = "{http://purl.org/dc/elements/1.1/}"
ITUNES_NS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"

# An episode counts as long-form (task 46) at 20 minutes or more.
LONG_FORM_SECONDS = 20 * 60


def _parse_duration_seconds(text: str) -> int | None:
    """Parse an <itunes:duration> value (HH:MM:SS, MM:SS, or seconds)."""
    text = (text or "").strip()
    if not text:
        return None
    try:
        parts = [int(p) for p in text.split(":")]
    except ValueError:
        return None
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        minutes, seconds = parts
        return minutes * 60 + seconds
    if len(parts) == 3:
        hours, minutes, seconds = parts
        return hours * 3600 + minutes * 60 + seconds
    return None


def _text(elem, tag: str) -> str:
    found = elem.find(tag)
    if found is not None and found.text:
        return found.text.strip()
    return ""


def _entry_to_packet(entry: ET.Element, feed_url: str, surface: str,
                    now: str, default_handle: str = "") -> AssetPacket | None:
    """One Atom <entry> or RSS <item> -> AssetPacket (None when unusable).

    ``default_handle`` is the channel/show-level author, used when an
    individual item names no author of its own. On the ``podcasts``
    surface the packet is marked ``kind="podcast"`` with a ``podcast``
    metric, and an <itunes:duration> marks long-form episodes.
    """
    if entry.tag.endswith("entry"):  # Atom (e.g. YouTube channel feed)
        title = _text(entry, f"{ATOM_NS}title")
        link_el = entry.find(f"{ATOM_NS}link")
        url = link_el.get("href", "") if link_el is not None else ""
        published = _text(entry, f"{ATOM_NS}published") or _text(
            entry, f"{ATOM_NS}updated")
        author_el = entry.find(f"{ATOM_NS}author/{ATOM_NS}name")
        handle = author_el.text.strip() if author_el is not None \
            and author_el.text else ""
        video_id = _text(entry, f"{ATOM_NS}id")
        duration_s = None
    else:  # RSS 2.0 <item>
        title = _text(entry, "title")
        # Episode URL: <link> first; some hosts (e.g. Buzzsprout) omit
        # <link> on most items, so fall back to a URL-shaped <guid> and
        # then to the <enclosure> audio URL — all real public episode
        # URLs. Without this, 27 of 30 Buzzsprout items were dropped.
        url = _text(entry, "link")
        guid = _text(entry, "guid")
        if not url and guid \
                and urllib.parse.urlparse(guid).scheme in ("http", "https"):
            url = guid
        if not url:
            enclosure_el = entry.find("enclosure")
            if enclosure_el is not None:
                enc_url = (enclosure_el.get("url") or "").strip()
                if urllib.parse.urlparse(enc_url).scheme in (
                        "http", "https"):
                    url = enc_url
        published = _text(entry, "pubDate")
        handle = (_text(entry, "author")
                  or _text(entry, f"{DC_NS}creator")
                  or _text(entry, f"{ITUNES_NS}author")
                  or _text(entry, "source")
                  or default_handle)
        video_id = guid or url
        duration_s = _parse_duration_seconds(
            _text(entry, f"{ITUNES_NS}duration"))
    if not url or not title:
        return None
    # Stable id: builtin hash() is salted per process (PYTHONHASHSEED), so
    # ids changed on every CLI run and the sweep dedupe never matched —
    # the 2026-12-06 live sweep re-stored all 30 packets on its 2nd run.
    # sha256 of the same key is identical in every process.
    key = f"{surface}|{video_id or url}"
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    packet_id = f"rss-{int(digest[:12], 16) % 10**10:010d}"
    metrics: dict = {"published": published, "feed_url": feed_url}
    kind = "post"
    if surface == "podcasts":
        kind = "podcast"
        metrics["podcast"] = True
        if duration_s is not None:
            metrics["duration_seconds"] = duration_s
            metrics["long_form"] = duration_s >= LONG_FORM_SECONDS
    elif surface == "youtube" and ("/watch?v=" in url or "/shorts/" in url):
        # Option A (2026-12-06, Bushra's call): a YouTube RSS upload is a
        # real video, not a text post. Label it a clip at the source so
        # s07 and s08 agree on receipts. The guard is URL-shaped on
        # purpose: a Community /post/ URL stays kind="post" and can never
        # pass as a video receipt. Scoped to the youtube surface: a news
        # item merely linking to a YouTube video stays a post (it is a
        # news report, and s08 counts news+post as corroboration).
        kind = "clip"
    return AssetPacket(
        packet_id=packet_id,
        source_url=url,
        captured_at=now,
        creator_handle=handle,
        platform=surface,
        kind=kind,
        text=title,
        metrics=metrics,
    )


class RssAdapter:
    """Poll one public RSS/Atom feed. ``surface`` is the SOP surface name."""

    def __init__(self, feed_url: str, surface: str = "youtube",
                 opener=None, sleep=None, min_interval_s: float = 2.0):
        self.feed_url = feed_url
        self.surface = surface
        self._opener = opener or self._default_opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0

    @staticmethod
    def _default_opener(url: str) -> bytes:
        req = urllib.request.Request(url, headers={
            "User-Agent": "MittifiedMonitor/1.0 (public RSS reader)",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()

    def _pace(self) -> None:
        # Instance clock AND the shared per-host clock: five NEWS feeds
        # share news.google.com, so instance pacing alone lets them fire
        # back-to-back. Wait the longer of the two gaps, then stamp both.
        now = time.monotonic()
        host = urllib.parse.urlparse(self.feed_url).netloc
        wait = 0.0
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - elapsed)
        host_elapsed = now - _HOST_LAST_FETCH.get(host, 0.0)
        if host_elapsed < self._min_interval_s:
            wait = max(wait, self._min_interval_s - host_elapsed)
        if wait > 0:
            self._sleep(wait)
        self._last_fetch = time.monotonic()
        _HOST_LAST_FETCH[host] = self._last_fetch

    def poll(self, ctx) -> list[AssetPacket]:
        """SurfaceAdapter protocol: delegate to fetch with the sweep time."""
        return self.fetch(now=ctx.now or None)

    def fetch(self, now: str | None = None) -> list[AssetPacket]:
        """Fetch + parse the feed. Returns packets (empty on bad feed)."""
        now = now or utcnow()
        self._pace()
        raw = self._opener(self.feed_url)
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            return []
        # Channel/show-level author: fallback handle for items that name
        # no author of their own. Podcast-only: podcast RSS names the show
        # at <channel> level (<itunes:author>); on other surfaces the
        # channel title is not an author (e.g. a subreddit name), so those
        # items keep an empty handle rather than a wrong one.
        default_handle = ""
        if self.surface == "podcasts":
            channel = root.find("channel")
            if channel is not None:
                default_handle = (
                    _text(channel, "author")
                    or _text(channel, f"{ITUNES_NS}author")
                    or _text(channel, "title")
                )
        packets = []
        for entry in root.iter():
            if entry.tag.endswith("entry") or entry.tag == "item":
                packet = _entry_to_packet(entry, self.feed_url, self.surface,
                                          now, default_handle)
                if packet is not None:
                    packets.append(packet)
        return packets
