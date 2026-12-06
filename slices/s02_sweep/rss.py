"""Public RSS/Atom adapter (task 13 support).

Reads a public feed with stdlib ``urllib`` only — no paid API, no login.
The opener and the sleep function are injectable so tests run entirely
offline against fixture bytes. A minimum per-host interval (default
2s, SOP pacing) is enforced between fetches.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

try:
    from mittified_monitor.core.models import AssetPacket, utcnow
except ImportError:  # running as a bare script: python rss.py ...
    # src/ is ../../src from this file; add it so the CLI works
    # standalone without PYTHONPATH. A no-op when imported normally
    # (tests/conftest already put src/ on sys.path).
    sys.path.insert(0, os.path.normpath(os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "..", "src")))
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


def _try_parse_published(raw: str) -> datetime | None:
    """Parse an RFC-2822 or ISO-8601 date to an aware UTC datetime.

    Returns None when the value cannot be parsed. Naive values are
    treated as UTC: an RSS <pubDate> without a zone and an ISO value
    without an offset both mean the feed's own clock, and UTC is the
    only sane assumption for public feeds.
    """
    text = (raw or "").strip()
    if not text:
        return None
    dt = None
    try:
        dt = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        dt = None
    if dt is None:
        # parsedate_to_datetime rejects date-only RFC-2822 (no time),
        # e.g. "Tue, 24 Feb 2026" — a real pubDate shape in the store.
        for fmt in ("%a, %d %b %Y", "%d %b %Y"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_published(raw: str) -> str:
    """Normalize a feed published date to ISO-8601 UTC.

    RFC-2822 (RSS <pubDate>, e.g. "Thu, 03 Dec 2026 06:41:12 GMT" or
    "Tue, 24 Feb 2026") and ISO-8601 (Atom <published>) both become
    e.g. "2026-12-03T06:41:12+00:00". Already-ISO values pass through
    unchanged (modulo a "Z" suffix becoming "+00:00").

    Unparseable (or empty) values are returned unchanged — the caller
    records metrics["published_parse_failed"] instead of crashing or
    dropping the packet. Importable by gates/clustering as the fallback
    for already-stored rows: ``normalize_published(row["metrics"]
    .get("published", ""))``.
    """
    dt = _try_parse_published(raw)
    if dt is None:
        return raw or ""
    return dt.isoformat(timespec="seconds")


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
    # FIX 5 (2026-12-06): normalize published to ISO-8601 UTC at ingest.
    # News <pubDate> arrives RFC-2822 ("Thu, 03 Dec 2026 06:41:12 GMT")
    # and anything parsing it with fromisoformat failed, so published-
    # date proximity and freshness were broken. metrics["published"]
    # now always holds the ISO string; metrics["published_iso"] is the
    # same value as the one canonical key for downstream code. An
    # unparseable value keeps the raw string and sets
    # metrics["published_parse_failed"]=True — the packet is never
    # dropped and the sweep never crashes over a bad date.
    parsed = _try_parse_published(published)
    if parsed is not None:
        published_iso = parsed.isoformat(timespec="seconds")
        metrics: dict = {"published": published_iso,
                         "published_iso": published_iso,
                         "feed_url": feed_url}
    elif published:
        metrics = {"published": published, "feed_url": feed_url,
                   "published_parse_failed": True}
    else:
        metrics = {"published": "", "feed_url": feed_url}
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


# --- FIX 5 backfill: normalize already-stored rows -----------------------
_RFC_WEEKDAYS = ("Mon,", "Tue,", "Wed,", "Thu,", "Fri,", "Sat,", "Sun,")


def backfill_published(data_dir, dry_run: bool = False) -> dict:
    """Backfill-normalize metrics["published"] in <data_dir>/packets.jsonl.

    Every stored row's published value is run through
    :func:`normalize_published`; rows that change get
    metrics["published"] = ISO and metrics["published_iso"] = ISO, and
    any stale metrics["published_parse_failed"] flag is cleared. Rows
    whose value cannot be parsed keep the raw string and gain
    metrics["published_parse_failed"]=True. Rows already ISO and rows
    with no published value are left untouched.

    The file is rewritten via a temp file + os.replace, so a crash
    mid-run never leaves a half-written store. Malformed (non-JSON)
    lines are preserved verbatim.

    NEVER run this on the live store without a backup first — the sweep
    now normalizes at ingest, so this exists only for rows stored
    before FIX 5. Usage (from the project root, venv python)::

        python slices/s02_sweep/rss.py backfill <data_dir> [--dry-run]

    Returns a counts dict: total, rfc_before (weekday-prefixed RFC-2822
    values), normalized, already_iso, parse_failed, no_date, plus
    "examples" (up to 3 before/after pairs) and "failed_examples"
    (up to 5 unparseable values).
    """
    path = os.path.join(str(data_dir), "packets.jsonl")
    counts = {"total": 0, "rfc_before": 0, "normalized": 0,
              "already_iso": 0, "parse_failed": 0, "no_date": 0,
              "examples": [], "failed_examples": []}
    if not os.path.exists(path):
        return counts
    out_lines: list[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError:
                out_lines.append(stripped)
                continue
            counts["total"] += 1
            metrics = row.get("metrics") or {}
            raw = metrics.get("published", "")
            if not raw:
                counts["no_date"] += 1
                out_lines.append(json.dumps(row, ensure_ascii=False))
                continue
            if raw.startswith(_RFC_WEEKDAYS):
                counts["rfc_before"] += 1
            parsed = _try_parse_published(raw)
            if parsed is None:
                counts["parse_failed"] += 1
                metrics["published_parse_failed"] = True
                if len(counts["failed_examples"]) < 5:
                    counts["failed_examples"].append(
                        (row.get("packet_id", ""), raw))
            else:
                iso = parsed.isoformat(timespec="seconds")
                if iso == raw:
                    counts["already_iso"] += 1
                else:
                    counts["normalized"] += 1
                    metrics["published"] = iso
                    metrics["published_iso"] = iso
                    metrics.pop("published_parse_failed", None)
                    if len(counts["examples"]) < 3:
                        counts["examples"].append(
                            (row.get("packet_id", ""), raw, iso))
            row["metrics"] = metrics
            out_lines.append(json.dumps(row, ensure_ascii=False))
    if not dry_run:
        tmp_path = path + ".backfill_tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write("\n".join(out_lines) + "\n")
        os.replace(tmp_path, path)
    return counts


if __name__ == "__main__":
    import argparse

    _parser = argparse.ArgumentParser(
        description="Backfill-normalize stored packet published dates "
                    "to ISO-8601 (FIX 5).")
    _parser.add_argument("command", choices=["backfill"])
    _parser.add_argument("data_dir", help="store dir holding packets.jsonl")
    _parser.add_argument("--dry-run", action="store_true",
                         help="report counts without writing")
    _args = _parser.parse_args()
    _result = backfill_published(_args.data_dir, dry_run=_args.dry_run)
    print(json.dumps(_result, indent=2, ensure_ascii=False))
