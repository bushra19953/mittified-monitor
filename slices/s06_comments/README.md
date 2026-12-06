# s06_comments — comment mining (SOP tasks 51–60)

## Modules

| Module | Task | What it does |
|---|---|---|
| `comment_models.py` | — | Slice-local dataclasses (Comment, CommentThread, ProofRequestGroup, DeletedEcho, FrictionVerdict, StoryTrail, ConvergenceLock, TemperatureTag, ManualTip, TopicMatch). Core models are imported, never edited. |
| `privacy.py` | 59 | STRICT privacy gate. `check_public_source` refuses private DMs / WhatsApp / closed groups with a named `blocked_reason`; `submit_manual_tip` records human-forwarded tips as manual-only inputs. Every automated entry point in this slice calls the gate first. |
| `noise_pruning.py` | 55 | Classifies comments (rival / proof / timestamp / accusation / question / praise / spam / other); `prune_comments` keeps only signal, drops praise + spam with reasons. |
| `proof_requests.py` | 51 | Groups repeated proof requests / unanswered questions across adjacent comment sections; Roman-Urdu variant folding; brewing-anger score. |
| `evidence_saver.py` | 52 | Saves heated threads (heat score from replies/likes/accusation density) as core `AssetPacket`s + untouched raw JSON snapshot; story mentions saved unconditionally (they vanish in 24h). |
| `deleted_echoes.py` | 53 | From supplied prior/current snapshots + echo records: detects deleted posts (vanished + echoed about), scores backlash, lists orphan echoes. No live liveness check — that belongs to collectors. |
| `friction.py` | 54 | Two-way friction gate: a beef is `verified` only when both sides' comment sections target each other; otherwise `one_sided` / `unverified` with a named `blocked_reason`. |
| `story_trail.py` | 56 | Merges cross-surface chatter into one living chronological trail by entity overlap + time window; trails go cold after 48h silence. |
| `convergence.py` | 57 | Convergence lock when the same event surfaces independently on 2+ high-signal surfaces within 12h. TikTok never counts toward the threshold alone. |
| `temperature.py` | 58 | Audience temperature tag (outrage / rivalry / curiosity) from kept comments; verified friction wins ties. |
| `broad_discovery.py` | 60 | Non-creator public-controversy classification (cricket/PSL, civic, tech/scam) with plain-data lexicons + JSON override. |

## Running tests

```powershell
# Windows (target platform)
py -m pytest slices\s06_comments\tests -q
```

```bash
# Linux dev VM
.venv/bin/python -m pytest slices/s06_comments -q
```

Tests use fixtures only: fictional handles (`@alpha_creator`, …), fake URLs,
no real platform calls, no real personal data. `conftest.py` puts `src/` and
the slice dir on `sys.path`.

## Phase 2 — deep comment analysis (2026-12-06)

Comments are where early trends show first, and until this phase the
system held **zero** real comment text: RSS carries titles only.
Phase 2 wires the two honest routes to real comments and proves what
each can and cannot see. Nothing here is mocked; every number below
was verified live or measured on the real `data_live` store.

### Route 1 — YouTube Data API v3 (automated, `youtube_api.py`)

The ONE honest automated route to real comment text. Verified
2026-12-06 from Google's official docs (not from memory):

| Fact | Number | Source |
|---|---|---|
| Default quota per Google Cloud project | **10,000 units/day** (all methods except search/uploads) + **100 `search.list`/day** + **100 `videos.insert`/day**, own buckets | [Quota Calculator](https://developers.google.com/youtube/v3/determine_quota_cost) |
| `commentThreads.list` cost | **1 unit per call** (each extra page +1; even invalid requests cost ≥1) | same page, cost table |
| `comments.list` (replies) cost | **1 unit per call** | same page |
| Comments per call | up to **100** top-level threads (`maxResults` 1–100, default 20); `part=replies` adds up to 5 replies per thread | [commentThreads.list](https://developers.google.com/youtube/v3/docs/commentThreads/list) |
| Auth for public video comments | **API key only, no OAuth** | same page |
| Price | **$0** — Google lists no price; the limit is quota, not money | [Getting started](https://developers.google.com/youtube/v3/getting-started) |
| Quota reset | **midnight Pacific Time** | Quota Calculator |
| What the full quota buys | up to **1,000,000** top-level comments/day (10,000 pages × 100) | arithmetic from the two rows above |
| Realistic Mittified load | 30 videos × 1 page × 12 sweeps/day = **360 units/day = 3.6%** of default quota | measured on `data_live` (30 YouTube videos) |

What the adapter enforces: a flat-JSON `QuotaLedger` (Pacific-day
rollover, configurable budget — default 500 units/day, hard cap
10,000), spend recorded per HTTP call attempted, circuit breaker on
HTTP 403 `quotaExceeded`/`rateLimitExceeded` or 429 (paused until
next Pacific midnight, never retried into), ≥2s pacing between calls,
`order=time` default (newest first — task 78 mines the FIRST 50),
`videoId` only. Caveat from the reference page: comment threads for
a **community post** (`postId`) are pilot-limited to approved
projects until GA in 2027 — the adapter never uses `postId`.

**The key slot is EMPTY by design.** `YoutubeCommentClient` raises
`MissingApiKeyError` without a key, and the error prints the exact
setup steps (also in `youtube_api.KEY_SETUP_STEPS`): Bushra/Zubair
create a free Google Cloud project in their OWN Google account (not
the Mittified channel's login — task 3 isolation), enable YouTube
Data API v3, create an API key restricted to that API, and set
`MITTIFIED_YOUTUBE_API_KEY` or a `youtube_api_key.txt` file. No key
is stored in this repo, in any fixture, or in any test.

### Route 2 — Gemini Web human reading (comment-gap mining, `comment_gap.py`)

> **STANDING-RULE CONFLICT — 2026-12-06, added after this phase was
> built.** Bushra's new rule **NO HUMAN SIDE** (MEMORY.md, 2026-12-06)
> says EVERYTHING automated — no human-side fallback, no bookmark
> queue, no manual reads as the design — and it SUPERSEDES the
> earlier human-side fallback for login-walled surfaces. The modules
> in this section were built per the phase-2 brief (which explicitly
> ordered the human-route extension) and they still work, but the
> design direction is now **pending a parent/Bushra decision** — do
> not treat the human route below as the settled design.
>
> GITHUB-FIRST shortlist for the automated replacement (searched
> 2026-12-06, NOT installed, NOT wired — adoption needs the boundary
> decision): **yt-dlp** (`pip install yt-dlp`,
> `--skip-download --write-comments`, `comment_sort=new`, no key, no
> login; de facto standard, actively maintained — but YouTube's 2025
> anti-bot tightening means datacenter IPs hit CAPTCHAs within a few
> hundred requests and full support now needs a JS runtime such as
> Deno) and **ytscrape** (`github.com/vsmutok/ytscrape`, pure-HTTP
> InnerTube client, `yt.comments(url, sort=NEWEST,
> include_replies=True)` — but its own README warns it uses
> YouTube's *private* undocumented endpoints, "use at your own
> risk"). Both read public comments with no login, no fake accounts,
> no proxies — but both are page/internal-endpoint extraction, NOT
> the official API and NOT an RSS/embed/public-search feed, so they
> sit on the CONTRACT's collection boundary and must be explicitly
> approved before wiring. The official API adapter above (Route 1)
> is the already-approved automated route; it needs only the key.

Builds on s08's `comment_gap` batch shape (already wired) and adds
what tasks 65/78/96 need: a per-video checklist (unanswered
`"proof?"` / `"full clip?"` / `"biased"` demands, missing primary
receipt, upstream origin Khabri skipped, most-repeated unanswered
question), eligibility (only Khabri-covered videos — task 65 — or
dormant-Khabri-YT videos — task 96; everything else is skipped with
a named reason), and recording (`record_human_gap_reading` returns a
finding with `evidence: "rumor"`, `origin: "gemini_web_human_reading"`;
human-quoted comments are stored with `source="manual_tip"` —
second-hand, never API-captured text). `build_gap_batch.py` turns
live video ids into ≤5-item batches:

```bash
.venv/bin/python slices/s06_comments/build_gap_batch.py \
  --from-packets data_live/packets.jsonl --creator "KHABRI 2.0" \
  --out-dir slices/s06_comments/gap_batches_dryrun
# dry run 2026-12-06: 15 real Khabri 2.0 videos -> 3 batches of 5,
# URL + checklist only, zero fake comment text
```

### What each surface can/can't see yet

| Surface | Comment text today? | Honest route |
|---|---|---|
| YouTube | **No.** RSS has no comments (verified live: Khabri 2.0 channel RSS fetch returned no comment content); a plain watch-page fetch returns title/description only; unauthenticated API call → HTTP 403. | API key (adapter built, key empty) OR human first-50 reads (batches built — 15 Khabri videos ready) |
| Instagram / X / Facebook | **No** (login-walled; sweep never sees them). | Human bookmark queue + Gemini Web only (`HUMAN_WORKFLOW.md`) — no scraping, no login bypass. **BUT see NO HUMAN SIDE conflict above: this fallback is superseded as the design; the automated replacement for walled surfaces is an open question (no open-source route found yet that reads login-walled comments without login — none exists by definition).** |
| TikTok | **No** (same blind spot as the SOP: 8/78). | Triangulation via Shorts/Reels reposts; no comment route |
| News / podcasts | No comment sections in the feeds. | N/A — titles/descriptions only |

### Live proof (`live_proof.py`, `live_proof_report.json`)

Detectors run over the 413 real packets (youtube 30, news 253,
podcasts 130) — **packet titles/descriptions, NOT comment text**
(the store holds no comment text; see the honest-route evidence in
the report). Results, with the diagnosis attached:

- Proof-request groups: **0** — no repeated proof demand in any title.
- Task-49 spike phrases in packet text: **"scripted" ×1** only
  (a "SCRIPTED?" title); "views k liye", "suboot", "fake" ×0.
- Friction Mitti Fied vs KHABRI 2.0: **unverified** (0 targeting both
  sides) — correct, with no comment text to target with.
- **Diagnosis (the finding, not a footnote):** the raw label counts
  are classifier artifacts on headlines, not signal — 223/224
  "rival" labels are outlet-name substrings in news headlines
  ("- Dawn", "YouTube"); 8/20 "accusation" labels are the
  "#pakistanidrama" hashtag matching the "drama" substring, so the
  YouTube "outrage" temperature tag is a hashtag artifact, not
  measured audience outrage. Real comment-level numbers need the API
  key or a human first-50 read.

### New modules (phase 2)

| Module | What it does |
|---|---|
| `youtube_api.py` | YouTube Data API v3 adapter: `QuotaLedger` (PT-day budget + breaker), `YoutubeCommentClient` (urllib only, injectable transport), `parse_comment_thread_page`, `estimate_units`/`estimate_comments`, `video_id_from_url`, `load_api_key`. Key slot empty. |
| `comment_gap.py` | First-50 gap mining for the human route: `comment_gap_item`, `build_gap_items` (eligibility + named skips), `chunk_gap_items` (≤5), `gap_batch_markdown`, `record_human_gap_reading` (rumor evidence, manual-tip quotes). |
| `build_gap_batch.py` | CLI: live video ids → `gemini-comment_gap-*.json/.md` batches (≤5 items). |
| `live_proof.py` + `live_proof_report.json` | Detectors over the real 413 packets, honestly labelled title-level, with the artifact diagnosis. Read-only on `data_live`. |
| `gap_batches_dryrun/` | Dry-run output: 15 real Khabri 2.0 videos → 3 batches of 5 (URL + checklist only). |

## Notes / limits (see report in parent handoff)

- No network calls anywhere in this slice. Collectors (s01/s02) supply the
  public snapshots; this slice analyses and persists them.
- Task 53 cannot prove a live deletion by itself — it proves deletion from
  supplied snapshots + echoes. The live "is this post gone" check is a
  collector job.
- Topic weights in `broad_discovery` are placeholders from the SOP's own
  winner examples; corpus-derived weights need the 1,368-entity / 78-transcript
  corpus, which is not in this workspace.
