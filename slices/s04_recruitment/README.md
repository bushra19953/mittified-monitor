# s04_recruitment — SOP tasks 31–40 (Pillar 2 continued)

Discovery health, lead recruitment, collision recruitment, second-degree
budding, cross-platform aliases, quiet decay, loop downranking, clash surge
ranking, flop cooldowns, regional surfacing.

## Run tests

```powershell
cd slices\s04_recruitment
.venv\Scripts\python -m pytest tests\ -q
```

(venv already created here with pytest 9.2.0; system Python has no pytest.)
**94 tests, 94 passed.** (Phase-2 histories, 2026-12-06: **117 tests, 117 passed.**)

## Phase 2 — creator histories (2026-12-06)

| File | Task(s) | What it does |
|---|---|---|
| `recruitment/histories.py` | 25–26, 29–31 | Per-creator history from stored packets: median/MAD baselines (gap, weekly volume, hashtags), roster-baseline rising detection, activity-burst probation state machine, turnover daily sets. Velocity fields are always `velocity_available=False` — RSS carries no view counts |
| `recruitment/models.py` | — | + `CreatorHistory`, `HistoryRun` (slice-local dataclasses) |
| `recruitment/pipeline.py` | — | + `RecruitmentEngine.build_histories()` / `load_histories()` / `load_rising_candidates()`, + `run_histories_stage(base, packets_base, now)` stage entry point (parent `__main__.py` is parent-owned; the stage is ready to call) |
| `tests/test_histories.py` | — | 23 fixture-only tests (fictional handles) |
| `scratch_histories/run_live.py` | — | Live runner: reads `data_live/` read-only, writes `data_live_dev_s04/` |
| `data_live_dev_s04/creator_histories.jsonl` | — | 79 real history rows from the 413 live packets |
| `data_live_dev_s04/rising_candidates.jsonl` | — | Absent (0 rising candidates live — see below) |

Live numbers (2026-12-06, `now`=capture day): 413 packets → **79 histories:
16 baselined, 63 thin** (42 with exactly 1 packet). Creators: 6/8 baselined
(Syed Muzamil Hasan Zaidi, The Pakistan Experience, KHABRI 2.0, Mitti Fied,
Jihan, Naz and Jihan); thin: Naz (4), JSA (3). Outlets: 10/50 baselined
(Dawn 52, Minute Mirror 26, …); 21 feed-author artifacts
(`none@none.com (Reuters)` etc.) get artifact histories and are never
recruited. **Rising candidates: 0** — the only names spiking vs the roster
(SMZH, TPE, KHABRI 2.0) are already graph nodes. **One burst:**
Syed Muzamil Hasan Zaidi, 6 packets in 7d vs median 2/week (own z 4.0),
known creator so flagged, not put on probation. **Turnover: not
assessable** — 1 capture day in the data, task 31 needs 7. View velocity:
unavailable on every history (no view counts in any feed).

## Files written (all inside this slice, plus the two allowed empty `__init__.py`)

## Files written (all inside this slice, plus the two allowed empty `__init__.py`)

| File | Task(s) | What it does |
|---|---|---|
| `recruitment/models.py` | 31–40 | Slice-local dataclasses (`RecruitmentCandidate`, `DiscoveryHealth`, `CollisionEvent`, `Shock`, `LoopRecord`, `MultiPlatformSpike`, `FlopRecord`, `RecruitmentRun`) — core lacks these fields, so they live here per CONTRACT.md |
| `recruitment/_time.py` | — | ISO-8601 parse / age helpers shared by decay, loops, flops |
| `recruitment/turnover.py` | 31 | Jaccard turnover, 7-day dominance check (same ≥10 handles in top-20 every day), automatic widening into adjacent-niche terms, `assess_discovery_health` report |
| `recruitment/recruitment.py` | 32, 33 | Verified-lead recruitment (editors, podcast guests, co-hosts, rival responders, mentioned entities; unknown roles kept as `tagged`); collision recruitment (callout / podcast clip / legal notice vs an established big name → urgent candidate) |
| `recruitment/second_degree.py` | 34 | BFS budding to depth 2 over `GraphEdge`s, weight floor, relation paths, cap |
| `recruitment/aliases.py` | 35 | `AliasIndex`: handle normalisation (case/separator-insensitive), resolve to canonical node, spike fan-out to all linked surfaces, node merge |
| `recruitment/decay.py` | 36 | Quiet creators step down active → demoted (>7d quiet) → cold (>14d); no activity evidence → untouched (fail-safe) |
| `recruitment/loops.py` | 37 | Recycled loops (count ≥2, no fresh shock) downranked ×0.5 (floor 0.1); fresh shock (FIR / leaked receipt / rising challenger / legal notice / new receipt, ≤30d, touching the pair) restores ×1.0 and marks `mutated` |
| `recruitment/surge.py` | 38 | Views/subscriber surge ranking during a live clash, tie-broken by views-vs-own-baseline |
| `recruitment/flops.py` | 39 | Flop cooldown to weekly checks; verified multi-platform spike (≥2 surfaces) overrides the cooldown; unverified/single-surface spikes do not |
| `recruitment/regional.py` | 40 | Per-niche breakout-velocity thresholds (gaming/esports 3.0, rap/music/podcasts 2.5, lifestyle/local_news/civic 2.0), PK/IN region filter, ranked surfacing |
| `recruitment/pipeline.py` | 31–40 | `RecruitmentEngine`: wires everything, owns alias/flop/loop registries, persists candidates append-only via `core.store.JsonlStore` |
| `recruitment/__init__.py` | — | Public exports |
| `tests/` | — | conftest (adds `src/` + slice dir to `sys.path`), fixtures (fictional handles only), 10 test files |

Core edits: **only** the two empty files the task allowed —
`src/mittified_monitor/__init__.py`, `src/mittified_monitor/core/__init__.py`
(core `models.py`/`store.py` untouched). No edits outside this slice.

## What is real vs stubbed

- **Real, implemented as pure logic:** all ten tasks' decision rules, with
  boundary tests (dominance at exactly 10 shared handles, decay at exactly
  7/14 days, downrank floor 0.1, spike override rules, per-niche thresholds).
- **Integration points, not stubs:** the slice produces decisions and lists;
  other slices consume them — widened search terms → sweep (s01/s02);
  spike fan-out list → sweep re-prioritisation (s02); verified-spike flag →
  corroboration gate (s07); tagged-people input → Gemini Web / human (see
  below). Nothing is faked: no network calls anywhere in this slice, no
  invented corpus data (the 1,368-entity corpus is absent; fixtures stand in).
- **Verified live:** end-to-end smoke run from the project root
  (`RecruitmentEngine` + verified lead → candidate → JSONL round-trip).

## SOP items that cannot be built exactly as written

1. **Task 32 — role tagging.** Full NLP role extraction (who is an editor vs
   a podcast guest) is smart reading, which the SOP assigns to Gemini Web
   (human-side). This slice takes structured `tagged_people` input
   (handle/role/evidence) and does the recruitment bookkeeping. If the
   pipeline is ever fed raw text, roles fall back to `tagged`/`mentioned`
   rather than guessed.
2. **Task 33 — "the instant".** Detection runs synchronously at event
   ingest; there is no live event stream in this workspace yet, so "instant"
   means "at ingest time". The live feed is the spillover slice's job (s05).
3. **Task 31/35 — applying the output.** Widened search terms and spike
   fan-out lists are produced here; actually reconfiguring collectors /
   re-prioritising polls belongs to the sweep slices (s01/s02). The lists are
   the contract between the slices.
4. **Task 32 — "verified lead".** Core `Lead` has no explicit verified flag,
   so this slice uses a documented local rule: `blocked_reason == ""` +
   live status (`new`/`watching`/`covered`) + an earliest primary receipt
   URL. `recruitment_blocked_reason()` names the refusal when it fails.
5. **Task 39 — "verified" spike.** Verification itself is the
   corroboration gate (s07); this slice only consumes the boolean flag and
   refuses to treat unverified spikes as overrides.
6. **Task 36 — "low-yield".** Yield is measured here as recency of
   yield-bearing activity (`last_seen_at` / activity record). True yield
   scoring (views per upload vs baseline) is s03's metric; this slice decays
   on quietness, which is the observable proxy available without it.

## Phase-2 history limits (cannot be built exactly as written yet)

7. **Tasks 25/27/28 — view velocity.** RSS feeds carry no view counts,
   so no views-per-hour breakout, no 1st-hour acceleration, no
   comment/share velocity exists in this layer. Histories record
   `velocity_available=False` + `velocity_reason=no_view_data_in_feed`
   on every row; `recent_count`/`own_baseline_z` are posting-activity
   signals only and must never be presented as view spikes.
8. **Tasks 29–30 — probation.** Probation here is activity-burst
   probation (2 independent posting bursts graduate, 5 below-median runs
   demote, 14-day expiry). The view-based watchlist in s03
   (`probation.py`) stays the authority once view data exists; this layer
   feeds it rising names. Known roster creators bursting are flagged on
   their history but never (re-)placed on probation.
9. **Task 31 — turnover.** Needs 7 capture days; the live data has 1, so
   the run reports turnover 0.00 as a placeholder and says so in its notes.
10. **News handles are outlets, not creators.** `creator_kind` is
    `outlet` for platform `news` and `artifact` for feed-author junk
    (`none@none.com (…)`, URLs, `| …`). Only `creator`-kind histories can
    become rising candidates. RSS backfill also mixes years-old items into
    one sweep, so median gaps are feed-mix cadence, not true upload
    cadence — each history carries `span_days`/`dated_count` so callers
    can see that.

## Hard-rule compliance

- $0, public data only; no network calls in code or tests (fixtures only).
- No login-wall bypass, anti-detect, proxies, fake accounts, credentials.
- No private DMs / WhatsApp / closed groups anywhere; human-forwarded tips
  are out of scope for this slice by design.
- No real handles, phones, or personal data in code, fixtures, or tests
  (all handles are `fixture_*` / `fixture_core_*`).
- Every gate that blocks names its reason (`recruitment_blocked_reason`,
  `blocked_reason` field on candidates, `in_cooldown` / `weekly_cadence` /
  `verified_multi_platform_spike` flop reasons). No computed-but-unread
  gate results: every computed result is returned to the caller.
