"""Public-feed / RSS client — SOP task 1 ($0 public feeds only).

Reads only unauthenticated public feeds (RSS 2.0, Atom, JSON Feed) over
plain HTTPS. No API key, no login, no paid endpoint is ever accepted:
a config carrying credentials or an API key is refused outright.
Transport is injectable so tests use recorded samples and never touch a
real platform.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

USER_AGENT = "MittifiedMonitor/0.1 (public RSS reader; $0, no login)"


class FeedRefusedError(ValueError):
    """Raised when a feed config violates the $0 / public-only rule."""


@dataclass(frozen=True)
class FeedItem:
    guid: str
    url: str
    title: str = ""
    text: str = ""
    published_at: str | None = None  # ISO-8601 UTC, when the feed supplies it
    reply_count: int | None = None  # public reply/comment count, if present
    creator_handle: str = ""  # never invented; "" when the feed omits it


@dataclass(frozen=True)
class FeedConfig:
    name: str
    platform: str  # youtube | instagram | x | facebook | tiktok | news
    url: str
    kind: str = "auto"  # rss | atom | json | auto


@dataclass
class FetchResult:
    items: list = field(default_factory=list)
    status: int = 0
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    error: str = ""


def validate_feed_config(config: FeedConfig) -> None:
    """Refuse anything that is not a $0 unauthenticated public feed."""
    parts = urlsplit(config.url)
    if parts.scheme not in ("http", "https"):
        raise FeedRefusedError(
            f"feed {config.name!r}: only http/https public feeds, got {parts.scheme!r}"
        )
    if parts.username is not None or parts.password is not None:
        raise FeedRefusedError(
            f"feed {config.name!r}: credentials embedded in URL are refused"
        )
    if config.kind not in ("auto", "rss", "atom", "json"):
        raise FeedRefusedError(f"feed {config.name!r}: unknown kind {config.kind!r}")


def validate_no_api_key(extra: dict | None) -> None:
    """Refuse any config extras that smell like paid/auth-gated access."""
    for key in (extra or {}):
        lowered = key.lower()
        if any(tok in lowered for tok in ("api_key", "apikey", "token", "auth", "secret", "password")):
            raise FeedRefusedError(
                f"feed config key {key!r} looks like paid/auth-gated access — refused"
            )


def _parse_date(raw: str | None) -> str | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        return parsedate_to_datetime(raw).isoformat()
    except (ValueError, TypeError):
        return raw  # keep the feed's own string; never invent a date


def _text(elem) -> str:
    return (elem.text or "").strip() if elem is not None else ""


def _parse_rss(root: ET.Element) -> list[FeedItem]:
    items: list[FeedItem] = []
    slash_ns = "{http://purl.org/rss/1.0/modules/slash/}"
    for it in root.iter("item"):
        link = _text(it.find("link"))
        guid = _text(it.find("guid")) or link
        title = _text(it.find("title"))
        text = _text(it.find("description"))
        comments = it.find(f"{slash_ns}comments")
        reply_count = None
        if comments is not None:
            try:
                reply_count = int((comments.text or "").strip())
            except ValueError:
                reply_count = None
        items.append(
            FeedItem(
                guid=guid or link,
                url=link,
                title=title,
                text=text,
                published_at=_parse_date(_text(it.find("pubDate")) or None),
                reply_count=reply_count,
            )
        )
    return items


def _parse_atom(root: ET.Element) -> list[FeedItem]:
    ns = "{http://www.w3.org/2005/Atom}"
    items: list[FeedItem] = []
    for entry in root.iter(f"{ns}entry"):
        link = ""
        for ln in entry.findall(f"{ns}link"):
            if ln.get("rel") in (None, "alternate"):
                link = ln.get("href") or ""
                break
        entry_id = _text(entry.find(f"{ns}id")) or link
        title = _text(entry.find(f"{ns}title"))
        text = _text(entry.find(f"{ns}summary")) or _text(entry.find(f"{ns}content"))
        published = _text(entry.find(f"{ns}published")) or _text(entry.find(f"{ns}updated"))
        items.append(
            FeedItem(
                guid=entry_id,
                url=link,
                title=title,
                text=text,
                published_at=published or None,
            )
        )
    return items


def _parse_json_feed(data: dict) -> list[FeedItem]:
    items: list[FeedItem] = []
    for it in data.get("items", []):
        items.append(
            FeedItem(
                guid=str(it.get("id") or it.get("url") or ""),
                url=str(it.get("url") or ""),
                title=str(it.get("title") or ""),
                text=str(it.get("content_text") or it.get("summary") or ""),
                published_at=it.get("date_published"),
            )
        )
    return items


def parse_feed_bytes(body: bytes, kind: str = "auto") -> list[FeedItem]:
    """Parse RSS / Atom / JSON Feed bytes. Raises ValueError on bad input."""
    text = body.decode("utf-8", errors="replace")
    stripped = text.lstrip()
    if kind in ("auto", "json") and stripped.startswith("{"):
        return _parse_json_feed(json.loads(text))
    if kind == "json":
        raise ValueError("expected JSON Feed, got non-JSON body")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ValueError(f"unparseable feed body: {exc}") from exc
    tag = root.tag.lower()
    if "feed" in tag:
        return _parse_atom(root)
    return _parse_rss(root)


def _default_transport(url: str, timeout: float = 15.0):
    """Plain stdlib fetch: fresh opener, no cookie jar, no auth, no proxy."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    opener = urllib.request.build_opener()  # no CookieProcessor attached
    with opener.open(req, timeout=timeout) as resp:
        return resp.status, dict(resp.headers.items()), resp.read()


class PublicFeedClient:
    """$0 public-feed client. Transport injectable for tests."""

    def __init__(self, transport=None):
        self._transport = transport or _default_transport

    def fetch(self, config: FeedConfig) -> FetchResult:
        validate_feed_config(config)
        try:
            status, headers, body = self._transport(config.url)
        except urllib.error.HTTPError as exc:
            try:
                body = exc.read()
            except Exception:
                body = b""
            return FetchResult(status=exc.code, headers=dict(exc.headers.items()), body=body,
                               error=f"HTTP {exc.code}")
        except Exception as exc:  # network down, DNS, timeout — transport error
            return FetchResult(status=0, error=f"transport error: {exc}")
        if status != 200:
            return FetchResult(status=status, headers=headers, body=body,
                               error=f"HTTP {status}")
        try:
            items = parse_feed_bytes(body, config.kind)
        except ValueError as exc:
            return FetchResult(status=status, headers=headers, body=body, error=str(exc))
        return FetchResult(items=items, status=status, headers=headers, body=body)
