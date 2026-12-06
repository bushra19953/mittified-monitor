"""Stories adapters — Instagram + Facebook (SOP tasks 45, 52).

VERDICT 2026-12-06: BOTH SURFACES ARE BLOCKED for fully automated,
no-login collection. Nothing in this module is wired into the sweep
(the coordinator must NOT wire it until an unblock is proven live);
the adapters exist so the verdict is encoded in code, the mapping is
regression-tested offline, and a future unblock is a config flip,
not a rewrite.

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
from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import AssetPacket, utcnow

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
    """

    surface = "instagram"

    def __init__(self, handles, loader=None, sleep=None,
                 min_interval_s: float = 2.0):
        self.handles = [h.lstrip("@") for h in handles if h and h.strip()]
        self._loader = loader
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.circuit_open = False
        self.circuit_reason = ""
        self.blocked_reason = ""
        self.skipped_private: list[str] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            self._sleep(self._min_interval_s - elapsed)
        self._last_fetch = time.monotonic()

    def _trip(self, reason: str) -> None:
        self.circuit_open = True
        self.circuit_reason = reason
        self.blocked_reason = reason
        self.last_errors.append(reason)

    def poll(self, ctx) -> list[AssetPacket]:
        now = ctx.now or utcnow() if ctx is not None else utcnow()
        self.skipped_private = []
        self.last_errors = []
        if self.circuit_open:
            return []
        if self._loader is None:
            try:
                from instagram import InstaloaderLoader
                self._loader = _RealStoriesLoader(InstaloaderLoader())
            except ImportError as exc:
                self._trip(f"instaloader not installed: {exc}")
                return []
        packets: list[AssetPacket] = []
        for handle in self.handles:
            if self.circuit_open:
                break
            self._pace()
            try:
                profile = self._loader.profile(handle)
            except Exception as exc:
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
    """Adapt InstaloaderLoader (profile-only) to the stories protocol."""

    def __init__(self, base):
        self._base = base
        self._instaloader = None

    def profile(self, username: str):
        return self._base.profile(username)

    def get_stories(self, userids):
        import instaloader

        if self._instaloader is None:
            self._instaloader = instaloader.Instaloader(
                download_pictures=False, download_videos=False,
                download_video_thumbnails=False, save_metadata=False,
                compress_json=False, quiet=True)
        return self._instaloader.get_stories(userids=userids)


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
    """

    surface = "facebook"

    def __init__(self, pages=None, opener=None, sleep=None,
                 min_interval_s: float = 2.0):
        from facebook import DEFAULT_PAGES, page_url

        self.pages = [p for p in (pages or list(DEFAULT_PAGES)) if p]
        self._page_url = page_url
        self._opener = opener
        self._sleep = sleep or time.sleep
        self._min_interval_s = min_interval_s
        self._last_fetch = 0.0
        self.blocked_reason = ""
        self.empty_buckets: list[str] = []
        self.live_buckets: list[dict] = []
        self.last_errors: list[str] = []

    def _pace(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_fetch
        if elapsed < self._min_interval_s:
            self._sleep(self._min_interval_s - elapsed)
        self._last_fetch = time.monotonic()

    def poll(self, ctx) -> list[AssetPacket]:
        from facebook import FacebookBlockedError, _default_opener

        now = ctx.now or utcnow() if ctx is not None else utcnow()
        opener = self._opener or _default_opener
        self.empty_buckets = []
        self.live_buckets = []
        self.last_errors = []
        self.blocked_reason = ""
        packets: list[AssetPacket] = []
        for page in self.pages:
            self._pace()
            try:
                html = opener(self._page_url(page))
            except FacebookBlockedError as exc:
                self.last_errors.append(str(exc))
                continue
            except Exception as exc:  # transport failure, not a block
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


def build_instagram_stories_adapters(config, loader=None):
    """Build the Instagram stories adapter from the plain-text config.

    Reads ``[mirrors] instagram`` (same handles as the posts
    adapter). Empty -> []. NOT WIRED into the sweep: the surface is
    login-blocked (see module docstring); wire only after a live
    anonymous unblock is proven.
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
    return [InstagramStoriesAdapter(handles, loader=loader)]


def build_facebook_stories_adapters(config, opener=None):
    """Build the Facebook stories adapter from the plain-text config.

    Reads ``[facebook] pages`` (same Pages as the posts adapter).
    NOT WIRED into the sweep: story CONTENT is login-blocked (see
    module docstring) — the adapter can only record presence
    (``live_buckets``), never packets, until a live anonymous
    content route is proven.
    """
    from facebook import pages_from_config

    pages = pages_from_config(config)
    if not pages:
        return []
    return [FacebookStoriesAdapter(pages, opener=opener)]
