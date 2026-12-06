"""Tasks 42/47 — verified live NEWS feeds for the sweep.

Every URL in :data:`VERIFIED_FEEDS` was fetched live on 2026-12-06 and
returned HTTP 200 with real ``<item>`` entries (real headlines, real
outlet URLs, real dates). Nothing here is guessed: feeds that failed
verification are recorded in :data:`DROPPED_FEEDS` with the evidence
and are NOT wired.

Feed choice (task 42: pair creator feeds with PK/IN news desks, FIR /
court notices, TV outlets so off-platform scandals never catch the
channel late):

 - Google News RSS *search* feeds are the pairing mechanism: each query
  is a creator name / creator-drama topic, so the feed only returns
  stories about that creator — a general outlet homepage feed would
  flood the news surface with unrelated politics/sport and starve the
  sweep's total item budget (200).
- Query URLs carry NO percent-encoding on purpose: the queries are
  unquoted terms (``q=Ducky+Bhai``), verified live to return the same
  100 items as the quoted form. ``configparser`` (``load_config``)
  raises ``InterpolationSyntaxError`` on ANY ``%`` in a value, so a
  ``%22``-quoted query URL in config.ini would crash ``--sweep``
  before any feed runs. Never re-add ``%`` to a feed URL without
  first switching ``load_config`` to ``interpolation=None``.
- One general PK desk is wired as the backstop: Dawn's homepage feed,
  the paper-of-record desk, for stories the targeted queries miss.
- The Indian desk is a Google News search feed (``gl=IN``), not a
  general Indian homepage feed, for the same flood reason.

How this plugs into the sweep: ``__main__ --sweep`` builds one
``RssAdapter(url, surface="news")`` per ``[mirrors] news`` entry, so
the merge is a config change — :func:`config_lines` returns the exact
lines to paste. :func:`news_adapters` builds the same adapters in
code (tests / operator tooling). Packets land in ``packets.jsonl``
with ``platform="news"`` and ``creator_handle`` = the outlet name
(Google News RSS carries the outlet in ``<source>``; see the rss.py
note — without it the attribution gate blocks every news packet).

Pairing/escalation over swept packets lives in
:func:`pair_swept_news`, which runs the existing task-42 pairing
(``news_pairing.pair_with_news``) plus the task-47 escalation check
(``escalation.check_escalation``) for every creator packet.
"""

from __future__ import annotations

from dataclasses import dataclass

from s02_sweep.rss import RssAdapter

from .escalation import check_escalation
from .models import EscalationAlert, NewsPair
from .news_pairing import NewsDesk, pair_with_news
from .textutil import normalize_text

VERIFIED_ON = "2026-12-06"


@dataclass(frozen=True)
class NewsFeed:
    """One verified public news RSS feed."""

    feed_id: str
    url: str
    desk_id: str  # resolves via desks_for_feeds() for task-42 pairing
    kind: str  # news | tv | fir | court | police
    region: str  # pk | in | other
    notes: str = ""
    verified_on: str = VERIFIED_ON


# Live-verified 2026-12-06 (HTTP 200 + real <item> entries):
#   gnews_ducky  100 items, e.g. "YouTuber Ducky Bhai indicted in
#                gambling app promotion case - Dawn" (09 Feb 2026)
#   gnews_rajab  100 items, e.g. "Lahore court sets August 18 to indict
#                TikToker Rajab Butt, 4 others in sexual assault case -
#                Dawn" (11 Aug 2026)
#   gnews_pk_yt  100 items, e.g. "Another Indian filmworkers' union calls
#                for restrictions on Pakistani content on YouTube - Dawn"
#                (03 Dec 2026)
#   gnews_yt_fir  77 items, e.g. "YouTuber Rehan Tariq handed over to
#                NCCIA on six-day physical remand over blasphemy, PECA
#                charges" (08 Jul 2026)
#   gnews_in_yt  100 items, e.g. "V Harish: YouTuber arrested after Indian
#                finance influencer's suicide - BBC" (22 Oct 2026)
#   dawn_home     28 items, e.g. "US army executes Fort Hood shooter Nidal
#                Hasan by firing squad" (06 Dec 2026)
VERIFIED_FEEDS: tuple[NewsFeed, ...] = (
    NewsFeed(
        feed_id="gnews_ducky_bhai",
        url="https://news.google.com/rss/search?q=Ducky+Bhai&hl=en-PK&gl=PK&ceid=PK:en",
        desk_id="gnews_pk",
        kind="news",
        region="pk",
        notes="Google News PK search: Ducky Bhai",
    ),
    NewsFeed(
        feed_id="gnews_rajab_butt",
        url="https://news.google.com/rss/search?q=Rajab+Butt&hl=en-PK&gl=PK&ceid=PK:en",
        desk_id="gnews_pk",
        kind="news",
        region="pk",
        notes="Google News PK search: Rajab Butt",
    ),
    NewsFeed(
        feed_id="gnews_pk_youtuber",
        url="https://news.google.com/rss/search?q=Pakistani+YouTuber&hl=en-PK&gl=PK&ceid=PK:en",
        desk_id="gnews_pk",
        kind="news",
        region="pk",
        notes="Google News PK search: Pakistani YouTuber (broad creator net)",
    ),
    NewsFeed(
        feed_id="gnews_yt_fir",
        url="https://news.google.com/rss/search?q=YouTuber+FIR+Pakistan&hl=en-PK&gl=PK&ceid=PK:en",
        desk_id="gnews_pk",
        kind="news",
        region="pk",
        notes="Google News PK search: YouTuber FIR Pakistan (task-47 trigger net)",
    ),
    NewsFeed(
        feed_id="gnews_in_youtuber",
        url="https://news.google.com/rss/search?q=Indian+YouTuber+arrested&hl=en-IN&gl=IN&ceid=IN:en",
        desk_id="gnews_in",
        kind="news",
        region="in",
        notes="Google News IN search: Indian YouTuber arrested",
    ),
    NewsFeed(
        feed_id="dawn_home",
        url="https://www.dawn.com/feeds/home",
        desk_id="dawn_home",
        kind="news",
        region="pk",
        notes="Dawn homepage feed — general PK desk backstop",
    ),
)


@dataclass(frozen=True)
class DroppedFeed:
    """A candidate feed that FAILED live verification — never wire it."""

    feed_id: str
    url: str
    evidence: str


# Tried live 2026-12-06, dropped with the evidence shown. Do NOT
# re-add one of these without re-verifying it live first.
DROPPED_FEEDS: tuple[DroppedFeed, ...] = (
    DroppedFeed(
        feed_id="tribune_home",
        url="https://tribune.com.pk/feed/",
        evidence="HTTP 403 Forbidden (2026-12-06)",
    ),
    DroppedFeed(
        feed_id="samaa_home",
        url="https://www.samaa.tv/feed/",
        evidence="HTTP 403 Forbidden (2026-12-06)",
    ),
    DroppedFeed(
        feed_id="dunya_home",
        url="https://dunyanews.tv/rss/",
        evidence="HTTP 200 but body is an HTML page, not RSS — ET.ParseError",
    ),
    DroppedFeed(
        feed_id="thenews_home",
        url="https://www.thenews.com.pk/rss",
        evidence="HTTP 200 but body is an HTML page, not RSS — ET.ParseError",
    ),
)


@dataclass(frozen=True)
class AlternateFeed:
    """Verified live but NOT wired by default — general homepage feeds.

    Each returns real items, but 20–61 items per sweep of mostly
    non-creator hard news / entertainment. Wiring one would spend the
    sweep's total item budget (200) on stories the targeted Google
    News search feeds already cover better. Kept here so the operator
    can swap one in (e.g. if a Google News query goes stale) without
    re-verifying from scratch.
    """

    feed_id: str
    url: str
    region: str
    notes: str


ALTERNATE_GENERAL_FEEDS: tuple[AlternateFeed, ...] = (
    AlternateFeed(
        feed_id="geo_home",
        url="https://www.geo.tv/rss/1/0",
        region="pk",
        notes="HTTP 200, 50 items 2026-12-06; entertainment-heavy top items",
    ),
    AlternateFeed(
        feed_id="ary_home",
        url="https://arynews.tv/feed/",
        region="pk",
        notes="HTTP 200, 61 items 2026-12-06",
    ),
    AlternateFeed(
        feed_id="ndtv_top",
        url="https://feeds.feedburner.com/ndtvnews-top-stories",
        region="in",
        notes="HTTP 200, 20 items 2026-12-06",
    ),
    AlternateFeed(
        feed_id="toi_top",
        url="https://timesofindia.indiatimes.com/rssfeedstopstories.cms",
        region="in",
        notes="HTTP 200, 45 items 2026-12-06",
    ),
)


def desks_for_feeds(
    feeds: tuple[NewsFeed, ...] = VERIFIED_FEEDS,
) -> list[NewsDesk]:
    """One NewsDesk per distinct desk_id in the feed list (task 42)."""
    desks: dict[str, NewsDesk] = {}
    for feed in feeds:
        desks.setdefault(
            feed.desk_id,
            NewsDesk(
                desk_id=feed.desk_id,
                kind=feed.kind,
                region=feed.region,
                notes=feed.notes,
            ),
        )
    return list(desks.values())


def news_adapters(opener=None, sleep=None) -> list[RssAdapter]:
    """One ``RssAdapter(surface="news")`` per verified feed, in order.

    ``opener``/``sleep`` are injectable exactly like the adapter's own
    (tests pass fixture bytes; live runs use the default urllib opener).
    Per-host pacing (>= 2s) is enforced inside RssAdapter across all
    instances, so the five news.google.com feeds never fire back to
    back in one sweep.
    """
    return [
        RssAdapter(feed.url, surface="news", opener=opener, sleep=sleep)
        for feed in VERIFIED_FEEDS
    ]


def config_lines() -> str:
    """Exact ``[mirrors] news`` lines to paste into config.ini.

    The coordinator merges these into data_live/config.ini — this
    module never writes config itself.
    """
    urls = ", ".join(feed.url for feed in VERIFIED_FEEDS)
    return (
        f"# NEWS feeds — verified live {VERIFIED_ON} "
        "(slices/s05_spillover/news_feeds.py).\n"
        f"news = {urls}\n"
    )


def pair_swept_news(
    creator_packets: list,
    news_packets: list,
    entity_roster: list[str] | None = None,
    window_hours: float = 72.0,
) -> tuple[list[NewsPair], list[EscalationAlert]]:
    """Task 42 + 47 over one sweep's packets.

    Returns ``(pairs, alerts)``: creator↔news pairs from
    ``pair_with_news`` (shared roster entities inside the window), plus
    the strongest escalation alert per creator packet whose roster
    entities match a news trigger (FIR → high_stakes, court/police →
    escalated, plain news → watch). Without a roster, pairing falls
    back to token-Jaccard and no escalation alert is raised — an
    alert needs a named entity, never a keyword guess.
    """
    desks = desks_for_feeds()
    pairs = pair_with_news(
        creator_packets,
        news_packets,
        desks=desks,
        entity_roster=entity_roster,
        window_hours=window_hours,
    )
    alerts: list[EscalationAlert] = []
    roster = entity_roster or []
    for creator in creator_packets:
        entities = [
            e
            for e in roster
            if normalize_text(e) in normalize_text(creator.text)
        ]
        if not entities:
            continue
        alert = check_escalation(
            entities, news_packets, creator.captured_at, window_hours
        )
        if alert is not None:
            alerts.append(alert)
    return pairs, alerts
