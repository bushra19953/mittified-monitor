"""Stories adapters — Instagram + Facebook (SOP tasks 45, 52).

VERDICT 2026-12-06: BOTH SURFACES ARE BLOCKED for fully automated,
no-login collection. The adapters below are WIRED into the sweep
(``__main__._run_sweep``): with no session file they run anonymous
and the verdict holds (login-gated, no packets); with the logged-in
session file present (Bushra's pick, below) they run logged-in.

SESSION UNBLOCK (Bushra's pick, 2026-12-06): a logged-in session IS
now allowed for IG/FB stories — an isolated, read-only Playwright
``storage_state.json`` from a one-time human login on a DEDICATED
account (see ``sessions.py``). Both adapters below accept it
(``session_state``): Instagram transfers the storage-state cookies
into the instaloader loader's in-memory jar; Facebook fetches Page
HTML through a Playwright browser context opened with the storage
state. The session is READ-ONLY (never written, never a post/follow/
profile change) and HALTS the adapter on the first captcha or 429 —
no retry, no evasion. When no session file exists the adapters keep
their anonymous behaviour exactly (the verdict above still holds
for the anonymous path). WIRED into the sweep (``__main__._run_sweep``
resolves the session from config and passes it to the builders;
None = anonymous). TikTok stories stay
login-free and are never touched by the session path.

Instagram — BLOCKED (login-gated), proven live 2026-12-06, this VM:
  * Docs: instaloader CLI ``--stories`` "Requires login";
    PyPI: "being logged in allows to download stories".
  * Source (instaloader 4.16.1, installed): ``Instaloader.get_stories``,
    ``download_stories`` and ``get_highlights`` are all decorated
    ``@_requires_login``; docstrings say "To use this, one needs to be
    logged in" and raise ``LoginRequiredException`` without a login.
    There is no ``Profile.get_stories()`` in 4.16.1.
  * Live: anonymous ``L.get_stories(userids=[...])`` raised
    ``LoginRequiredException: Login required.`` for mittified,
    duckybhai and soomrosays alike (see
    ``scratch_stories/ig_stories_probe.log``). No login was attempted.
  * Even the anonymous presence flag ``Profile.has_public_story``
    (a ``include_logged_out_extras`` GraphQL query) failed live with
    ``ConnectionException: ... 401 Unauthorized ... "Please wait a few
    minutes before you try again."`` on all three profiles — so not
    even a story-exists boolean is obtainable anonymously today.
  * RE-TEST 2026-12-06 (this VM, firsthand, no login anywhere — see
    ``scratch_ig_stories2/README.md``): the decorator is real but NOT
    the whole wall. The exact reels_media GraphQL query ``get_stories``
    issues after its decorator (query_hash
    303a4ae99711322310f25250d988f3b7), called directly via plain urllib,
    returns HTTP 401 ``{"message":"Please wait a few minutes before you
    try again.","require_login":true,...}`` — the SERVER demands login.
    Public profile HTML redirects to ``/accounts/login/`` (zero story
    markers); ``web_profile_info`` answers HTTP 429; ``api/v1/
    feed/reels_media/`` returns HTTP 200 with the login-page HTML;
    yt-dlp 2026.12.06 ``instagram:story`` fails with "You need to log
    in to access this content". A ~10-min cooldown made it WORSE
    (duckybhai ``from_username`` flipped OK -> redirect failure), and
    @instagram fails identically — datacenter-IP gating, not pacing.
    Story presence is unknowable from this VM (every presence signal
    is behind the same wall) and moot. GitHub hunt: The Watcher 3.0
    (MIT, active) is EXCLUDED — its story status rides a Cloudflare
    Worker doing rotating UAs/hosts and its media comes from
    third-party viewer sites (saveinsta.to / storynavigation.com);
    StoryScraper is stale (2024) + igram.world-driven; Spybroski and
    the Apify actor are paid; ig-tools needs a logged-in browser.
    No adoptable $0 direct route exists; no build was done.

Facebook — CONTENT BLOCKED (login-gated), proven live 2026-12-06,
this VM — but the 2026-12-06 verdict's key premise was WRONG and is
corrected here (re-probe 2026-12-06 ~07:30 PKT, see
``scratch_fb_stories2/probe2.log`` + ``probe3.log``):
  * The prior probe read empty ``story_bucket`` nodes on the roster
    pages and concluded the bucket is always empty logged-out. It
    never checked whether those pages even HAD an active story.
    Re-tested: the bucket DOES populate when a story is live.
    ``cnn`` (bucket 102845538374773) and ``natgeo`` (165128064984632)
    both carry a non-null ``first_story_to_show`` with a real story
    id (base64 ``S:_ISC:<numeric>``: CNN 2174057670167248, NatGeo
    1491782679173914; NatGeo's node even carries a
    ``StoryOverlayLinkSticker`` — only a real story has one).
    Same ids on a re-fetch ~10 min later: the signal is stable.
    At the same moment the roster pages (duckybhaivlogs
    184553083031534, ThePakistanConnect 109578608545743, RajabButt.pk
    122094027182604915) and bbcnews (105325668298101) are all null —
    no active story, not a suppressed field: the same query populates
    for CNN/NatGeo. "No live story" is the common state (the
    storiesfly.com viewer independently reports 3 of 15 large pages
    had live stories on one day). An empty bucket proves NOTHING
    about the route — it most likely means no story is live.
  * The wall is CONTENT, not presence. The populated bucket carries
    ONLY the first story's opaque id + seen-state + overlays: zero
    media URLs, zero timestamps, zero text, zero further items
    anywhere in the ~1.3 MB Page HTML (the story id occurs 5 times,
    every occurrence the same node; ``creation_time`` hits are
    timeline reels, not stories; zero ``/stories/`` links;
    ``STORIES_TRAY_SUBSCRIBE`` is a sampling-config string, not
    data). Story media is served only to a logged-in viewer.
  * Every content endpoint 302s to login even with a KNOWN live
    story id: ``facebook.com/stories/<bucket>/``,
    ``/stories/<bucket>/<story-id>/`` (base64 and numeric forms),
    ``story.php?story_fbid=<numeric>&id=<page-id>`` (m. variant 301s
    to www, which 302s to login), ``/stories/?bucket_id=<bucket>`` —
    all HTTP 302 ``Location: .../login.php?next=...`` (probe3.log).
    ``/<page>/stories`` is HTTP 404; ``plugins/story/oembed.json``
    is HTTP 404; ``/ajax/stories/viewer/`` is HTTP 404;
    ``mbasic.facebook.com/<page>`` 302s to login (deprecated);
    ``m.facebook.com/<page>`` just redirects to the www page.
    Graph API without a token: HTTP 403
    ``(#200) Provide valid app ID`` (OAuthException); an anonymous
    POST to ``/api/graphql/`` answers (``doc_id 0 was not found``),
    but no published doc_id exists for
    ``StoriesViewerBucketPrefetcherMultiBucketsQuery`` /
    ``StoriesTrayQuery`` (the in-session read queries named by
    mvp93.fyi) — and the viewer 302 proves the serving layer gates
    story media behind login regardless.
  * yt-dlp (project venv, 2026.12.06) does NOT read FB stories:
    no ``facebook:story`` extractor exists (only ``instagram:story``);
    both story URLs fail ``DownloadError: Unsupported URL:
    .../login.php?next=...stories...`` — Facebook 302s to login and
    yt-dlp has no extractor for it. CONTROL on the same CNN page: a
    public reel extracts fine (extractor=Facebook, id
    1498506959043092), so the failure is stories-specific, not
    environmental. (Default certs fail VM-wide on yt-dlp's bundle;
    the probe used ``nocheckcertificate`` as a local TLS diagnostic.)
  * GitHub hunt (2026-12-06, newest/active first): NO adoptable
    open-source anonymous FB-story route exists. Shortlist:
    dyzulk/anonymous-story-viewer (MIT) + plitto007/
    FacebookUnseenStories — browser extensions that intercept
    seen-receipts INSIDE a logged-in session: EXCLUDED (human-side,
    not automatable). FaustRen/facebook-graphql-scraper (MIT, 99
    stars, v1.2.0 2026-08-18, active) — timeline POSTS only, needs
    Chrome+ChromeDriver+Selenium Wire: EXCLUDED (wrong fit, no
    stories). XD-MHLOO/facebook-gql-scraper — already failed live
    (SchemaChangedError), no stories queries: EXCLUDED.
    coflyn/Mori, prabowoalif/scrapr, ahmuq/abot-scraper — front
    third-party downloader sites (snapsave.app / fdown.net) for FB
    VIDEO only, no FB stories: EXCLUDED. mikf/gallery-dl — FB
    extractor is photos/videos only, no stories: EXCLUDED.
    Hosted anonymous viewers (storiesfly.com, mediapuller.com,
    facebookstoryviewer.com) read stories through THEIR OWN
    logged-in server sessions: EXCLUDED as a route (a third party's
    session is still a session, and a hosted dependency is not an
    open-source adoption); used only as a corroborating oracle for
    "no live story is the common state".
  * CONCLUSION: presence is detectable live and anonymously
    (``first_story_to_show`` non-null); CONTENT is login-gated on
    every first-party endpoint tried. No packets can be built: a
    packet needs the story's own media id + published time, and
    neither is available without login. The adapter below therefore
    records live-but-gated buckets (``live_buckets``) so a roster
    page's live story is never silently missed, and names the exact
    wall in ``blocked_reason`` — it never fabricates a packet from
    a bare story id.

What the adapters below do:
  * :class:`InstagramStoriesAdapter` — maps real instaloader
    ``Story``/``StoryItem`` objects to packets (``kind="story"``,
    ``metrics`` carry ``published`` + ``expires_at`` = published +
    24h, or the item's own ``expiring_utc`` when present). On
    ``LoginRequiredException`` (the live behaviour) it trips the
    circuit breaker with ``blocked_reason`` and returns [] — never
    retries, never logs in. Injectable loader, offline-testable.
  * :class:`FacebookStoriesAdapter` — parses the public Page HTML
    for the ``story_bucket`` node. An empty bucket (``first_story_
    to_show is None``) means NO LIVE STORY on that page right now —
    not a block. A bucket with a non-null ``first_story_to_show``
    proves a live story AND a login-gated content wall (the node
    carries only the story id, no media/timestamp/text): it is
    recorded in ``live_buckets`` and named in ``blocked_reason``.
    If a bucket ever carried items, they map to packets the same way.
    Injectable opener, offline-testable.

Expiry / cadence note (for the day either surface unblocks): stories
live 24h, so the sweep's jittered 1–2h cycles (config ``[pacing]
cycle_min_minutes=60, cycle_max_minutes=120``) sample each profile
12–24 times inside one story lifetime — a story posted at any hour
is caught by the next cycle, hours before expiry, provided the
surface is unblocked. Packet dedupe (``packet_id`` from media id)
makes the repeat polls safe: an already-stored story is never
re-stored. No extra cadence work is needed; the block is access,
not timing.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

# Dual import context: under `python -m mittified_monitor` the
# slices/ dir is on sys.path (package form works); slice tests run
# with the slice dir itself on sys.path (bare form works).
try:
    from s02_sweep.sessions import (
        SessionBrowser,
        SessionFileError,
        apply_session_cookies_to_loader,
        is_halt_exception,
        load_session_state,
    )
except ImportError:  # noqa: E402
    from sessions import (  # noqa: E402
        SessionBrowser,
        SessionFileError,
        apply_session_cookies_to_loader,
        is_halt_exception,
        load_session_state,
    )

# Handles verified public + live-fetchable (posts) anonymously 2026-12-06.
# The stories adapters take the same handle set as instagram.py; the
# config key is authoritative at runtime (build_*_stories_adapters).
DEFAULT_HANDLES = ("mittified", "duckybhai", "soomrosays")

# Exact refusal reasons (CONTRACT: every gate names its reason).
INSTAGRAM_BLOCKED_REASON = (
    "instagram stories require a logged-in session: "
    "instaloader get_stories/download_stories/get_highlights are "
    "@_requires_login and raise LoginRequiredException anonymously "
    "(proven live 2026-12-06); no login is attempted")
FACEBOOK_BLOCKED_REASON = (
    "facebook stories content requires a logged-in session: the "
    "public Page HTML carries only the first story's id in "
    "story_bucket.first_story_to_show (no media, timestamp or text) "
    "and every story endpoint (facebook.com/stories/<bucket>/, "
    "story.php?story_fbid=, /stories/?bucket_id=) answers HTTP 302 "
    "to login.php even for a known live story (proven live "
    "2026-12-06 on cnn/natgeo); no login is attempted, and no "
    "packet is fabricated from a bare story id")

_STORY_BUCKET_RE = re.compile(
    r'"story_bucket"\s*:\s*(\{.*?\})\s*,\s*"is_additional_profile_plus"',
    re.S)
# Fallback: any story_bucket object, however it is terminated.
_STORY_BUCKET_RE_LOOSE = re.compile(r'"story_bucket"\s*:\s*(\{.*?\}\})', re.S)

_LOGIN_EXCEPTION_NAMES = frozenset({
    "LoginRequiredException",
    "TooManyRequestsException",
    "ConnectionException",
    "QueryReturnedBadRequestException",
    "QueryReturnedForbiddenException",
})


def _packet_id_for(platform: str, media_id: str) -> str:
    digest = hashlib.sha256(
        f"{platform}|story|{media_id}".encode("utf-8")).hexdigest()
    prefix = "ig" if platform == "instagram" else "fb"
    return f"{prefix}-story-{int(digest[:12], 16) % 10**10:010d}"


# --- mobile-API story transport (2026-12-06) ---------------------------
#
# instaloader's get_stories uses the web ``graphql/query`` endpoint,
# which from this VM returns the 627KB HTML app shell (HTTP 200,
# text/html) for every request — with session cookies, XHR/CSRF/app-id
# headers, even with an lsd token — so its JSON parse fails and every
# call raises ConnectionException. The mobile
# ``i.instagram.com/api/v1/feed/reels_media/`` endpoint answers real
# JSON with the same session (verified live 2026-12-06: status ok),
# so the session path uses it first. An empty mobile answer is NOT
# proof of no live stories (the endpoint answers {"reels": {},
# "status": "ok"} for some sessions even when stories are live —
# instantgram PR #55, captured 2026-10-17), so an empty answer falls
# through to the web app's own GraphQL story query
# (PolarisStoriesV3ReelPageStandaloneQuery) and then to the legacy
# query_hash reel query. The anonymous path still goes through
# instaloader and raises LoginRequiredException, unchanged.

_MOBILE_APP_ID = "124024574287414"
_MOBILE_USER_AGENT = (
    "Instagram 320.0.0.0.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X; "
    "en_US; en-US; scale=3.00; 1170x2532; 123456789) AppleWebKit/420+")
_MOBILE_REELS_URL = "https://i.instagram.com/api/v1/feed/reels_media/"

# Fallback chain for the session stories path (2026-12-06, adopted
# from the open-source instantgram bookmarklet,
# saschaheim/instantgram PR #55, merged 2026-10-24 — read as
# reference only, logic re-implemented here): the mobile reels_media
# endpoint now answers {"reels": {}, "status": "ok"} for some
# sessions even when stories are live, so an empty answer falls
# through to the web app's own GraphQL story query, then to
# instaloader's legacy query. The doc_id / query_hash are pinned
# by Instagram and may need updating when it rotates them.
_WEB_APP_ID = "936619743392459"
_WEB_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
_GRAPHQL_URL = "https://www.instagram.com/api/graphql"
_STORY_DOC_ID = "28449850404637481"
_STORY_DOC_NAME = "PolarisStoriesV3ReelPageStandaloneQuery"
_LEGACY_STORY_QUERY_HASH = "303a4ae99711322310f25250d988f3b7"
_LEGACY_GRAPHQL_URL = "https://www.instagram.com/graphql/query/"
_WEB_PROFILE_INFO_URL = (
    "https://www.instagram.com/api/v1/users/web_profile_info/")
_TOPSEARCH_URL = "https://www.instagram.com/web/search/topsearch/"
_LSD_RE = re.compile(r'"LSD",\[\],\{"token":"([^"]+)"')
_DTSG_RE = re.compile(r'"DTSGInitialData",\[\],\{"token":"([^"]+)"')
_PAGE_LOGGING_RE = re.compile(
    r'"page_logging".{0,400}?"profile_id"\s*:\s*"?(\d+)"?')


def _best_media_url(raw: dict) -> str:
    """Best downloadable media URL for one story item dict.

    Mobile shape: ``image_versions2.candidates`` / ``video_versions``
    (each {url, width, height}) — widest wins. Web shape (legacy
    query): ``display_resources`` / ``video_resources`` ({src,
    config_width, config_height}) — widest wins. A precomputed
    ``media_url`` (set by the legacy normalizer) wins outright.
    "" when the item carries no usable URL — the caller reports
    that item as skipped, never fabricates a URL.
    """
    if not isinstance(raw, dict):
        return ""
    pre = str(raw.get("media_url") or "").strip()
    if pre:
        return pre
    is_video = raw.get("media_type") == 2 or bool(raw.get("is_video"))

    def _widest(items, url_key, width_key):
        best_url, best_w = "", -1
        for cand in items or []:
            if not isinstance(cand, dict):
                continue
            url = str(cand.get(url_key) or "").strip()
            try:
                width = int(cand.get(width_key) or 0)
            except (TypeError, ValueError):
                width = 0
            if url and width >= best_w:
                best_url, best_w = url, width
        return best_url

    if is_video:
        url = _widest(raw.get("video_versions"), "url", "width")
        if url:
            return url
        return _widest(raw.get("video_resources"), "src", "config_width")
    versions = raw.get("image_versions2")
    candidates = (versions.get("candidates")
                  if isinstance(versions, dict) else None)
    url = _widest(candidates, "url", "width")
    if url:
        return url
    return _widest(raw.get("display_resources"), "src", "config_width")


class _MobileStoryItem:
    """Light StoryItem-shaped view of one mobile-API story item dict.

    Carries exactly the attributes :func:`storyitem_to_packet`
    reads (mediaid, date_utc, expiring_utc, is_video, shortcode,
    caption), plus ``media_url`` — the best downloadable media URL
    for the item (widest candidate), so a downloader can fetch the
    story media without a second request. Mobile item ids are
    ``<mediaid>_<userid>``; the media id is the part before the
    underscore.
    """

    def __init__(self, raw: dict):
        self.mediaid = str(raw.get("id", "") or "").split("_")[0]
        taken = raw.get("taken_at")
        self.date_utc = (
            datetime.fromtimestamp(taken, tz=timezone.utc)
            if isinstance(taken, (int, float)) else None)
        expiring = raw.get("expiring_at")
        self.expiring_utc = (
            datetime.fromtimestamp(expiring, tz=timezone.utc)
            if isinstance(expiring, (int, float)) else None)
        self.is_video = raw.get("media_type") == 2
        self.media_url = _best_media_url(raw)
        self.shortcode = None
        caption = raw.get("caption")
        if isinstance(caption, dict):
            self.caption = str(caption.get("text", "") or "")
        elif isinstance(caption, str):
            self.caption = caption
        else:
            self.caption = ""
        self.pcaption = ""


class _MobileStory:
    """One reel from the mobile API: ``get_items()`` yields items."""

    def __init__(self, items):
        self._items = list(items)

    def get_items(self):
        yield from self._items


def mobile_reels_to_stories(data: dict) -> list[_MobileStory]:
    """Mobile ``reels_media`` response -> story objects.

    One story per reel that carries at least one usable item
    (an item with a media id). Empty / malformed responses give [].
    """
    stories: list[_MobileStory] = []
    reels = data.get("reels") if isinstance(data, dict) else None
    if not isinstance(reels, dict):
        return stories
    for reel in reels.values():
        items = []
        for raw in (reel or {}).get("items") or []:
            if not isinstance(raw, dict):
                continue
            item = _MobileStoryItem(raw)
            if item.mediaid:
                items.append(item)
        if items:
            stories.append(_MobileStory(items))
    return stories


def polaris_reels_to_stories(data: dict) -> list[_MobileStory]:
    """PolarisStoriesV3ReelPageStandaloneQuery response -> stories.

    The web query answers under
    ``data.xdt_api__v1__feed__reels_media.reels_media`` (a list);
    its items are already mobile-shaped, so they map through
    :class:`_MobileStoryItem` unchanged. Empty / malformed -> [].
    """
    stories: list[_MobileStory] = []
    if not isinstance(data, dict):
        return stories
    reel_block = (data.get("data") or {}).get(
        "xdt_api__v1__feed__reels_media") or {}
    reels = reel_block.get("reels_media") or []
    if not isinstance(reels, list):
        return stories
    for reel in reels:
        items = []
        for raw in (reel or {}).get("items") or []:
            if not isinstance(raw, dict):
                continue
            item = _MobileStoryItem(raw)
            if item.mediaid:
                items.append(item)
        if items:
            stories.append(_MobileStory(items))
    return stories


def legacy_reels_to_stories(data: dict) -> list[_MobileStory]:
    """Legacy ``graphql/query`` reels_media response -> stories.

    Web-shaped items (``owner`` instead of ``user``,
    ``display_resources`` / ``video_resources`` instead of
    ``image_versions2`` / ``video_versions``,
    ``taken_at_timestamp`` / ``is_video`` instead of
    ``taken_at`` / ``media_type``) are normalized to the mobile
    shape :class:`_MobileStoryItem` reads. Empty / malformed -> [].
    """
    stories: list[_MobileStory] = []
    if not isinstance(data, dict):
        return stories
    reels = (data.get("data") or {}).get("reels_media") or []
    if not isinstance(reels, list):
        return stories
    for reel in reels:
        items = []
        for raw in (reel or {}).get("items") or []:
            if not isinstance(raw, dict):
                continue
            media_type = raw.get("media_type")
            if media_type is None:
                media_type = 2 if raw.get("is_video") else 1
            item = _MobileStoryItem({
                "id": raw.get("id"),
                "taken_at": raw.get("taken_at")
                or raw.get("taken_at_timestamp"),
                "expiring_at": raw.get("expiring_at")
                or raw.get("expiring_at_timestamp"),
                "media_type": media_type,
                "caption": raw.get("caption"),
                "media_url": _best_media_url(raw),
            })
            if item.mediaid:
                items.append(item)
        if items:
            stories.append(_MobileStory(items))
    return stories


def _profile_id_from_page(html: str) -> str | None:
    """Userid from a session-fetched profile page's route block.

    The page's ``page_logging`` route carries
    ``params.profile_id`` for the profile being viewed. Returns
    None when the page carries no route (the login-walled shell
    has ``page_logging.params`` empty). Only the route's id is
    read — never a bare ``"id"`` field, which on a session page
    is the VIEWER's own id and would resolve every handle to the
    session account (caught live 2026-12-06).
    """
    match = _PAGE_LOGGING_RE.search(html or "")
    return match.group(1) if match else None


class _ResolvedProfile:
    """Light profile from a session fallback: userid + is_private.

    Carries exactly the attributes the adapter reads from an
    instaloader Profile (``userid``, ``is_private``).
    """

    def __init__(self, userid, is_private=False):
        self.userid = userid
        self.is_private = bool(is_private)


def _userid_cache_path(session_state):
    """Cache file beside the session file, or None.

    The cache lives next to the storage-state file (git-ignored
    with data_live/) so no new plumbing is needed: the loader
    already knows the session file's path.
    """
    path = getattr(session_state, "path", None)
    if not path:
        return None
    try:
        return str(Path(path).parent / "instagram_userids.json")
    except Exception:
        return None


def _load_userid_cache(path):
    """handle -> {"userid", "is_private", "resolved_at"} from disk.

    Bad entries are dropped, never trusted: only a numeric
    userid survives. Missing / unreadable file -> {}.
    """
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    out = {}
    for handle, entry in data.items():
        if not isinstance(entry, dict):
            continue
        uid = str(entry.get("userid") or "").strip()
        if uid.isdigit():
            out[str(handle).lower()] = {
                "userid": uid,
                "is_private": bool(entry.get("is_private")),
                "resolved_at": str(entry.get("resolved_at") or ""),
            }
    return out


def _save_userid_cache(path, mapping) -> bool:
    """Persist the userid cache (atomic tmp + rename).

    Best-effort: False when there is no path or the write fails;
    a failed write never breaks a poll.
    """
    if not path:
        return False
    try:
        payload = {
            handle: {
                "userid": entry["userid"],
                "is_private": bool(entry.get("is_private")),
                "resolved_at": str(entry.get("resolved_at") or ""),
            }
            for handle, entry in sorted(mapping.items())
        }
        tmp = str(Path(path).with_suffix(".json.tmp"))
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, sort_keys=True)
        Path(tmp).replace(path)
        return True
    except Exception:
        return False


def _iso(value) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return ""


def storyitem_to_packet(item, handle: str,
                        now: str | None = None) -> AssetPacket | None:
    """One instaloader StoryItem -> AssetPacket (kind="story").

    ``source_url`` is the story permalink
    (``instagram.com/stories/<handle>/<mediaid>/``); ``metrics``
    carry the item's own ``published`` time and ``expires_at``
    (the item's ``expiring_utc`` when present, else published +
    24h — the story lifetime). Returns None when the item has no
    media id (unusable, never stored as a packet).
    """
    media_id = str(getattr(item, "mediaid", "") or "")
    if not media_id:
        return None
    published = _iso(getattr(item, "date_utc", None))
    expires = _iso(getattr(item, "expiring_utc", None))
    if not expires and published:
        try:
            expires = (datetime.fromisoformat(published)
                       + timedelta(hours=24)).isoformat()
        except ValueError:
            expires = ""
    caption = (getattr(item, "caption", None)
               or getattr(item, "pcaption", None) or "")
    return AssetPacket(
        packet_id=_packet_id_for("instagram", media_id),
        source_url=(f"https://www.instagram.com/stories/"
                    f"{handle.lstrip('@')}/{media_id}/"),
        captured_at=now or utcnow(),
        creator_handle=f"@{handle.lstrip('@')}",
        platform="instagram",
        kind="story",
        text=caption,
        metrics={
            "media_id": media_id,
            "published": published,
            "expires_at": expires,
            "is_video": bool(getattr(item, "is_video", False)),
            "shortcode": getattr(item, "shortcode", None),
        },
    )


def _default_session_applier(loader, session_state) -> int:
    """Apply a session state to a stories loader (default seam).

    A loader with its own ``apply_session`` (the real
    :class:`_RealStoriesLoader`) uses it; any other loader falls
    back to the generic cookie-jar transfer in sessions.py.
    """
    apply = getattr(loader, "apply_session", None)
    if callable(apply):
        return apply(session_state)
    return apply_session_cookies_to_loader(loader, session_state)


class InstagramStoriesAdapter:
    """Poll public Instagram profiles' stories via instaloader.

    ``loader`` must expose ``profile(handle)`` (object with
    ``userid``) and ``get_stories(userids)`` (iterable of objects
    with ``get_items()``); None builds the real instaloader loader
    on first poll. Live, ``get_stories`` raises
    ``LoginRequiredException`` anonymously — the adapter trips the
    circuit breaker (task 9) with the blocked reason and returns [],
    and later polls in the same process stay no-ops. Private
    profiles are skipped, never collected.

    ``session_state`` (a :class:`sessions.SessionState`, or a path
    to a storage_state.json — loaded once here) switches the
    adapter to the logged-in session path (Bushra's pick
    2026-12-06): the storage-state cookies are applied to the
    loader's in-memory jar exactly once, before the first handle,
    via ``session_applier`` (default: the loader's own
    ``apply_session`` when it has one, else
    ``sessions.apply_session_cookies_to_loader``). The session is
    read-only and never written back. When ``session_state`` is
    None the adapter stays anonymous (``session_mode ==
    "anonymous"``) with zero behaviour change. A captcha / 429
    from the loader trips the breaker AND sets ``halted`` /
    ``halt_reason`` — the adapter stops, never retries into the
    flag. A session that cannot be applied trips the breaker too
    (never a silent fall back to anonymous).
    """

    surface = "instagram"
    # Runner ordering (sweep.py): stories adapters always run first
    # as a block (ephemeral, 24h) — the priority sort keys on this.
    stories_first = True
    # Runner dedupe key (sweep.py): the posts adapter's source is the
    # surface name, so the stories adapter needs its own key or the
    # runner would skip it as the same feed — same pattern as
    # tiktok_stories.py's feed_url = "tiktok-stories".
    feed_url = "instagram-stories"

    def __init__(self, handles, loader=None, sleep=None,
                 min_interval_s: float = 2.0, session_state=None,
                 session_applier=None):
        self.handles = [h.lstrip("@") for h in handles if h and h.strip()]
        self._loader = loader
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        if isinstance(session_state, str):
            session_state = load_session_state(session_state)
        self._session_state = session_state
        self.session_mode = ("session" if session_state is not None
                             else "anonymous")
        self._session_applier = session_applier or _default_session_applier
        self._session_applied = False
        self._last_fetch = 0.0
        self.circuit_open = False
        self.circuit_reason = ""
        self.blocked_reason = ""
        # Halt (task 9): set only by a captcha / 429 trip.
        self.halted = False
        self.halt_reason = ""
        self.skipped_private: list[str] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            self._sleep(self._min_interval_s - elapsed)
        self._last_fetch = time.monotonic()

    def _trip(self, reason: str, halt: bool = False) -> None:
        self.circuit_open = True
        self.circuit_reason = reason
        self.blocked_reason = reason
        self.last_errors.append(reason)
        if halt:
            self.halted = True
            self.halt_reason = reason

    def _apply_session(self) -> bool:
        """Apply the session cookies once. False -> breaker tripped."""
        if self._session_state is None or self._session_applied:
            return True
        try:
            self._session_applier(self._loader, self._session_state)
        except Exception as exc:
            self._trip("session could not be applied: "
                       f"{type(exc).__name__}: {exc}")
            return False
        self._session_applied = True
        return True

    def poll(self, ctx) -> list[AssetPacket]:
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        self.skipped_private = []
        self.last_errors = []
        if self.circuit_open:
            return []
        if self._loader is None:
            try:
                try:
                    from instagram import InstaloaderLoader
                except ImportError:  # noqa: E402 — production context
                    from s02_sweep.instagram import InstaloaderLoader
                self._loader = _RealStoriesLoader(
                    InstaloaderLoader(),
                    session_state=self._session_state)
            except ImportError as exc:
                self._trip(f"instaloader not installed: {exc}")
                return []
        if not self._apply_session():
            return []
        packets: list[AssetPacket] = []
        for handle in self.handles:
            if self.circuit_open:
                break
            self._pace()
            try:
                profile = self._loader.profile(handle)
            except Exception as exc:
                if is_halt_exception(exc):
                    self._trip(f"{type(exc).__name__}: {exc}", halt=True)
                    break
                if type(exc).__name__ in _LOGIN_EXCEPTION_NAMES:
                    self._trip(f"{type(exc).__name__}: {exc}")
                    break
                self.last_errors.append(f"{handle}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
            if getattr(profile, "is_private", False):
                self.skipped_private.append(handle)
                continue
            try:
                stories = self._loader.get_stories(
                    [getattr(profile, "userid", None)])
            except Exception as exc:
                if is_halt_exception(exc):
                    self._trip(f"{type(exc).__name__}: {exc}", halt=True)
                    break
                if type(exc).__name__ in _LOGIN_EXCEPTION_NAMES:
                    self._trip(f"{type(exc).__name__}: {exc}")
                    break
                self.last_errors.append(f"{handle}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
            try:
                for story in stories:
                    for item in story.get_items():
                        packet = storyitem_to_packet(item, handle, now=now)
                        if packet is not None:
                            packets.append(packet)
            except Exception as exc:
                if is_halt_exception(exc):
                    self._trip(f"{type(exc).__name__}: {exc}", halt=True)
                    break
                if type(exc).__name__ in _LOGIN_EXCEPTION_NAMES:
                    self._trip(f"{type(exc).__name__}: {exc}")
                    break
                self.last_errors.append(f"{handle}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
        # No stories live right now on any polled profile is not an
        # error and not a block — stories are ephemeral and all may
        # simply have expired. poll() just returns [].
        return packets


class _RealStoriesLoader:
    """Adapt InstaloaderLoader (profile-only) to the stories protocol.

    With a ``session_state`` the storage-state cookies are applied
    to the instaloader context's in-memory cookie jar exactly once
    (in :meth:`apply_session`, called by the adapter before the
    first handle and re-checked in :meth:`get_stories`), so
    ``get_stories`` runs logged-in instead of raising
    LoginRequiredException. The file itself is never written.

    Transport note (2026-12-06): a logged-in ``get_stories`` does
    NOT use instaloader's own call — its web ``graphql/query``
    endpoint returns the HTML app shell from this VM, so it can
    never parse. It uses the mobile ``reels_media`` API instead
    (same session cookies, Instagram iOS app headers; verified live:
    status ok). Without a session it still delegates to instaloader
    and raises LoginRequiredException, unchanged.

    Userid cache (2026-12-07): a handle's numeric id never
    changes, so :meth:`profile` resolves it ONCE and stores it in
    ``instagram_userids.json`` beside the session file. After the
    cache is filled, a sweep makes ZERO profile requests — only
    story fetches. That is the efficient path: the profile
    endpoints are what Instagram throttles (429 / spam-flagged),
    while the story endpoints keep answering even for a flagged
    session, so a cached id keeps stories flowing when lookups
    are blocked.
    """

    def __init__(self, base, session_state=None):
        self._base = base
        self._instaloader = None
        self._session_state = session_state
        self._session_applied = False
        # handle -> {"userid", "is_private", "resolved_at"}.
        self._userid_cache_path = _userid_cache_path(session_state)
        self._userid_cache = _load_userid_cache(
            self._userid_cache_path)
        # (lsd, dtsg) page tokens for the Polaris POST, fetched
        # lazily from the session home page and cached; cleared
        # when a Polaris call comes back unusable (tokens rotate).
        self._page_tokens = None
        # Why the last get_stories() call fell through each step;
        # reset per call, read by the sweep log, never an error.
        self._fallback_notes = []

    def profile(self, username: str):
        """instaloader profile, with cache + session fallbacks.

        The cache is checked first: a handle's numeric id never
        changes, so a cached id means zero profile requests. On
        a miss, instaloader resolves it, then the session
        fallbacks (profile-page route, web_profile_info,
        topsearch); every success is cached. The original
        exception propagates only when nothing resolves.
        """
        cached = self._userid_cache.get(username.lower())
        if cached is not None:
            return _ResolvedProfile(cached["userid"],
                                    cached.get("is_private", False))
        try:
            profile = self._base.profile(username)
            self._remember_userid(
                username, getattr(profile, "userid", None),
                getattr(profile, "is_private", False))
            return profile
        except Exception:
            if not self._session_applied:
                raise
            resolved = self._resolve_userid(username)
            if resolved is None:
                raise
            userid, is_private = resolved
            self._remember_userid(username, userid, is_private)
            return _ResolvedProfile(userid, is_private)

    def _remember_userid(self, username, userid, is_private=False):
        """Cache one resolution and persist the file.

        Never the session's own id for another handle (the
        viewer-id trap). Best-effort: a failed write never
        breaks the poll.
        """
        uid = str(userid or "").strip()
        if not uid or not uid.isdigit():
            return
        own_uid = self._session_uid()
        session_name = (
            getattr(self._session_state, "username", None) or ""
        ).lower()
        if uid == own_uid and username.lower() != session_name:
            return
        self._userid_cache[username.lower()] = {
            "userid": uid,
            "is_private": bool(is_private),
            "resolved_at": utcnow(),
        }
        _save_userid_cache(self._userid_cache_path,
                           self._userid_cache)

    def _ensure_instaloader(self):
        import instaloader

        if self._instaloader is None:
            # Fail-fast on a throttled session (2026-12-08): same
            # unbounded 429 sleep as the posts adapter — the default
            # controller can sleep ~10-27 min per throttled call,
            # and the sweep budget is checked only between adapters.
            # Shared with instagram.py; a failed import falls back
            # to the default controller rather than breaking the
            # loader (the chain's own 20-30s timeouts still bound
            # the mobile/Polaris/legacy steps).
            try:
                from instagram import (
                    INSTALOADER_REQUEST_TIMEOUT_S,
                    FailFastRateController,
                )
            except ImportError:
                try:
                    from s02_sweep.instagram import (
                        INSTALOADER_REQUEST_TIMEOUT_S,
                        FailFastRateController,
                    )
                except ImportError:
                    INSTALOADER_REQUEST_TIMEOUT_S = 30.0
                    FailFastRateController = None
            kwargs = dict(
                download_pictures=False, download_videos=False,
                download_video_thumbnails=False, save_metadata=False,
                compress_json=False, quiet=True,
                request_timeout=INSTALOADER_REQUEST_TIMEOUT_S)
            if FailFastRateController is not None:
                kwargs["rate_controller"] = (
                    lambda ctx: FailFastRateController(ctx))
            self._instaloader = instaloader.Instaloader(**kwargs)
        return self._instaloader

    def apply_session(self, session_state=None) -> int:
        """Apply storage-state cookies to the instaloader jar (once).

        Returns the number of cookies applied (0 when no session
        is configured). Raises SessionFileError when the loader
        exposes no cookie jar, or when the session file records no
        ``username``: instaloader counts a session as logged in only
        when ``context.username`` is set, and its ``get_stories``
        is ``@_requires_login`` — cookies alone leave the gate
        closed and every call raises LoginRequiredException before
        any request is made. The username must be recorded in the
        storage-state file (top-level ``username``); it is never
        guessed here, and a missing one trips the adapter's breaker
        instead of silently polling anonymously.
        """
        state = session_state if session_state is not None \
            else self._session_state
        if state is None or self._session_applied:
            return 0
        loader = self._ensure_instaloader()
        count = apply_session_cookies_to_loader(loader, state)
        username = getattr(state, "username", None)
        if not username:
            raise SessionFileError(
                "session file records no 'username': instaloader "
                "needs the account handle to count the session as "
                "logged in; record it as top-level 'username' in "
                "the storage-state file")
        loader.context.username = username
        self._session_applied = True
        return count

    def _mobile_headers(self) -> dict:
        """Headers the mobile stories API expects (verified live)."""
        device_id = ""
        if self._session_state is not None:
            for cookie in self._session_state.cookies:
                if cookie.name == "ig_did" and cookie.value:
                    device_id = cookie.value
                    break
        headers = {
            "User-Agent": _MOBILE_USER_AGENT,
            "X-IG-App-ID": _MOBILE_APP_ID,
            "X-IG-Connection-Type": "WIFI",
            "Accept-Language": "en-US",
            "Accept": "application/json",
        }
        if device_id:
            headers["X-IG-Device-ID"] = device_id
        return headers

    def _fetch_mobile_stories(self, userids):
        """Stories for user ids via the mobile ``reels_media`` API.

        Raises the same exception types the adapter already handles:
        LoginRequiredException when the session is refused, the
        halt-named TooManyRequestsException on a 429, and
        ConnectionException for transport / malformed responses.
        """
        from instaloader import (ConnectionException,
                                 LoginRequiredException,
                                 TooManyRequestsException)

        loader = self._ensure_instaloader()
        session = loader.context._session
        try:
            resp = session.get(
                _MOBILE_REELS_URL,
                params={"reel_ids": json.dumps(
                    [str(u) for u in userids])},
                headers=self._mobile_headers(), timeout=30)
        except Exception as exc:
            raise ConnectionException(
                f"reels_media request failed: {exc}") from exc
        if resp.status_code == 429:
            raise TooManyRequestsException("reels_media HTTP 429")
        try:
            data = resp.json()
        except Exception as exc:
            raise ConnectionException(
                f"reels_media returned non-JSON: {exc}") from exc
        if not isinstance(data, dict) or data.get("status") != "ok":
            msg = str(data.get("message", "")
                      if isinstance(data, dict) else "")
            if ("login" in msg.lower()
                    or resp.status_code in (401, 403)):
                raise LoginRequiredException(
                    f"reels_media refused: {msg}")
            raise ConnectionException(
                f"reels_media status={data.get('status')}: {msg}")
        return mobile_reels_to_stories(data)

    def _session_uid(self):
        """The session account's own userid (ds_user_id cookie)."""
        if self._session_state is None:
            return None
        for cookie in self._session_state.cookies:
            if cookie.name == "ds_user_id" and cookie.value:
                return str(cookie.value)
        return None

    def _web_headers(self) -> dict:
        """Browser headers for the www.instagram.com endpoints."""
        return {
            "User-Agent": _WEB_USER_AGENT,
            "Accept": "*/*",
            "X-IG-App-ID": _WEB_APP_ID,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": "https://www.instagram.com/",
        }

    def _csrf_token(self):
        if self._session_state is None:
            return None
        for cookie in self._session_state.cookies:
            if cookie.name == "csrftoken" and cookie.value:
                return str(cookie.value)
        return None

    def _new_plain_session(self):
        """Plain requests session from the session file's cookies.

        The instaloader context session's home page can carry the
        lsd token but no dtsg (proven live 2026-12-07: 613KB page,
        lsd present, DTSGInitialData absent), which leaves Polaris
        skipped. The same page via a plain session carries both.
        Tests replace this factory with their fake transport.
        """
        import requests

        plain = requests.Session()
        state = getattr(self, "_session_state", None)
        cookies = getattr(state, "cookies", None) if state else None
        for cookie in (cookies or []):
            plain.cookies.set(cookie.name, cookie.value,
                              domain=".instagram.com")
        return plain

    @staticmethod
    def _tokens_from_html(html):
        """(lsd, dtsg) from a home-page body, either possibly None."""
        lsd_match = _LSD_RE.search(html or "")
        dtsg_match = _DTSG_RE.search(html or "")
        lsd = lsd_match.group(1) if lsd_match else None
        dtsg = dtsg_match.group(1) if dtsg_match else None
        return lsd, dtsg

    def _fetch_page_tokens(self):
        """(lsd, dtsg) from the session home page, cached.

        The Polaris POST needs both tokens (they live in the
        page's embedded JSON; proven present live 2026-12-06).
        First try the instaloader context session; when its page
        lacks either token, retry once with a plain session built
        from the session file's cookies (proven live 2026-12-07:
        the instaloader page carried lsd but no dtsg, the plain
        page carried both). A plain pair, when complete, wins
        wholesale — the tokens belong to one page load.
        Returns (None, None) when the page cannot be read or
        carries no tokens — the caller skips Polaris, never raises.
        """
        if self._page_tokens is not None:
            return self._page_tokens
        lsd = dtsg = None
        try:
            session = self._ensure_instaloader().context._session
            resp = session.get(
                "https://www.instagram.com/",
                headers={"User-Agent": _WEB_USER_AGENT,
                         "Accept": "text/html"}, timeout=20)
            html = getattr(resp, "text", "") or ""
            lsd, dtsg = self._tokens_from_html(html)
        except Exception:
            lsd = dtsg = None
        if (not lsd or not dtsg) and self._session_state is not None:
            try:
                plain = self._new_plain_session()
                resp = plain.get(
                    "https://www.instagram.com/",
                    headers={"User-Agent": _WEB_USER_AGENT,
                             "Accept": "text/html"}, timeout=20)
                html = getattr(resp, "text", "") or ""
                plain_lsd, plain_dtsg = self._tokens_from_html(html)
                if plain_lsd and plain_dtsg:
                    lsd, dtsg = plain_lsd, plain_dtsg
            except Exception:
                pass
        self._page_tokens = (lsd, dtsg)
        return self._page_tokens

    def _fetch_polaris_stories(self, userids):
        """Stories via the web app's own GraphQL story query.

        POSTs PolarisStoriesV3ReelPageStandaloneQuery (doc_id
        pinned, see module constants) with the page tokens. A
        well-formed empty answer is [] — the next fallback runs.
        A non-JSON answer (the HTML shell) is a step failure, also
        [] with a note. Only a 429 (halt) or a 401/403 login
        refusal raises, like the mobile step.
        """
        from instaloader import (LoginRequiredException,
                                 TooManyRequestsException)

        lsd, dtsg = self._fetch_page_tokens()
        csrf = self._csrf_token()
        if not lsd or not dtsg or not csrf:
            self._fallback_notes.append("polaris skipped: no tokens")
            return []
        variables = json.dumps({
            "media_id": None,
            "reel_ids_arr": [str(u) for u in userids],
            "__relay_internal__pv__"
            "PolarisCommunityNoteStoriesLabelEnabledrelayprovider": True,
        })
        body = {
            "doc_id": _STORY_DOC_ID,
            "variables": variables,
            "lsd": lsd,
            "fb_dtsg": dtsg,
            "server_timestamps": "true",
            "fb_api_caller_class": "RelayModern",
            "fb_api_req_friendly_name": _STORY_DOC_NAME,
        }
        headers = dict(self._web_headers())
        headers.update({
            "Content-Type": "application/x-www-form-urlencoded",
            "X-CSRFToken": csrf,
            "X-FB-Friendly-Name": _STORY_DOC_NAME,
            "X-FB-LSD": lsd,
            "Origin": "https://www.instagram.com",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        })
        session = self._ensure_instaloader().context._session
        try:
            resp = session.post(
                _GRAPHQL_URL, data=body, headers=headers, timeout=20)
        except Exception as exc:
            self._fallback_notes.append(
                f"polaris request failed: {type(exc).__name__}")
            return []
        if resp.status_code == 429:
            raise TooManyRequestsException("polaris HTTP 429")
        if resp.status_code in (401, 403):
            raise LoginRequiredException(
                f"polaris HTTP {resp.status_code}")
        try:
            data = resp.json()
        except Exception:
            self._page_tokens = None
            self._fallback_notes.append(
                "polaris returned non-JSON (app shell)")
            return []
        if not isinstance(data, dict):
            self._fallback_notes.append("polaris malformed response")
            return []
        return polaris_reels_to_stories(data)

    def _fetch_legacy_stories(self, userids):
        """Stories via instaloader's legacy graphql/query reel query.

        Last resort: the same query_hash instaloader's get_stories
        uses. From this VM the endpoint returns the HTML shell, so
        this step usually fails soft (note + []); it is kept
        because it costs one request and works when Instagram
        serves the endpoint again.
        """
        from instaloader import (LoginRequiredException,
                                 TooManyRequestsException)

        variables = json.dumps({
            "reel_ids": [str(u) for u in userids],
            "precomposed_overlay": False,
        })
        url = (_LEGACY_GRAPHQL_URL
               + "?query_hash=" + _LEGACY_STORY_QUERY_HASH
               + "&variables=" + quote(variables))
        session = self._ensure_instaloader().context._session
        try:
            resp = session.get(
                url, headers=self._web_headers(), timeout=20)
        except Exception as exc:
            self._fallback_notes.append(
                f"legacy request failed: {type(exc).__name__}")
            return []
        if resp.status_code == 429:
            raise TooManyRequestsException("legacy HTTP 429")
        if resp.status_code in (401, 403):
            raise LoginRequiredException(
                f"legacy HTTP {resp.status_code}")
        try:
            data = resp.json()
        except Exception:
            self._fallback_notes.append(
                "legacy returned non-JSON (app shell)")
            return []
        if not isinstance(data, dict):
            self._fallback_notes.append("legacy malformed response")
            return []
        return legacy_reels_to_stories(data)

    def _resolve_userid(self, username: str):
        """handle -> (userid, is_private) from session surfaces.

        Order (instantgram's resolveProfile, adapted): the
        session profile page's route, web_profile_info, topsearch.
        The session account's own userid is accepted only when
        resolving the session account itself — a session page
        carries the viewer's id in its shared data, and taking it
        for another handle resolves every handle to the session
        account (caught live 2026-12-06). Returns None when
        nothing resolves; never raises.
        """
        session = self._ensure_instaloader().context._session
        own_uid = self._session_uid()
        session_name = (getattr(self._session_state, "username", None)
                        or "").lower()
        is_self = username.lower() == session_name

        def _accept(uid):
            uid = str(uid or "").strip()
            if not uid:
                return None
            if uid == own_uid and not is_self:
                return None
            return uid

        # 1. Session profile page route (page_logging.params).
        try:
            resp = session.get(
                f"https://www.instagram.com/{username}/",
                headers={"User-Agent": _WEB_USER_AGENT,
                         "Accept": "text/html"}, timeout=20)
            uid = _accept(_profile_id_from_page(
                getattr(resp, "text", "") or ""))
            if uid:
                return uid, False
        except Exception:
            pass
        # 2. web_profile_info.
        try:
            resp = session.get(
                _WEB_PROFILE_INFO_URL, params={"username": username},
                headers=self._web_headers(), timeout=20)
            data = resp.json()
            user = (data.get("data") or {}).get("user") or {}
            uid = _accept(user.get("id"))
            if uid:
                return uid, bool(user.get("is_private"))
        except Exception:
            pass
        # 3. topsearch, exact-username match only.
        try:
            resp = session.get(
                _TOPSEARCH_URL, params={"query": username},
                headers=self._web_headers(), timeout=20)
            data = resp.json()
            for entry in (data.get("users") or []):
                user = (entry or {}).get("user") or {}
                if (str(user.get("username") or "").lower()
                        != username.lower()):
                    continue
                uid = _accept(user.get("pk"))
                if uid:
                    return uid, False
        except Exception:
            pass
        return None

    def get_stories(self, userids):
        loader = self._ensure_instaloader()
        if self._session_state is not None \
                and not self._session_applied:
            self.apply_session()
        if self._session_applied:
            # Fallback chain (instantgram PR #55): an empty answer
            # is not an answer — each step falls through to the
            # next. Only a 429 or a login refusal raises; every
            # other failure is a note and the next step runs.
            self._fallback_notes = []
            stories = self._fetch_mobile_stories(userids)
            if stories:
                return stories
            self._fallback_notes.append("reels_media empty")
            stories = self._fetch_polaris_stories(userids)
            if stories:
                return stories
            self._fallback_notes.append("polaris empty/unavailable")
            stories = self._fetch_legacy_stories(userids)
            if stories:
                return stories
            self._fallback_notes.append("legacy empty/unavailable")
            return []
        return loader.get_stories(userids=userids)


def _decode_story_id(raw: str) -> str:
    """Opaque story id -> numeric story fbid when decodable.

    Live shape is base64 ``S:_ISC:<digits>`` (e.g. CNN's
    ``UzpfSVNDOjIxNzQwNTc2NzAxNjcyNDg=`` -> ``2174057670167248``).
    Returns the raw id unchanged when it does not decode to that
    shape — the id is evidence either way, never a packet on its own
    (no media/timestamp travels with it).
    """
    text = (raw or "").strip()
    if not text:
        return ""
    try:
        import base64

        decoded = base64.b64decode(text, validate=False).decode(
            "utf-8", "ignore")
    except Exception:
        return text
    if decoded.startswith("S:_ISC:") and decoded[7:].isdigit():
        return decoded[7:]
    return text


def extract_facebook_story_bucket(html: str) -> dict | None:
    """Public Page HTML -> its ``story_bucket`` node, or None.

    Returns e.g. ``{"bucket_id": "184553083031534",
    "first_story_to_show": None, "items": [...]}``. Two live shapes
    (proven 2026-12-06): an empty bucket (``first_story_to_show``
    is null — no live story on that page right now) and a live
    bucket (``first_story_to_show`` is ``{"id": "UzpfSVND...",
    "story_card_seen_state": {...}, "story_overlays": [...]}`` —
    a live story whose content is login-gated). The parser returns
    that shape faithfully so the caller can tell "no live story"
    from "live story, content gated" from "no bucket at all"
    (layout change).
    """
    for pattern in (_STORY_BUCKET_RE, _STORY_BUCKET_RE_LOOSE):
        match = pattern.search(html or "")
        if not match:
            continue
        try:
            node = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if not isinstance(node, dict):
            continue
        nodes = node.get("nodes") or []
        first = nodes[0] if isinstance(nodes, list) and nodes else {}
        items = first.get("items") or first.get("stories") or []
        return {
            "bucket_id": str(first.get("id") or ""),
            "first_story_to_show": first.get("first_story_to_show"),
            "items": items if isinstance(items, list) else [],
        }
    return None


def facebook_storyitem_to_packet(item: dict, page: str,
                                 now: str | None = None) -> AssetPacket | None:
    """One Facebook story-bucket item dict -> AssetPacket.

    Defensive path only: live logged-out HTML never carries items
    (``first_story_to_show`` is null). Kept so the mapping exists
    and is tested for the day a bucket ever ships items publicly.
    """
    if not isinstance(item, dict):
        return None
    media_id = str(item.get("id") or item.get("story_id") or "").strip()
    if not media_id:
        return None
    url = (str(item.get("url") or "").strip()
           or f"https://www.facebook.com/stories/{media_id}/")
    text = str(item.get("text") or item.get("caption") or "").strip()
    published = item.get("creation_time") or item.get("published") or ""
    expires = ""
    if isinstance(published, (int, float)) and published > 0:
        published = datetime.fromtimestamp(
            published, tz=timezone.utc).isoformat(timespec="seconds")
    if published:
        try:
            expires = (datetime.fromisoformat(str(published))
                       + timedelta(hours=24)).isoformat()
        except ValueError:
            expires = ""
    return AssetPacket(
        packet_id=_packet_id_for("facebook", media_id),
        source_url=url,
        captured_at=now or utcnow(),
        creator_handle=page,
        platform="facebook",
        kind="story",
        text=text,
        metrics={
            "media_id": media_id,
            "published": str(published),
            "expires_at": expires,
            "bucket_id": str(item.get("bucket_id") or ""),
        },
    )


class FacebookStoriesAdapter:
    """Poll public Facebook Pages' stories from the public Page HTML.

    ``opener`` is ``url -> html string`` (None -> the same plain
    urllib opener as ``facebook.py``). Two distinct outcomes, kept
    separate because the 2026-12-06 re-probe proved they mean
    different things:
      * empty bucket (``first_story_to_show is None``) — the page
        has NO live story right now. Not a block, not an error:
        recorded in ``empty_buckets`` and ``blocked_reason`` stays "".
      * live bucket (``first_story_to_show`` non-null, no items) —
        the page HAS a live story whose content is login-gated (the
        node carries only the story id). Recorded in
        ``live_buckets`` (page + bucket id + decoded story id +
        overlays) and ``blocked_reason`` names the wall. No packet
        is built: a bare story id carries no media or timestamp.
    If a bucket ever ships items, they map to ``kind="story"``
    packets. A page whose HTML has no bucket at all is a soft
    failure in ``last_errors`` (layout change, not a block).

    ``session_state`` (a :class:`sessions.SessionState`, or a path
    to a storage_state.json — loaded once here) switches the
    adapter to the logged-in session path (Bushra's pick
    2026-12-06): Page HTML is fetched through a Playwright browser
    context opened with the storage state (``browser`` injectable,
    ``browser_factory`` injectable; None builds the real
    :class:`sessions.SessionBrowser`), so a logged-in Page HTML
    carries story content instead of a 302 to login.php. The
    session is read-only — the browser only navigates and reads
    page content, never a post/follow/profile change. When
    ``session_state`` is None the adapter keeps its anonymous
    opener with zero behaviour change. A captcha / 429 halts the
    adapter mid-pass (``halted`` / ``halt_reason`` set, remaining
    pages never fetched, no retry); packets already collected
    before the halt are still returned.
    """

    surface = "facebook"
    # Runner ordering (sweep.py): stories adapters always run first
    # as a block (ephemeral, 24h) — the priority sort keys on this.
    stories_first = True
    # Runner dedupe key (sweep.py) — see InstagramStoriesAdapter
    # above; the posts adapter's source is the surface name.
    feed_url = "facebook-stories"

    def __init__(self, pages=None, opener=None, sleep=None,
                 min_interval_s: float = 2.0, session_state=None,
                 browser=None, browser_factory=None):
        try:
            from facebook import DEFAULT_PAGES, page_url
        except ImportError:  # noqa: E402 — production context
            from s02_sweep.facebook import DEFAULT_PAGES, page_url

        self.pages = [p for p in (pages or list(DEFAULT_PAGES)) if p]
        self._page_url = page_url
        self._opener = opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        if isinstance(session_state, str):
            session_state = load_session_state(session_state)
        self._session_state = session_state
        self.session_mode = ("session" if session_state is not None
                             else "anonymous")
        self._browser = browser
        self._browser_factory = browser_factory
        self._last_fetch = 0.0
        self.blocked_reason = ""
        # Halt (task 9): set only by a captcha / 429 trip.
        self.halted = False
        self.halt_reason = ""
        self.empty_buckets: list[str] = []
        self.live_buckets: list[dict] = []
        self.last_errors: list[str] = []

    def _session_opener(self):
        """The fetch callable for the session path (browser fetch).

        Builds the real SessionBrowser lazily on first use so an
        adapter constructed with a session but never polled never
        touches Playwright. Playwright itself is imported lazily
        on the first fetch; a missing install raises
        PlaywrightNotInstalledError out of ``poll`` (caught there
        and re-raised as FacebookBlockedError — the surface is
        failed, never silently anonymous).
        """
        if self._browser is None:
            self._browser = SessionBrowser(
                self._session_state,
                browser_factory=self._browser_factory)
        return self._browser.fetch

    def _pace(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            self._sleep(self._min_interval_s - elapsed)
        self._last_fetch = time.monotonic()

    def poll(self, ctx) -> list[AssetPacket]:
        try:
            from facebook import FacebookBlockedError, _default_opener
        except ImportError:  # noqa: E402 — production context
            from s02_sweep.facebook import (
                FacebookBlockedError, _default_opener)

        now = ctx.now or utcnow() if ctx is not None else utcnow()
        self.empty_buckets = []
        self.live_buckets = []
        self.last_errors = []
        self.blocked_reason = ""
        self.halted = False
        self.halt_reason = ""
        packets: list[AssetPacket] = []
        if self._session_state is not None:
            opener = self._session_opener()
        else:
            opener = self._opener or _default_opener
        for page in self.pages:
            self._pace()
            try:
                html = opener(self._page_url(page))
            except Exception as exc:
                # Matched by NAME, not identity: stories.py may import
                # sessions.py as `s02_sweep.sessions` (package form,
                # once sweep.py has put slices/ on sys.path) while a
                # test raises the bare `sessions.SessionHaltError` —
                # same convention as instagram.py's
                # _CIRCUIT_EXCEPTION_NAMES. A SessionHaltError is a
                # captcha / 429: stop the adapter mid-pass — remaining
                # pages are never fetched, no retry. Packets already
                # collected before the halt are still returned.
                name = type(exc).__name__
                if name == "SessionHaltError":
                    reason = getattr(exc, "reason", str(exc))
                    self.halted = True
                    self.halt_reason = reason
                    self.blocked_reason = reason
                    self.last_errors.append(reason)
                    break
                if name == "PlaywrightNotInstalledError":
                    raise FacebookBlockedError(
                        "facebook stories: session browser unavailable: "
                        f"{exc}") from exc
                if isinstance(exc, FacebookBlockedError):
                    self.last_errors.append(str(exc))
                    continue
                # Transport failure, not a block.
                self.last_errors.append(f"{page}: "
                                        f"{type(exc).__name__}: {exc}")
                continue
            bucket = extract_facebook_story_bucket(html)
            if bucket is None:
                self.last_errors.append(
                    f"{page}: no story_bucket in public Page HTML")
                continue
            if not bucket["items"] \
                    and bucket["first_story_to_show"] is None:
                self.empty_buckets.append(page)
                continue
            if not bucket["items"] \
                    and bucket["first_story_to_show"] is not None:
                first = bucket["first_story_to_show"]
                raw_id = str(first.get("id") or "") \
                    if isinstance(first, dict) else ""
                self.live_buckets.append({
                    "page": page,
                    "bucket_id": bucket["bucket_id"],
                    "story_id": _decode_story_id(raw_id),
                    "story_id_raw": raw_id,
                    "overlays": first.get("story_overlays", [])
                    if isinstance(first, dict) else [],
                })
                continue
            for item in bucket["items"]:
                if isinstance(item, dict):
                    item = dict(item, bucket_id=bucket["bucket_id"])
                packet = facebook_storyitem_to_packet(item, page, now=now)
                if packet is not None:
                    packets.append(packet)
        if not packets and self.live_buckets:
            self.blocked_reason = FACEBOOK_BLOCKED_REASON
        return packets


def build_instagram_stories_adapters(config, loader=None,
                                     session_state=None):
    """Build the Instagram stories adapter from the plain-text config.

    Reads ``[mirrors] instagram`` (same handles as the posts
    adapter). Empty -> []. ``session_state`` is a
    :class:`sessions.SessionState` (or a storage_state.json path);
    None keeps the adapter anonymous. It is NOT auto-resolved from
    config here — ``__main__._run_sweep`` calls
    ``sessions.session_state_from_config(config)`` and passes the
    result in (the sweep wires these builders: session when the
    file exists, anonymous otherwise).
    """
    handles: list[str] = []
    try:
        raw = config.get("mirrors", "instagram", fallback="")
    except Exception:
        raw = ""
    for part in str(raw or "").split(","):
        handle = part.strip().lstrip("@")
        if handle:
            handles.append(handle)
    if not handles:
        return []
    return [InstagramStoriesAdapter(handles, loader=loader,
                                    session_state=session_state)]


def build_facebook_stories_adapters(config, opener=None,
                                    session_state=None, browser=None,
                                    browser_factory=None):
    """Build the Facebook stories adapter from the plain-text config.

    Reads ``[facebook] pages`` (same Pages as the posts adapter).
    ``session_state`` is a :class:`sessions.SessionState` (or a
    storage_state.json path); None keeps the adapter anonymous. It
    is NOT auto-resolved from config here — ``__main__._run_sweep``
    calls ``sessions.session_state_from_config(config)`` and passes
    the result in (the sweep wires these builders: session when the
    file exists, anonymous otherwise). Story CONTENT stays
    login-blocked anonymously (see module docstring) — the adapter
    can only record presence (``live_buckets``), never packets,
    until the session file exists.

    A session is only an FB session when it carries a facebook.com
    cookie: the sweep passes the one resolved session file to both
    builders, and the Instagram file carries no FB cookies — handing
    it to this adapter made it take the Playwright session path and
    fail the whole surface ("session browser unavailable") instead
    of running anonymously (proven live 2026-12-07). With no FB
    cookie the adapter is built anonymous, presence-only.
    """
    try:
        from facebook import pages_from_config
    except ImportError:  # noqa: E402 — production context
        from s02_sweep.facebook import pages_from_config

    pages = pages_from_config(config)
    if not pages:
        return []
    # A session is only an FB session when it carries a facebook.com
    # cookie: the sweep passes the one resolved session file to both
    # builders, and the Instagram file carries no FB cookies — handing
    # it to this adapter made it take the Playwright session path and
    # fail the whole surface ("session browser unavailable") instead
    # of running anonymously (proven live 2026-12-07). With no FB
    # cookie the adapter is built anonymous, presence-only. A path
    # string is passed through untouched: the adapter loads it (and
    # raises loudly when broken) — the cookie check needs a loaded
    # state.
    fb_session = None
    if session_state is not None:
        if isinstance(session_state, str):
            fb_session = session_state
        else:
            try:
                has_fb = bool(session_state.cookies_for_domain(
                    "facebook.com"))
            except Exception:
                has_fb = False
            if has_fb:
                fb_session = session_state
    return [FacebookStoriesAdapter(pages, opener=opener,
                                   session_state=fb_session,
                                   browser=browser,
                                   browser_factory=browser_factory)]
