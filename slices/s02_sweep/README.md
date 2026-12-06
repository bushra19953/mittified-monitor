# Slice s02_sweep — tasks 11–20 (report)

**Tests: 308 passed** (`python -m pytest slices/s02_sweep/tests/ -q`,
Python 3.12, pytest 9.2.0 — includes 37 new session-plumbing tests:
26 in `test_sessions.py` + 11 in `test_stories.py`, 2026-12-06).
No network in any test; fixtures only, fake
handles (`creator_alpha` / `creator_beta` / `creator_gamma`), no real
handles or phones anywhere. No core files edited (parent had already
created the `__init__.py` files). No commit/push; nothing sent.

## Files written

| Module | SOP task | What it does |
|---|---|---|
| `cookies.py` | 11 | `ReadOnlyCookieJar` over a dedicated Playwright `storage_state.json`. No write methods exist. Only `.json` storage-state files load — a live browser SQLite `Cookies` store is refused by format, so the sweep can never touch real logins. `verify_unchanged()` re-hashes the source file to prove read-only use. |
| `sessions.py` | 11 / 45, 52 | IG/FB stories logged-in session plumbing (Bushra's pick, 2026-12-06): isolated read-only `storage_state.json` under `<data dir>/sessions/` (config `[sessions] storage_state`), loaded only when present, anonymous otherwise. `SessionState` (read-only, `verify_unchanged()`), `SessionBrowser` (Playwright, lazy import, goto+content only, halts + closes context on first 429/captcha, no retry), `apply_session_cookies_to_loader` (instaloader jar transfer). No login, no account creation, no writes anywhere. TikTok stories untouched (login-free). |
| `fallback.py` | 12 | `FallbackResolver`: rate-cap / captcha / blank / layout-break → next configured public mirror, else bookmark queue. Login wall → always bookmark + drop, never bypass, even when a mirror exists. `BookmarkQueue` is append-only JSONL (resolutions are appended records). |
| `sweep.py` | 13 | `SweepRunner`: one bounded pass over the six surfaces in fixed order, per-surface try/except (surface independence), item cap + wall-clock budget, duplicate-surface dedupe. Every packet is attribution-tagged, snapshotted, and appended to `packets.jsonl`; unattributed packets go to `blocked.jsonl` and are counted, never stored. Ships `RecordedSampleAdapter` (fixture playback). |
| `rss.py` | 13 | `RssAdapter`: stdlib-urllib public RSS/Atom reader (e.g. YouTube channel feeds). Injectable opener + sleep so tests run offline; enforces ≥2s per-host pacing. |
| `fxtwitter.py` | 13 | `FxTwitterAdapter`: X timelines via the FxEmbed public embed API — plain-urllib GET, no auth/login/cookie/session/stealth. `resolve_status()` resolves one known post by id. 404 per handle → skip + record; 429/5xx → raise (circuit breaker). ≥2s per-host pacing. See "X wiring" below. |
| `tiktok.py` | 13 | `TikTokAdapter`: direct TikTok collection via yt-dlp metadata extraction — no login, no cookies, no session, no impersonation, no proxy. Flat profile listing + per-video metadata; real caption, canonical URL, real upload timestamp in `metrics["published"]`, public counts. Gated/private videos skipped; login-wall listing failure raises (surface failed, no bypass). ≥2s per-host pacing. Handles from `[tiktok] handles` in config.ini, verified defaults `duckybhai, raajabbutt1`. See "TikTok wiring" below. |
| `snapshots.py` | 14 | `SnapshotStore`: write-once JSON snapshot per packet at discovery; a second capture never overwrites the first. |
| `retention.py` | 15 | `prune_clip_cache`: deletes `kind=cache` files of rejected/published stories older than the retention window, from a manifest. `raw_backup` entries are never deleted; unclassified files are never deleted. Dry-run supported. |
| `config.py` | 16 | One plain-text INI file (`config.ini`): `[sweep] [pacing] [retention] [thresholds] [weights] [mirrors]`. `load_config` / `save_config` / `reset_config` / `validate_config` + `cfg_list`. Defaults embedded; an operator can inspect/override/reset in under two minutes. |
| `attribution.py` | 17 | `tag_packet` fills a missing timestamp, validates `source_url` (http/https) and `creator_handle`, and on failure sets `blocked_reason="missing_attribution: …"` instead of dropping silently. `require_attribution` raises at strict entry points. |
| `schedule.py` | 18 | `CycleScheduler`: seeded-RNG jitter — 1–2h normal, 20–30 min on spike, exactly 24h backoff after 2 zero-activity cycles. `record_outcome` folds activity/mentions into `HandleState`; state persists as JSON. |
| `handle_pruning.py` | 19 | `HandlePruner`: prunes after 3 consecutive zero-activity cycles **and** zero inbound mentions; pruned handles are logged to append-only `cold_handles.jsonl`. Duck-typed (no import of the `schedule` module, avoiding a name collision). |
| `raw_backup.py` | 20 | `RawBackupStore`: write-once raw bytes under `raw/`, `FileExistsError` on a second store, sha256 manifest, `verify()` re-hashes to prove the original is untouched. |

Fixtures: `fixtures/sample_packets.jsonl` (incl. one unattributed packet),
`fixtures/sample_storage_state.json`, `fixtures/sample_rss.xml`,
`fixtures/reddit_404_not_found.xml` (exact 404 body Reddit returned live
2026-12-06), `fixtures/reddit_sample_rss.xml` (historical RSS 2.0 shape,
fake content only).

## Real vs stubbed

- **Real and working**: cookie jar, attribution gate, config, fallback
  resolver + bookmark queue, snapshots, retention pruning, scheduler,
  handle pruner, raw backup store, sweep runner, RSS adapter.
- **Stubbed / out of scope for this slice**: live browser-session
  (Playwright) adapters — that is s01's collector domain, except for
  the IG/FB *stories* session plumbing in `sessions.py` + `stories.py`
  (Bushra's pick, 2026-12-06): path resolution, read-only load, and
  halt-on-captcha/429 are built and tested with fakes, but the real
  `storage_state.json` still needs a human one-time login on a
  dedicated account, and the story adapters are NOT wired into the
  sweep until that file exists. This slice's runner accepts any
  adapter implementing the `SurfaceAdapter` protocol, and the
  per-surface HTTP adapters live in their own modules (`facebook.py`,
  `instagram.py`, `tiktok.py`, `fxtwitter.py`, `reddit_arctic.py`). The `news` surface likewise
  has no live adapter yet — `RssAdapter` covers any RSS/Atom feed,
  including news desks, once configured.
- **TikTok is WIRED (2026-12-06, this slice)**: `TikTokAdapter` reads
  real public TikTok videos via yt-dlp — see "TikTok wiring" below. It
  is NOT yet in the pipeline entry point: `__main__.py` (parent-owned)
  builds adapters only from `[mirrors]`, and `data_live/config.ini`
  was not edited. Wiring is a parent change — `TikTokAdapter(handles=
  handles_from_config(cfg))` appended to the adapter list in
  `_run_sweep`. Live proof lives in `scratch_tiktok_direct/` (own
  scratch dir, 10 real packets), not `data_live/`.
- **X is WIRED (2026-12-06, this slice)**: `FxTwitterAdapter` reads real
  public X posts — see "X wiring" below. It is NOT yet in the pipeline
  entry point: `__main__.py` (parent-owned) builds adapters only from
  `[mirrors]`, and `data_live/config.ini` was not edited. Wiring is a
  one-line parent change — `FxTwitterAdapter(handles=[...])` appended
  to the adapter list in `_run_sweep` (handles from a future `[x]
  handles = ...` config key) — plus verified handles. Live proof lives
  in `scratch_x_live/` (own scratch dir, 40 real packets), not
  `data_live/`.

## X wiring (2026-12-06, GitHub-first)

**Repo used: FixTweet/FxTwitter, now FxEmbed/FxEmbed**
(`https://github.com/FixTweet/FxTwitter`), MIT license, 6,057 stars,
4,571 commits, current commit `b8c476ed`, not archived, active in 2026.
Nothing vendored: `fxtwitter.py` is a plain-urllib client of the
project's public, documented, no-auth JSON API
(`https://api.fxtwitter.com`, documented limit 1,000 req/min/IP, a
non-empty User-Agent is required). Caller side needs no login, no
cookie, no session, no guest token, no stealth, no proxy — the same
access shape as a public RSS feed.

**Candidates evaluated (all verified live 2026-12-06 unless noted):**

| Candidate | Verdict | Evidence |
|---|---|---|
| snscrape (GPL-3.0, last commit 2023-11-15) | EXCLUDED — dead + needs guest-token endpoints X removed | PyPI release crashes on import on Python 3.12 (`AttributeError: 'FileFinder' object has no attribute 'find_module'`), reproduced live in this VM; independent Dec 1 2026 test: X answers 404 to every search request |
| twikit / twifork (MIT) | EXCLUDED — needs logged-in X account (cookies) | twifork README: GuestClient cannot work, logged-out requests get only a ~34 KB page shell, `activate()` raises `InvalidSession`; password login retired by X |
| twscrape (MIT, active, pushed 2026-12-01) | EXCLUDED — needs authorized X accounts + proxies | README: accounts supplied by cookies, rotation across accounts |
| Nitter (AGPL-3.0) | EXCLUDED — dead | Repo archived 2026-09-11; independent Dec 2026 test: 7 public instances, none working |
| Official X API | EXCLUDED — not $0 | Pay-per-use since Feb 2026, $0.005/post read, no free tier for new developers |
| x.com search (direct) | EXCLUDED — login wall | HTTP 307 to login, verified live |
| X syndication endpoint | DEAD | HTTP 200 but empty `{}` body for a known live tweet |
| FxTwitter search endpoint | UNAVAILABLE | HTTP 503 "X/Twitter search is unavailable due to current API limitations" — no keyword search |
| **FxTwitter profile timelines + single-status** | **WIRED** | Live: `duckybhai` 20 results, `AroobJatoi` 20 results (newest 2026-12-02), `rajabbutt94` 1 result; single-status resolve of Aroob Jatoi 2025-05-30 post returns verbatim text matching independent news report |

**Limits of the wired route (honest):** no keyword search — discovery
is handle-timeline based (known public handles only), so X coverage
depends on the handle list staying current. The public instance is
flaky per request: `duckybhai` returned 200 → 404 → 200 across three
passes minutes apart, so a 404 is treated as "unavailable this pass"
(next cycle retries; sweep dedupe stores only new packets). Handles
returning empty timelines (`iamshafaatali`, `mishilicious` — profiles
resolve, `results: []`) yield zero packets, not errors. `rajabbutt`
does not exist on X; the real handle is `rajabbutt94` (near-dormant:
1 post, 2024-05-23). What would unblock fuller X coverage: an
official free API tier (does not exist), a working public Nitter
instance (none exists), or a login (excluded by standing rules) —
none available, so handle timelines are the ceiling within the
boundaries.

**Live proof:** `scratch_x_live/run_live.py` — two sweep passes over
`duckybhai`, `AroobJatoi`, `rajabbutt94` stored **40 real X packets**
in `scratch_x_live/packets.jsonl` (19 duckybhai, 20 AroobJatoi, 1
rajabbutt94; 0 blocked, 0 duplicates on re-run), newest post
2026-12-02. Sample: @duckybhai 2025-12-06 "100 days. Zero words.
Today, Sunday, 6PM on YouTube, I break my silence. And the internet
won't forget this." — the post Dunya News / Tribune quoted that day.
- **Facebook is WIRED (2026-12-06, this slice)**: `FacebookAdapter`
  reads real public Facebook Page posts — see "Facebook wiring"
  below. It is NOT yet in the pipeline entry point: `__main__.py`
  (parent-owned) builds adapters only from `[mirrors]`, and
  `data_live/config.ini` was not edited. Wiring is a parent change —
  `FacebookAdapter(pages=pages_from_config(cfg))` appended to the
  adapter list in `_run_sweep`. Live proof lives in
  `scratch_facebook_live/` (own scratch dir, 3 real packets), not
  `data_live/`.
- **Not built here**: the Gemini Web ≤5-item batch export (task 78,
  slice s08) — this slice only guarantees the runner passes *changed*
  anomalies onward; the export itself is s08's.

## TikTok wiring (2026-12-06, GitHub-first)

**Repo used: yt-dlp/yt-dlp** (`https://github.com/yt-dlp/yt-dlp`),
Unlicense, version proven live **2026.12.06** (installed 2026-12-06,
current release that day). Nothing vendored: `tiktok.py` uses the
installed `yt_dlp` library (added to `requirements.txt` as
`yt-dlp>=2026.12.6`) with metadata-only options (`skip_download`).
Caller side needs no login, no cookies, no session, no msToken, no
impersonation, no proxy, no stealth — the same access shape as a
public RSS feed.

**Candidates evaluated (all verified live 2026-12-06 unless noted):**

| Candidate | Verdict | Evidence |
|---|---|---|
| davidteather/TikTok-Api (MIT, ~5.1k stars, v7.3.6) | EXCLUDED — needs hand-harvested `msToken` session cookie + Playwright browser; token rotates in days, `EmptyResponseException` = bot-block needing residential proxies | README + docs: `create_sessions(ms_tokens=[...])`; independent Nov 2026 write-up confirms msToken required |
| Apify `harshmaur/tiktok-scraper` (MIT) | EXCLUDED — paid + account | $0.35/1k videos, Apify account + token required |
| fetcher.sh TikTok API | EXCLUDED — paid | $0.004/call, API key required |
| npm `tiktok-video-scraper` | EXCLUDED — malicious code | Advisory MAL-2026-18268 |
| tikwm.com public API | EXCLUDED — Cloudflare challenge | Plain request returns "Just a moment..." challenge page; solving it would be ban evasion |
| Leeds Harvester TikTok scrapers | NOT ADOPTED — self-declared not live-working | Its own README: "Public access limited, not verified live-working" |
| **yt-dlp TikTok extractor** | **WIRED** | Live, no auth: single video returns real caption/timestamp/counts; profile listings return real recent videos |

**Limits of the wired route (honest):** no keyword search — discovery
is handle-timeline based (known public handles only), so TikTok
coverage depends on the handle list staying current. Photo posts
(`/photo/` URLs) are not videos; yt-dlp's extractor only matches
`/video/` links, so photo posts are skipped. yt-dlp warns that
impersonation support is missing (`curl_cffi` not installed) — that
dependency is deliberately NOT installed: if TikTok ever requires
impersonation to answer, that is a boundary failure to report, not a
dependency to add. Per-video extraction is slowish on this VM
(~10 s/video incl. media-host timeout retries); the 900 s sweep
budget still bounds a full pass at `per_handle=10`. What would
unblock fuller TikTok coverage: keyword search without login (does
not exist in any qualifying tool) or a login (excluded by standing
rules) — handle timelines are the ceiling within the boundaries.

**Live proof:** `scratch_tiktok_direct/run_live_sweep.py` — one sweep
pass over `duckybhai` and `raajabbutt1` stored **10 real TikTok
packets** in `scratch_tiktok_direct/packets.jsonl` (5 + 5; 0 blocked,
0 skipped), newest video 2026-12-05. Sample: @raajabbutt1
2026-12-05 "Pray for my Youtube Channel 😥 #rajab" (7,664 views);
@duckybhai 2026-11-17 "#PUBGMFLASH #PUBGMFlashNow #FlashNow #PUBGMPK
#duckybhai" (640,100 views). The s05 triangulation module reads
these as direct TikTok evidence (`tiktok_direct: True`,
`tiktok_coverage` 10/10 on the scratch set).

## TikTok comments (2026-12-06) + X / Instagram / Facebook comments verdicts

**TikTok comments: LIVE** — `slices/s02_sweep/tiktok_comments.py`
(`TikTokCommentsAdapter`, platform `tiktok`, kind `comment`). yt-dlp
does NOT extract TikTok comments (its extractor defines no
`_get_comments`; `--get-comments` returned `comments: None` for
three real videos with 1,917–16,234 comments), so comments come
from TikTok's own public web comment-list API
(`GET www.tiktok.com/api/comment/list/?aweme_id=…&count=50&
cursor=…&os_api=22&device_platform=web&aid=1988`) with a plain
urllib GET and one browser User-Agent header — no cookies, no
session, no msToken, no signature, no Referer needed. Videos are
fed only from the store's own TikTok clip packets, and any comment
whose `aweme_id` mismatches the requested video is dropped (the
endpoint does not validate ids). Cap 50/video, cursor pagination,
≥ 2 s pacing on the shared tiktok.com clock. Live proof:
`scratch_tiktok_comments/run_live.py` stored **150 real comment
packets (50/video × 3 videos)** in its own `packets.jsonl`
(`REPORT.md` lists samples, e.g. @babaop49 "fsBaba mode On Honay
Wala Ha 😈", 3,287 likes). Wiring for the coordinator: add
`[tiktok] comments_per_video = 50` / `comments_enabled` to
config.py DEFAULTS + data_live/config.ini, construct the adapter
from `videos_from_clip_packets(store clip packets)`, and raise the
runner's `max_items_per_surface` to cover videos × per-video
(the runner's default 50 stopped a 3-video pass after video 1).

**X comments: BLOCKED.** FxTwitter returns reply COUNTS but no
reply text: a live resolve of a real post with 1,754 replies
(x.com/Heyitshassan/status/2028569731624567214) returned keys with
no `replies`/`comments`/`conversation`/`thread` text field, and
FxTwitter search is HTTP 503 ("X/Twitter search is unavailable
due to current API limitations"). No honest no-login route returns
real reply text; login is excluded.

**Instagram comments: BLOCKED.** instaloader 4.16.1
`Post.get_comments()` raises `LoginRequiredException("Login
required to access comments of a post.")` when not logged in
(structures.py:833-834), verified live on a real post
(@mittified, shortcode DgDXoKGIuBG, 58 comments). Login excluded.

**Facebook comments: BLOCKED.** The vendored timeline-JSON blob
carries comment COUNTS only: in the live-saved
`scratch_facebook_live/ducky_good.html` (2026-12-06) all 3
`"comments"` occurrences are `{"total_count": 3}` — zero comment
text in the whole 1.4 MB page. Real comment text loads via a
separate logged-in GraphQL fetch, which is excluded.

**Sandbox note:** this VM's egress proxy MITMs TLS with its own CA;
yt-dlp (via certifi) failed verification until the egress CA was
appended to the venv's certifi bundle (environment fix only, not
shipped code). On Zubair's Windows machine there is no MITM proxy,
so stock certifi works as-is.

## Facebook wiring (2026-12-06, GitHub-first)

**Technique vendored from: SSujitX/facebook-pages-scraper**
(`https://github.com/SSujitX/facebook-pages-scraper`), MIT license,
PyPI 0.0.5 released 2026-09-29, commit `d6278d52`, 70 stars,
93 commits, not archived. The package itself is NOT a dependency:
it is broken out of the box (imports `selectolax.parser`, removed in
selectolax 1.0 — plain install fails at import; only runs after
pinning `selectolax<1.0`) and it fetches through
`curl_cffi.Session(impersonate="chrome")` — TLS-fingerprint
impersonation, i.e. stealth by function (a plain request gets HTTP
400 from facebook.com, the impersonated one gets through). Only its
MIT-licensed parse logic is vendored into `facebook.py`,
re-implemented with stdlib `urllib` + `json` + `re` and an honest
header set (normal browser User-Agent string + standard Accept /
Sec-Fetch headers — no TLS impersonation, no cookies, no session, no
proxy, no login). Proven live: the same pages return HTTP 200 with
the full embedded `timeline_list_feed_units` JSON under plain urllib
once the full header set is sent. No new dependency in
`requirements.txt` — stdlib only.

**Candidates evaluated (all verified live 2026-12-06 unless noted):**

| Candidate | Verdict | Evidence |
|---|---|---|
| kevinzg/facebook-scraper (MIT, 3.3k stars) | EXCLUDED — dead + needs cookies | Last commit Oct 2023 (0 in last 12 months), last release 0.2.59 (Aug 2022), 435 open issues incl. #1130 "does not return any posts" (open since Oct 2025); README: reactions/comments/groups need logged-in cookies |
| XD-MHLOO/facebook-gql-scraper (MIT, 127 stars, created 2026-10-08) | EXCLUDED — failed live | Anonymous mode raises `SchemaChangedError` ("GraphQL schema for 'ProfileCometHeaderQuery' required variables no longer match") on bbcnews and duckybhaivlogs alike; authenticated mode needs a session-cookie file |
| pomexplica/facebook-search-scraper (MIT, 0 stars, Nov 2026) | EXCLUDED — hosted + account | Hosted MCP endpoint fronting an Apify actor ("free credit on a new Apify account") — not vendored local code, needs a third-party account + credits |
| Bright Data / SocialAPIs / ChocoData / Social Fetch / ScrapeIO / LurkAPI Facebook APIs | EXCLUDED — paid + API key | Hosted APIs needing a key and paid credits beyond a trial allowance |
| Meta Graph API, Page Public Content Access | BLOCKED — App Review + Business Verification | Reading Pages you do not manage needs App Review + Business Verification (+ possible contracts), ~600 ranked posts/year/Page, arbitrary Pages untestable in dev mode; Content Library is researchers-only (ICPSR/CASD review). No credential exists to wire; the unblock is a human Meta application, not a collector |
| CrowdTangle | DEAD — verified | Shut down 2024-08-14; Meta's replacement (Content Library) is researchers-only, and since 2026 research teams pay a monthly fee |
| **SSujitX/facebook-pages-scraper technique, vendored stdlib** | **WIRED** | Live, no auth: public Page HTML + embedded timeline JSON yields the latest post (text, permalink, creation time, public counts) |

**Limits of the wired route (honest):** one post per page per pass
(the first HTML document carries only the latest timeline post), so
coverage is 1 packet/page/cycle and depends on the page list staying
current — no keyword search, no multi-post history. Pages are
Public-Pages-only; personal profiles are never polled. Facebook is
flaky per request: the first live sweep failed all three verified
pages (bare-`checkpoint` false positive in the wall detector, fixed
the same run — a normal Page's scripts contain the JS route
`/checkpoint/block/`), and `ThePakistanConnect` failed once
transiently, then succeeded on the next pass with a same-day post —
per-page failures never retry inside a pass, the next cycle retries.
What would unblock fuller Facebook coverage: Page Public Content
Access approval (human Meta application + Business Verification),
or a login (excluded by standing rules) — the latest-post-per-page
route is the ceiling within the boundaries.

**Live proof:** `scratch_facebook_live/run_live.py` — two sweep
passes over `duckybhaivlogs`, `ThePakistanConnect`, `RajabButt.pk`
stored **3 real Facebook packets** in
`scratch_facebook_live/packets.jsonl` (0 blocked, 2 duplicates
correctly skipped on re-run). Samples: @duckybhaivlogs 2026-12-04
reel "New Branch | Four Ki Launching Per Kya Hoa? Ducky Bhai
#duckybhai #four #sistrology" (84 reactions); @ThePakistanConnect
2026-12-05 reel on Mehtab Haider / salaried tax burden;
@RajabButt.pk 2026-11-15 reel "LAST DAY! 11.11 Sale…" (stale
commercial post — real, but a reminder the page is a store, not a
drama source).

## SOP items that cannot be built as written

- **Task 13, "zero constant babysitting"**: the runner is fully
  unattended for one pass, but the scheduled trigger itself is Windows Task
  Scheduler XML — owned by slice s10 (packaging). Until s10 lands, the
  runner must be invoked manually or by an existing scheduled task.
- **Task 12, mirror fallback for Instagram/X/Facebook**: the resolver is
  real, but the shipped `[mirrors]` defaults are empty — there is no
  reliable public RSS mirror for those three surfaces. Until Zubair
  configures a mirror (or accepts the bookmark queue as the fallback),
  those surfaces fall back to human-assisted bookmarking, which is the
  SOP-compliant behaviour.
- **Reddit surface — public RSS is dead, Arctic Shift archive API works
  (second attempt, GitHub-first, verified live 2026-12-06 ~02:00 UTC).**
  Reddit's own routes are all dead: `.rss` 404s with an empty "Not Found"
  Atom feed (ended 2026-11-13), unauthenticated `.json` 403s, and
  `old.reddit.com` 403s/redirects to login (re-verified this round).
  PRAW + the official Data API is closed to new users (new access
  requests stopped 2026-10-31; unregistered apps removed 2027-01-12;
  public API ends March 2027), RSS-Bridge's Reddit bridge rides the
  same dead `.json` endpoint unless given that unobtainable OAuth app,
  and PullPush.io now 429s agents ("does not provide free scraping
  resources for agents… paid scraping service"). The working route is
  `slices/s02_sweep/reddit_arctic.py` (`ArcticShiftAdapter`, surface
  `reddit`): it reads the Arctic Shift public archive API
  (ArthurHeitmann/arctic_shift, ~2,007 stars, pushed 2026-11-14) —
  no login, no key, no session, no stealth, $0. Live scratch proof
  (`scratch_reddit/run_live.py`, `scratch_reddit/packets.jsonl`):
  36 real packets in one pass (12 each r/Pakistan, r/Karachi, r/Lahore;
  r/PAK posted once in 7 days), newest post 0.04h old, 0 blocked.
  Caveats: one-person volunteer service with no uptime guarantee; it
  422-timeouts on some subreddits (r/Lahore twice, then worked) — the
  adapter contains per-subreddit failures and only raises when all
  fail; scores are frozen at ingest (fresh posts show score 1). NOT
  yet merged into `data_live/`: `__main__.py` (parent-owned) builds an
  `RssAdapter` per `[mirrors]` entry, so the coordinator must
  special-case surface `reddit` — config line `reddit = Pakistan, PAK,
  Karachi` (subreddit NAMES, not URLs) plus
  `ArcticShiftAdapter(subreddits, window_hours=48,
  limit_per_subreddit=12)`; 12/subreddit keeps 4 subs inside the
  50-item per-surface cap. `tests/test_reddit_arctic.py` (8 tests,
  fixture bytes only) pins parsing, dedupe IDs, the 48h `after`

  **Comments (2026-12-06, same Arctic Shift route, no new dependency).**
  `GET /api/comments/search?link_id=<bare post id>&limit=<n>&sort=desc`
  — verified live 2026-12-06 ~07:15 PKT: HTTP 200, post `1ydulqn`
  (r/karachi, 3 comments at ingest) returned all 3 real comments.
  `ArcticShiftAdapter.fetch_comments_for_post(post_id, limit=25)` /
  `.fetch_comments(post_ids, limit_per_post=25)` write
  platform=`reddit`, kind=`comment` packets (commenter handle,
  comment permalink, full body, metrics: published/score/post_id/
  parent_id/depth/subreddit). Noise pruning at ingest: `[deleted]` /
  `[removed]` authors and bodies skipped, `AutoModerator` removal
  notices skipped (post `1ydwowy`'s only comment is one), empty
  bodies skipped. Per-post failures are contained like per-subreddit
  ones (a 422 on `1ydybmu` during the live run did not stop the other
  posts; a retry minutes later returned HTTP 200 empty). Live scratch
  proof: `scratch_reddit_comments/packets.jsonl` — 3 real comment
  packets under post `1ydulqn` (per-post: `1ydulqn` 3, `1ydwowy` 0,
  `1ydybmu` 0). Standalone CLI (input read-only, output is scratch
  until the coordinator wires it):
  `PYTHONPATH=src:slices/s02_sweep python -m reddit_arctic --packets
  <packets.jsonl> --out <out.jsonl> [--max-posts N] [--limit 25]`.
  Coordinator wiring needed: after the post sweep, call
  `collect_comments_for_packets(data_live/packets.jsonl,
  <comment-out>, adapter, limit_per_post=25)` — or per post,
  `adapter.fetch_comments(post_ids_from_packets(packets))` — and
  append the returned packets to the live store; `kind="comment"` is
  new (core lists `comment_thread`), no core change needed since core
  does not validate kind. NOT wired into `sweep.py` SURFACES or
  `config.py` by this slice (coordinator merges).
  window, timeout/HTTP failure, and partial-failure containment.
  Reddit is not named in the SOP; it was added by the parent as extra
  coverage.
- **Task 11, "avoid shadowbans or account locks"**: read-only cookies
  reduce the risk but cannot prove a platform will not flag a session;
  the jar guarantees the *sweep* never writes cookies or touches live
  browser profiles. The residual risk is owned by the session itself
  (s01's circuit breaker + fallback, tasks 2/4/9).
