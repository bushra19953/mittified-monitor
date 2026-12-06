# Slice s05_spillover — tasks 41–50 (Pillar 3: multi-platform spillover)

Pure-Python detection logic over core `AssetPacket` lists. No network
calls, no collectors — collectors (s01/s02) feed packets in; this slice
merges, pairs, traces, and flags. All fixtures use fictional handles
(`creator_alpha`, `rival_gamma`, …). Run:

```
python -m pytest slices/s05_spillover/ -q     # from project root
```

## Module map (one module per SOP task)

| Module | Task | What it does |
|---|---|---|
| `unified_feed.py` | 41 | Merge 6 surfaces into one newest-first feed; per-surface failure is carried as `SurfaceError` and never stalls the rest; dedup by `source_url`. |
| `news_pairing.py` | 42 | Pair creator packets with PK/IN news desks, FIR/court notices, TV outlets by shared roster entities inside 72h; desk registry is plain JSON (`load_desks`), defaults are generic kinds only. |
| `news_feeds.py` | 42/47 | **LIVE NEWS wiring (2026-12-06):** 6 verified public RSS feeds (5 Google News PK/IN search feeds + Dawn homepage) with desk mapping, `news_adapters()` (`RssAdapter`, surface `news`), `config_lines()` for the `[mirrors]` merge, and `pair_swept_news()` glue (pairing + FIR/court escalation over one sweep's packets). Dropped feeds (Tribune/Samaa 403, Dunya/The News HTML-not-RSS) recorded with evidence, never wired. |
| `tiktok_triangulation.py` | 43 (+44 angle) | Close the TikTok blind spot (8/78 baseline) via YouTube Shorts / IG Reels reposts / X clip accounts; coverage = corroborating surfaces / 3; verdict corroborated / weak / unconfirmed. Per-packet detector flags TikTok-origin content from its own text (TikTok URL in the description, or origin markers like "tiktok pe" / "from tiktok" / "reposted from TikTok"); bare "#tiktok" only counts on a repost surface so long-form "TikTok ban" explainers do not false-positive. Surface detection falls back to the packet URL (`/shorts/`, `/reel/`, `/p/`) because the live RSS collector never sets `metrics.short` and the live IG collector surfaces cross-posts as untagged `/p/` posts. `find_tiktok_spillover` pairs a flagged origin packet with same-incident packets on other surfaces (Short + news) inside 48h. `enqueue_tiktok_urls` hands any TikTok URL found in other surfaces' text to the human bookmark queue for Gemini Web reading — the URL is never fetched. |
| `spillover.py` | 44 | Group packets into incidents by entity signature; an incident spanning ≥2 surfaces inside 12h is a spillover, origin = earliest packet's surface. No roster → no events (no keyword guessing). |
| `origin_trace.py` | 45 | Trace a story to its earliest spark; confidence 1.0 on early-break surfaces (IG/X/FB), 0.7 otherwise; flat-JSON first-break ledger with 30-day rolling ranking. |
| `podcasts.py` | 46 | Identify long-form podcast/media-talk packets; extract claim sentences (claim verb + roster entity); 2+ entities or an accusation phrase → spillover expected to IG/TikTok/X. |
| `escalation.py` | 47 | Classify public news packets as fir/court/police/news; FIR → `high_stakes`, court/police → `escalated`; returns None when nothing matches. |
| `attention.py` | 48 | Shift polling intervals from the first-break ledger: ≥25% first-break rate → 20 min; zero breaks → 24h backoff; budget shares sum to 1.0. Wired, not just computed: `SweepRunner.apply_attention()` persists `attention.json`, reorders fast surfaces first, scales per-surface caps by budget share, stamps each outcome with its interval; `Pacer.apply_attention()` makes the cycle delay follow the interval. A fresh runner reloads `attention.json`. |
| `comment_spikes.py` | 49 | Accusation-phrase spikes (`views k liye`, `suboot`, `fake`, rival handles) as current/baseline rate ratio ≥ 3 with ≥ 3 current comments. Phrase matching is variant-folded through s07's task-62 normaliser, so `saboot`/`sabot` floods spike exactly like `suboot` floods. |
| `parasitic_overlap.py` | 50 | A's fanbase flooding B's comments: overlap ratio + hostile ratio → `turf_war` / `watch` / `none`; needs ≥ 3 shared authors. |

Shared helpers: `textutil.py` (light normalisation, Jaccard, ISO-8601 times),
`models.py` (slice-local dataclasses: `SpilloverEvent`, `TraceResult`,
`EscalationAlert`, `CommentSpike`, `OverlapSignal`, `SurfaceAttention`,
`PodcastClaim`, `TriangulationResult`, `NewsPair`).

## Real vs stubbed

- **Real:** all detection/scoring arithmetic, merging, pairing, tracing,
  ledger load/save, attention shifting — fully implemented and tested.
- **Stubbed / external by design:** collectors (packets arrive from s01/s02);
  the entity roster (owned by s03's graph); repost tagging
  (`metrics.short` / `repost` / `clip_account`, `desk_id`, `notice_kind`)
  is read, not produced, here; Gemini Web smart reading is human-side
  (this slice only prepares ≤5-item batches downstream — no AI calls in code).
- **Not built as written:** none of tasks 41–50 is unbuildable, with two
  documented limits (see below).

## Known limits

1. **Full Roman-Urdu variant normalisation is task 62 (slice s07) — now
   wired into task 49 (2026-12-06).** `comment_spikes.py` runs phrase
   matching through s07's normaliser, so spelling variants of the same
   phrase (`suboot` vs `saboot`/`sabot`) merge; other s05 modules still
   use light normalisation only. A local fallback map covers the
   accusation vocabulary if s07 cannot be imported.
2. **Instagram Stories are near-invisible to public feeds.** Task 45 names
   Stories as an early-break surface, but a public-only collector can only
   see a Story via a repost, screenshot, or the creator's own cross-post.
   The trace still works — it just scores the earliest *observable* packet
   and says so via the 0.7 confidence when the spark is already on
   YouTube/TV.
3. **No real handles/phones anywhere.** Fixtures are fictional; the
   `E:/Daily/Project-MzMongol/` corpus is not present, so roster-driven
   paths were tested with a 2-entity fixture roster.

## Tests

121 pytest tests, all green (`121 passed`, 2026-12-06 — was 113 before
the task 48 wiring tests (5) and task 49 variant tests (3) were added).
Fixtures in `tests/fixtures/`
(`feed_packets.json`, `news_packets.json`, `podcast_packets.json`,
`comments.json`, `google_news_sample.xml`). No network calls in tests or modules.
