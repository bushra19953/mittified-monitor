# Verification Report — SOP Tasks 41–60 (Pillar 3: Multi-Platform Spillover & Comment Mining)

- **Date:** 2026-12-06
- **Verifier:** independent verification subagent (read-only; no source code was changed)
- **Spec:** `~/workspace/user/files/02a_social_monitoring_sop.md`, tasks 41–60
- **Contract:** `~/workspace/mittified_monitor/CONTRACT.md`
- **Code under test:** `~/workspace/mittified_monitor/slices/s05_spillover/` (tasks 41–50),
  `~/workspace/mittified_monitor/slices/s06_comments/` (tasks 51–60)
- **Python:** project venv `~/workspace/mittified_monitor/.venv/bin/python`

## Method

For every task: (1) the task's exact SOP requirement is quoted; (2) the implementing
code is cited by file + line; (3) behaviour was proven by running the slice's own
pytest suite **and** an independent probe script with fresh fictional fixtures
(no network calls, no real handles/phones); (4) a verdict was assigned.

## Commands run

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest slices/s05_spillover -q` | **70 passed** |
| `.venv/bin/python -m pytest slices/s06_comments -q` | **84 passed** |
| `.venv/bin/python /tmp/p3_probe_s05.py` | **36/36 probe checks pass** |
| `.venv/bin/python /tmp/p3_probe_s06.py` | **60 pass, 7 fail** (see note below) |
| Follow-up correction probe (heredoc) for tasks 51 + 55 | variant folding merges (group count 3, brewing 4.5); `"nice video?"` is not a question and is dropped as praise |
| Follow-up probe for tasks 42, 49, 52 | custom desk registry loads; malformed file falls back to defaults; 15-comment `"saboot"` flood → **0 spikes** vs identical `"suboot"` flood → ratio 15.0; story mention saved as caption packet; private story-mention URL refused `PRIVATE_URL` |
| `grep` for cross-slice callers of all s05/s06 public functions | **none** (see cross-cutting note) |
| `grep -riE "urllib\|requests\|socket\|http.client\|subprocess\|playwright"` over both slices | **no matches** — no network calls in either slice |

Note on the s06 probe's 7 fails: 3 were errors in **my probe's expectations**, not in
the code, and were corrected by the follow-up probe — (a) task 51: I expected
`"saboot dikhao, full clip kahan hai?"` to merge with `"suboot dikhao"`, but the
two have different normalized signatures by design (exact-signature grouping);
bare `"saboot dikhao"` **does** merge with `"suboot dikhao"` (signature `proof show`,
group count 3, brewing 4.5); my brewing-score expectation (3.75) was also wrong
arithmetic (correct value 4.5 = 3 × 1.5 surface bonus). (b) task 55: I expected
`"nice video?"` to classify as `"other"`; it classifies as `"praise"` — which is
still dropped by the prune and is not a question, so the task behaviour holds.
The remaining **4 fails are genuine findings** (task 59 gate-coverage gap, §2).

## Verdict counts

| Verdict | Count | Tasks |
|---|---|---|
| TICK | 17 | 41, 42, 43, 44, 45, 46, 47, 50, 51, 52, 53, 54, 55, 56, 57, 58, 60 |
| PARTIAL | 3 | 48, 49, 59 |
| FAIL | 0 | — |
| NOT-PROVABLE-HERE | 0 | — (see caveats: corpus-dependent calibration for 60, IG-Story observability for 45, and live-platform behaviour are noted per task, but no task is wholly unprovable here — all logic was probed on fixtures) |

## Result table

| Task | Verdict | Requirement (SOP, quoted) | Evidence — code (file:line) + command run + result |
|---|---|---|---|
| 41 | TICK | "Pull YouTube, Instagram, X, Facebook, TikTok, and regional news alerts into one unified feed so Zubair never logs into six apps daily." | `slices/s05_spillover/unified_feed.py:38` `merge_feed()` merges per-surface lists newest-first, dedupes by exact `source_url`, carries a failed surface in `failed_surfaces` without stalling the rest. Probe: 5 live surfaces + 1 duplicate URL + 1 `SurfaceError("x")` → 5 items, newest first (`p5`), `duplicates_dropped=1`, `failed=['x']`. Slice tests: `tests/test_unified_feed.py` (5 tests). |
| 42 | TICK | "Pair creator feeds equally with Pakistani/Indian local news desks, FIR/court notices, and TV outlets (74/78 transcript baseline) so off-platform scandals never catch the channel late." | `slices/s05_spillover/news_pairing.py:103` `pair_with_news()` pairs by shared roster entities within a 72h window; `news_pairing.py:48` `load_desks()` reads a plain-JSON desk registry (pk/in TV, print, FIR, court). Probe: creator + FIR packet sharing "Creator Mango" within 2h → 1 pair, `pair_kind='fir'`; outside 72h → no pair; no shared entity → no pair; custom desk JSON loads; missing file falls back to the 7 defaults. Slice tests: `tests/test_news_pairing.py` (9 tests). Caveat: the `74/78` figure is a corpus baseline, not a code requirement; no corpus is present here. |
| 43 | TICK | "Close the TikTok blind spot (8/78 in past transcripts) through cross-platform triangulation on YouTube Shorts, Instagram Reels reposts, and X clip accounts." | `slices/s05_spillover/tiktok_triangulation.py:50` `triangulate()` — corroboration = earliest matching packet per surface (`youtube_shorts`/`instagram_reels`/`x_clips`, `_surface_of` at :25); verdict `corroborated` ≥2 surfaces, `weak` =1, `unconfirmed` =0. Probe: Shorts+Reels → `corroborated`, coverage 0.667; Shorts only → `weak`, 0.333; none → `unconfirmed`, 0.0; direct TikTok packet → `tiktok_direct=True`. Slice tests: `tests/test_tiktok_triangulation.py` (5 tests). Interface note: collectors (s01/s02) must tag `metrics` `short`/`repost`/`clip_account`; this module reads tags it does not produce. |
| 44 | TICK | "Detect cross-habitat spillover the moment an incident jumps from TikTok or a small podcast onto YouTube, Instagram, or News/FIR surfaces." | `slices/s05_spillover/spillover.py:38` `detect_spillover()` groups packets by roster-entity signature into 12h bursts; an event fires on ≥2 distinct surfaces. Probe: TikTok 08:00 + YouTube 10:00 + X 11:00, same entities → 1 event, `origin_platform='tiktok'`, 3 surfaces; single-surface input → no event; empty roster → `[]` (explicit refusal, not silent guessing). Slice tests: `tests/test_spillover.py` (5 tests). |
| 45 | TICK | "Trace every trending YouTube or TV story backward to its earliest spark on Instagram Stories, X, or Facebook so the system learns which surfaces break leads first." | `slices/s05_spillover/origin_trace.py:30` `trace_origin()` returns the earliest roster-matching packet; confidence 1.0 when the spark is on instagram/x/facebook, 0.7 when already on YouTube/TV (signals a possibly-missed earlier spark); `:63` `record_first_break()` + `:93` `first_break_ranking()` maintain the flat-JSON first-break ledger with a 30-day rolling window. Probe: earliest packet on X → spark X, conf 1.0; earliest on YouTube → conf 0.7; ledger with 2 X + 1 YouTube breaks → leader X; no roster match → conf 0.0, packet_count 0. Slice tests: `tests/test_origin_trace.py` (6 tests). Caveat: an Instagram Story is only observable publicly via a repost/screenshot — the 0.7 path is the honest handling of that, not a code gap. |
| 46 | TICK | "Treat long-form podcasts and media talks as high-yield sources where unscripted claims spill into Reels, TikTok, and X outrage loops within hours." | `slices/s05_spillover/podcasts.py:43` `is_podcast_packet()`; `:64` `extract_claims()` — a sentence is a claim iff it carries a claim verb AND names a roster entity; `spillover_expected` when ≥2 entities or an accusation phrase, with surfaces `[instagram, tiktok, x]`. Probe: "Creator Mango revealed that Creator Peach took the money." → 1 claim, `spillover_expected=True`; a sentence with no claim verb → no claims. Slice tests: `tests/test_podcasts.py` (4 tests). Note: "within hours" spillover latency is flagged as expected, not measured — the module does not verify the spill actually happened (that is `detect_spillover`'s job downstream). |
| 47 | TICK | "Watch public news, court, and police/FIR channels as escalation triggers that turn minor creator squabbles into high-stakes public stories." | `slices/s05_spillover/escalation.py:29` `classify_trigger()` (`metrics["notice_kind"]` first, else text markers, else None for non-news platforms); `:51` `check_escalation()` returns the strongest in-window match: FIR → `high_stakes`, court/police → `escalated`, plain news → `watch`. Probe: FIR packet matching the story entity → `high_stakes`; court packet → `escalated`; no shared entity → None; FIR text on a YouTube packet → None (not a trigger). Slice tests: `tests/test_escalation.py` (6 tests). |
| 48 | PARTIAL | "Shift polling attention automatically toward overlooked surfaces like TikTok or Facebook whenever they repeatedly break stories early that later sweep YouTube." | `slices/s05_spillover/attention.py:30` `shift_attention()` — the arithmetic is proven: first-break rate ≥25% → 20-min polling (probe: TikTok 3/4 breaks → 20 min, rate 0.75); 0 breaks → 1440-min backoff; budget shares sum to 1.0 (probe: exactly 1.0); empty ledger → 90-min baseline. Slice tests: `tests/test_attention.py` (5 tests). **Gap:** the computed attention map is never consumed by any code in the repo (grep for callers: none). Nothing applies it to a scheduler, so no polling interval actually shifts — the "automatic" part does not run. See §1. |
| 49 | PARTIAL | "Scan comment sections for sudden spikes in shared accusation phrases ("views k liye", "suboot", "fake", rival handles) that expose hidden beef before any creator responds." | `slices/s05_spillover/comment_spikes.py:37` `detect_spikes()` — rate-jump spike (`current/baseline ≥ 3.0`, `min_current=3`); rival handles treated as phrases. Probe: baseline 1/100 "fake" → current 12/100 → spike ratio 12.0; rival-handle flood (5 comments) → spike; 2 stray comments → no spike. Slice tests: `tests/test_comment_spikes.py` (6 tests). **Gap:** phrase matching is light normalisation only (substring on lower-cased, punctuation-stripped text). A 15-comment `"saboot dikhao"` flood produced **0 spikes** while the identical `"suboot dikhao"` flood spiked at ratio 15.0 — Roman-Urdu spelling variants of the same phrase do not merge here. The slice README documents this and defers to s07's normaliser (task 62), but as built the variant flood is missed. See §3. |
| 50 | TICK | "Detect parasitic audience overlap when one creator's fanbase floods a rival's comment section, signaling an active turf war or unannounced callout." | `slices/s05_spillover/parasitic_overlap.py:36` `detect_overlap()` — `overlap_ratio` = shared authors / B's commenters, `hostile_ratio` over shared authors' B-comments; `turf_war` at overlap ≥0.15 + hostile ≥0.30, `watch` at ≥0.10, ≥3 shared authors required. Probe: 5/20 shared, all hostile → `turf_war`, overlap 0.25, hostile 1.0; 2 shared → `none`; overlap 0.12, no hostility → `watch`; `both_directions()` returns both directions. Slice tests: `tests/test_parasitic_overlap.py` (6 tests). |
| 51 | TICK | "Group repeated proof requests and unanswered questions across adjacent comment sections to spot brewing anger before commentary peers react." | `slices/s06_comments/proof_requests.py:109` `group_proof_requests()` — normalises questions to a canonical signature (`:58` `normalize_question`, variant map folds suboot/saboot/sabot → "proof"), groups across threads/platforms, `unanswered` unless a creator reply follows, `brewing_score` = count × surface bonus × answer factor. Probe (corrected): `"suboot dikhao"` + `"saboot dikhao"` + `"suboot dikhao"` across YouTube/Instagram/X → 1 group, count 3, unanswered True, brewing 4.5; with a creator reply in one thread → unanswered False, brewing 0.62; a single request → no group. Slice tests: `tests/test_proof_requests.py` (7 tests). Note: grouping is by exact normalized signature — a differently-worded demand ("full clip kahan hai?") forms its own group; that is the module's stated design, not a bug. |
| 52 | TICK | "Save heated comment threads, pinned replies, and story mentions early while still public and free, before creators delete the evidence trail." | `slices/s06_comments/evidence_saver.py:33` `heat_score()` (0–100 from replies/likes/accusation density/pinned); `:115` `save_evidence()` persists heated threads as core `AssetPacket` (`kind="comment_thread"`) plus an untouched raw JSON snapshot (`:80`); `:157` `save_story_mention()` saves story mentions unconditionally as caption packets. Probe: heated thread (18 replies, 65 likes, 0.86 accusation ratio, heat 68.9) → packet saved, `raw_path` file exists on disk, 1 JSONL row; cold thread → None, no new row; private thread → `PrivacyViolation`, nothing stored; story mention saved as `kind="caption"`; story mention with a `wa.me` URL → refused `PRIVATE_URL`. Slice tests: `tests/test_evidence_saver.py` (7 tests). |
| 53 | TICK | "Monitor deleted-post echoes, fan-page screenshots, and comment demands to catch building backlash hours before mainstream channels acknowledge it." | `slices/s06_comments/deleted_echoes.py:69` `detect_deleted_posts()` — a post counts as deleted only when in the prior snapshot, absent from the current set, AND referenced by ≥1 echo; backlash score weights demands and screenshots; `:126` `orphan_echoes()` lists echoes referencing never-captured posts separately. Probe: P1 (prior, not current, 2 echoes) → `DeletedPost` backlash 3.0; P3 (prior, not current, 0 echoes) → not claimed deleted; echo referencing unknown P9 → orphan list. Slice tests: `tests/test_deleted_echoes.py` (7 tests). Documented limit (module docstring): the module cannot itself check whether a live post is deleted — that liveness check belongs to the collectors (s01/s02); it proves deletion only from supplied snapshots + echoes and never claims a deletion on silence alone. |
| 54 | TICK | "Verify two-way friction before calling a beef real by checking whether comment sections on both sides actively target each other." | `slices/s06_comments/friction.py:54` `verify_two_way_friction()` — a side "targets" when ≥3 kept comments name the rival (strict @-handle/entity match) at ratio ≥0.25; verdicts `verified` / `one_sided` / `unverified`, each refusal naming its `blocked_reason`. Probe: 4 targeting comments each side → `verified`, `is_beef_real=True`, empty reason; A targets, B silent → `one_sided`, `ONE_SIDED_FRICTION`; neither targets → `unverified`, `INSUFFICIENT_EVIDENCE`. Slice tests: `tests/test_friction.py` (6 tests). |
| 55 | TICK | "Train comment noise pruning to ignore generic praise and bot spam so human attention only sees comments naming rivals, demanding proof, or citing timestamps." | `slices/s06_comments/noise_pruning.py:180` `classify_comment()` (labels rival/proof/timestamp/accusation/question/praise/spam/other); `:205` `prune_comments()` keeps only `KEPT_LABELS` = {rival, proof, timestamp, accusation, question}, every drop carrying an auditable reason. Probe: "nice video" → praise (dropped); "earn money click the link" → spam (dropped); "@beta_creator you are fake" → rival (kept); "suboot dikhao full clip" → proof (kept); "2:34 pe dekho" → timestamp (kept); "this is scripted drama" → accusation (kept); "what happened?" → question (kept); "nice video?" → praise, not a question (kept-set probe: 2 kept / 2 dropped with reasons). Slice tests: `tests/test_noise_pruning.py` (14 tests). Note: the `question` kept-label is the slice's documented design decision so task 58 can read curiosity; without it curiosity could only come from the low-signal default. |
| 56 | TICK | "Merge chatter about the same dispute across YouTube, Instagram, X, Facebook, TikTok, and TV into one living story trail." | `slices/s06_comments/story_trail.py:104` `merge_trails()` — events join the best-matching trail on shared entities (Jaccard ≥0.3 or identical dispute key) within 72h of the trail's latest event; trails go "cold" after 48h silence and revive on fresh chatter; earliest receipt tracked. Probe: 6 events across youtube/instagram/x/facebook/tiktok/news, same entities → 1 trail, 6 surfaces, status `living`; same input with `now` 4 days later → `cold`; an unrelated entity pair → a second trail. Slice tests: `tests/test_story_trail.py` (6 tests). |
| 57 | TICK | "Trigger a cross-platform convergence lock whenever the same event surfaces independently across two or more high-signal surfaces within 12 hours." | `slices/s06_comments/convergence.py:64` `check_convergence()` — groups by dispute key; high-signal surfaces = youtube/instagram/x/facebook/news; TikTok never counts toward the threshold; `_independent()` (:39) requires distinct URLs AND distinct authors, or distinct `origin_url`s. All three conditions probed: (a) YouTube + Instagram, different authors/URLs, 1.5h apart → **locked**, `independent=True`, surfaces `[instagram, youtube]`; (b) same URL + same author on two surfaces (repost) → **no lock**, `NO_CONVERGENCE: surfaces are not independent (same URL/author/origin repost)`; (c) TikTok + TikTok only → **no lock**, `only 0 high-signal surface(s) (none)`; additionally TikTok + 1 high-signal → no lock; 13h apart → no lock; TikTok carried alongside 2 high-signal surfaces → locks on the 2 high-signal surfaces. Slice tests: `tests/test_convergence.py` (6 tests). |
| 58 | TICK | "Include a quick audience temperature tag on every lead (outrage, rivalry, or curiosity) so hook strength is clear before opening the thread." | `slices/s06_comments/temperature.py:43` `tag_temperature()` — scores are shares of KEPT comments; accusation/proof dominance → `outrage`; rival-naming + accusation/proof → `rivalry` (verified two-way friction wins ties, +0.15); questions without accusation → `curiosity`; <3 kept comments → `curiosity` with reason `LOW_SIGNAL` rather than guessing. Probe: 4 accusation + 1 proof → `outrage` 1.0; rival comments + verified friction verdict → `rivalry`; questions only → `curiosity`; 2 kept comments → `curiosity`, `LOW_SIGNAL`. Slice tests: `tests/test_temperature.py` (6 tests). |
| 59 | PARTIAL | "Respect 1C privacy boundaries strictly: never automate scraping of private DMs, WhatsApp chats, or closed groups; treat human-forwarded tips as separate manual inputs." | `slices/s06_comments/privacy.py:97` `check_public_source()` + `:167` `submit_manual_tip()`. Adversarial battery (all run, all refused with a named reason): `source_kind=whatsapp_chat` → `PRIVATE_SOURCE`; `wa.me/` URL → `PRIVATE_URL`; `web.whatsapp.com` URL → `PRIVATE_URL`; `source_kind=dm` → `PRIVATE_SOURCE`; `instagram.com/direct` URL → `PRIVATE_URL`; `facebook.com/messages` URL → `PRIVATE_URL`; `source_kind=closed_group` → `PRIVATE_SOURCE`; origin note "forwarded from my whatsapp group" → `PRIVATE_ORIGIN`; unknown source kind → `UNKNOWN_SOURCE_KIND`; non-public platform → `NOT_PUBLIC_PLATFORM`; DM-sourced comment via `check_comment_public` → `PRIVATE_SOURCE`; private thread via `save_evidence` → refused, nothing stored (store still 1 row); manual tip with private origin → recorded with `origin_private=True`, `blocked_reason=PRIVATE_ORIGIN_MANUAL_ONLY`; manual tip with public origin → clean; manual tip without submitter/origin note → `MISSING_TIP_PROVENANCE`; public YouTube input passes. Slice tests: `tests/test_privacy.py` (15 tests). **Gap:** the gate is enforced at 4 entry points (evidence_saver, convergence, story_trail, deleted_echoes) but NOT at 4 others — see §2. |
| 60 | TICK | "Keep 1A and 1B discovery broad enough to catch non-creator public controversies (cricket, PSL, civic incidents, tech/scam exposés) that match historical Mittified winners." | `slices/s06_comments/broad_discovery.py:67` `classify_topic()` — plain-data lexicons (cricket_psl / civic / tech_scam), ≥2 distinct terms or 1 strong term + engagement ≥50, word-boundary matching, and a creator-dominance check that demotes creator drama wearing a topic's clothes. Probe: PSL/Babar/Shaheen text → `cricket_psl`, non-creator; FIR/police/court text → `civic`; crypto/ponzi/scam text → `tech_scam`; "first video of the year" → no match (no `fir` false positive); 1 strong term + engagement 80 → match, engagement 0 → no match; creator entities dominating a PSL text → `is_non_creator=False`. Slice tests: `tests/test_broad_discovery.py` (10 tests). Caveat: lexicon weights are placeholders calibrated to the SOP's own winner examples — corpus-derived weights from the 1,368-entity / 78-transcript history are not available in this workspace (module docstring states this); the classification behaviour itself is proven, the corpus calibration is not provable here. |

## §1 — PARTIAL: task 48 (attention shift is computed, never applied)

`shift_attention()` (`slices/s05_spillover/attention.py:30`) is correct arithmetic
and fully proven by tests (5) and probes. But a `grep` over the whole repo
(`slices/`, `src/`, project root) for callers of `shift_attention`,
`record_first_break`, `first_break_ranking`, `detect_spillover`, `triangulate`,
`pair_with_news`, `merge_trails`, `check_convergence`, `tag_temperature`,
`group_proof_requests`, `classify_topic`, `verify_two_way_friction`,
`save_evidence`, `detect_deleted_posts` returns **no caller outside the defining
slice and its tests**. For most tasks that is an integration note (the functions
return answers a pipeline can consume). For task 48 it is the gap itself: the
task's deliverable is a *change in polling behaviour*, and a map nobody reads
changes nothing. No code in the repo applies the attention map to any scheduler
or sweep runner. The `__main__.py` entry points are the UI, `--sweep`, and
`--miss-audit`; none of them touches attention. Fix: wire `shift_attention`
output into the sweep's per-surface pacing (s02) or into `--sweep`, and add an
end-to-end test proving a surface's interval actually changes after first-breaks.

## §2 — PARTIAL: task 59 (privacy gate proven, but not enforced at every entry point)

The gate itself works: 12 adversarial inputs were all refused with named
`blocked_reason`s, the manual-tip path is correct, and 4 entry points enforce
it (`evidence_saver.save_evidence` / `save_story_mention`,
`convergence.check_convergence`, `story_trail.merge_trails` / `add_event`,
`deleted_echoes.detect_deleted_posts`). But `privacy.py`'s own module docstring
states "Every automated entry point in this slice MUST call `check_public_source`
before accepting data" — and four entry points do not:

| Entry point | File:line | Probe result |
|---|---|---|
| `group_proof_requests()` | `slices/s06_comments/proof_requests.py:109` | A thread with `platform="whatsapp"` and comments with `source="whatsapp_chat"` was grouped into 1 proof-request group with no refusal. |
| `verify_two_way_friction()` | `slices/s06_comments/friction.py:54` | WhatsApp-sourced comments on both sides returned `verdict="verified"` — a DM-sourced "beef" passes the beef gate. |
| `tag_temperature()` | `slices/s06_comments/temperature.py:43` | WhatsApp-sourced kept comments were temperature-tagged `outrage` with no refusal. |
| `classify_topic()` / `is_public_controversy()` | `slices/s06_comments/broad_discovery.py:67` / `:110` | Takes raw text with no provenance input at all, so no gate is even possible at this signature — the caller would have to gate before calling. |

This does not mean the app scrapes private data — neither slice makes any
network call at all (grep for `urllib`/`requests`/`socket`/`subprocess`/
`playwright` over both slices: zero matches), so there is no scraper that
*could* hit a DM. The risk is narrower but real: if a future collector or a
human-fed import ever hands private-sourced records to these four functions,
they will be processed, scored, and grouped as if public. The `Comment.source`
field exists precisely to carry provenance, but these functions never read it.
Fix: call `check_public_source` (or `check_comment_public` /
`check_thread_public`) at the top of `group_proof_requests`,
`verify_two_way_friction`, and `tag_temperature`, and add a `source_kind` /
provenance parameter to `classify_topic` (or document that callers must gate
first). Add the four adversarial cases to `tests/test_privacy.py`.

## §3 — PARTIAL: task 49 (spelling variants of accusation phrases are missed)

`detect_spikes()` (`slices/s05_spillover/comment_spikes.py:37`) proves the
rate-jump arithmetic, but phrase matching is substring on lightly-normalised
text against a fixed phrase list containing `"suboot"` and not `"saboot"`.
Probe: 15 comments saying `"saboot dikhao, full clip kahan hai"` → **0 spikes**;
the identical 15 comments saying `"suboot dikhao"` → spike at ratio 15.0.
A Roman-Urdu variant flood is therefore invisible to this detector. The slice
README documents this and defers to s07's normaliser (task 62), but as built
the detector misses a real class of accusation spikes. Fix: run spike phrases
through s07's variant folding (or add the common variants `saboot`/`sabot` to
`ACCUSATION_PHRASES`) and add a variant-spike test.

## Cross-cutting notes

1. **No end-to-end wiring yet.** As §1 records, no pipeline code calls any
   s05/s06 function. Each module is proven in isolation (154 slice tests green
   + 96 independent probe checks, of which 4 are the genuine §2 findings), but
   the sweep → detect → attention → triage loop is not assembled anywhere in
   the repo. That is parent/integration scope, not a per-task failure — except
   task 48, where the missing wiring *is* the task.
2. **No network calls.** Both slices are pure offline logic over supplied
   packets/comments. Live-platform behaviour (real RSS/FIR feeds, real comment
   sections, real TikTok reposts) cannot be proven from this workspace and
   would need Zubair's Windows machine + configured mirrors.
3. **Corpus absent.** The 1,368-entity roster and 78 transcripts are not in
   this workspace. Every probe used small fictional rosters; loaders accept the
   corpus when present but that path was not exercised. Corpus-derived
   calibration (notably task 60's weights) is therefore not provable here.
4. **Two of my own probe errors, corrected and disclosed.** The first s05 probe
   run showed 2 fails that were my arithmetic (an `x` surface marked failed
   contributes no packets, so 5 items — not 6 — is correct). The first s06
   probe run showed 2 task-51 fails from my wrong brewing-score arithmetic
   and a wrong grouping expectation, plus 1 task-55 fail from expecting the
   label `"other"` for `"nice video?"` (it is `"praise"`, still dropped, still
   not a question). All three were re-proven correct in the follow-up probe.
   The 4 remaining s06 probe fails are the genuine §2 findings.

## Gaps list (every PARTIAL / FAIL / NOT-PROVABLE-HERE)

| # | Task | Verdict | Exact gap | What would prove it fixed |
|---|---|---|---|---|
| 1 | 48 | PARTIAL | `shift_attention()` output is computed but never applied — no caller anywhere in the repo; polling intervals never actually shift. | A caller (sweep runner / `--sweep`) that consumes the attention map, plus an end-to-end test showing a surface's interval changing after first-breaks. |
| 2 | 49 | PARTIAL | Roman-Urdu spelling variants (`saboot` vs `suboot`) do not match the accusation-phrase list; a 15-comment `"saboot"` flood yields 0 spikes. | Variant folding (s07 normaliser) applied to spike phrases, plus a test with a `saboot`-spelled flood. |
| 3 | 59 | PARTIAL | Privacy gate not enforced at 4 entry points: `group_proof_requests`, `verify_two_way_friction`, `tag_temperature`, `classify_topic` — private-sourced inputs are processed without refusal (proven by probe). | `check_public_source` calls at those entry points (or a provenance parameter for `classify_topic`) + adversarial tests in `test_privacy.py`. |
| — | 45 | TICK (caveat) | IG Stories as the spark surface are only observable publicly via reposts/screenshots; the 0.7-confidence path signals this rather than hiding it. | A run against real collectors on Zubair's machine showing a Story-sourced spark traced via a repost. |
| — | 60 | TICK (caveat) | Lexicon weights are placeholders; corpus-derived calibration is not available in this workspace. | The 1,368-entity / 78-transcript corpus loaded, weights re-derived, benchmark re-run. |
| — | 42/43/44/46/47 | TICK (caveat) | All proven on fixtures; live-feed behaviour (real FIR notices, real Shorts/Reels reposts, real podcast transcripts) needs configured mirrors + collectors on Windows. | A live sweep on Zubair's machine with mirrors configured. |
