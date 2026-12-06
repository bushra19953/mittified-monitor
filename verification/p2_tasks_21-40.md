# Pillar 2 verification — SOP tasks 21–40 (Mittified Monitor)

**Scope:** tasks 21–40, implemented in `slices/s03_graph/` + `slices/s04_recruitment/`.
**Method:** read-only. For every task: (1) quoted requirement, (2) implementing code
cited file:line, (3) proof run by me — the slice pytest suite plus an independent
probe script with my own numbers (`/tmp/p2_probe.py`, 93 checks, fixtures only,
no network, no real handles/phones). Nothing was changed; bugs found are reported,
not fixed.
**Commands run (project venv, separate processes per slice):**
- `.venv/bin/python -m pytest slices/s03_graph -q` → **58 passed**
- `.venv/bin/python -m pytest slices/s04_recruitment -q` → **94 passed**
- `.venv/bin/python /tmp/p2_probe.py` → **91/93 checks passed** (the 2 failures
  are the same task-31 defect, see below)

**Counts: 11 TICK / 9 PARTIAL / 0 FAIL / 0 NOT-PROVABLE-HERE** (primary verdicts).
Three cross-cutting NOT-PROVABLE elements are listed at the end — they attach to
otherwise-TICK tasks and do not change those verdicts.

## Verdict table

| Task | Verdict | Requirement (SOP, quoted) | Evidence — code + proof I ran |
|---|---|---|---|
| 21 | **TICK** | "Treat the `1,368` historical entities as a living weighted graph where every co-mention, reply, or roast raises edge weight and unmentioned nodes decay over a 30-day half-life." | `slices/s03_graph/graph.py:23` (`BUMP_WEIGHTS` co-mention 1.0 / reply 1.5 / roast 2.0), `:30` (`HALF_LIFE_DAYS = 30.0`), `:86` `bump()`, `:118` `decay()` (`weight *= 0.5 ** (days / 30)`). Probes P01a–d: bumps exact incl. symmetric co-mention; unknown kind raises `ValueError`. P02a–b recomputed by hand: edge 8.0 → **4.0 at +30d** → **2.0 at +60d**; P02c repeat decay at same timestamp is a no-op. P03a/c: edgeless stale node fades to cold via `tick()`. Loaders `slices/s03_graph/loaders.py:63` `load_entities_report()` — P23a fixture CSV loads 5 nodes; P23c missing corpus raises `FileNotFoundError` (loud, nothing invented). Tests: `tests/test_graph.py`, `tests/test_loaders.py`, `tests/test_integration.py` (all green in the 58). Caveat: the real 1,368-entity corpus is not in this workspace — see NOT-PROVABLE §3. Note: `decay()` alone does not fade edge-bearing nodes (P03b: stale node with a 0.44-weight edge stays `active` until `tick()`'s re-earn pass fades it) — node decay is mediated through edges + slot re-earning, not a node-level half-life. |
| 22 | **TICK** | "Ban permanent VIP whitelists; every creator must earn their active slot through recent view velocity or cross-creator spillover, or fade into cold storage." | `slices/s03_graph/graph.py:152` `pin_vip()` raises `RuntimeError`; `:36–37` `VELOCITY_FLOOR = 1.5`, `SPILLOVER_FLOOR = 2.0`; `:162` `refresh_active_slots()`; `:200` `cold_storage()`. Probes P04a–c: `pin_vip` raises; score exactly 1.5 earns active, 1.49 fades; edge 2.0 to an active node earns a slot via spillover. Tests: `tests/test_graph.py` (green). |
| 23 | **TICK** | "Discover unindexed creators automatically from outbound `@mentions`, YouTube description credits, pinned comments, and News/TV tags instead of static seed lists." | `slices/s03_graph/discovery.py:61` `extract_mentions()`, `:72` `extract_description_credits()`, `:96` `extract_pinned_comment_mentions()`, `:101` `extract_news_tags()`, `:111` `discover_candidates()`. Probes P05a–d: emails never match as mentions; `ft./with/credit:` lines parsed; 4 candidates deduped across surfaces with first-source-wins. Tests: `tests/test_discovery.py` (green). Minor limitation (noted, not a gap): `@a-b` parses as `@a` (P05b) — the handle regex stops at `-`. |
| 24 | **PARTIAL** | "Reserve `40%` of `1–2h` discovery bandwidth outside stale Ducky/Iqra loops for rising `10k–200k` creators and starved biomes (esports/PMGC, rap, podcasts, FIR/civic) that `Khabri 2.0` misses." | `slices/s03_graph/discovery.py:23` `RESERVED_FRACTION = 0.40`, `:24–25` rising 10k–200k, `:144` `DiscoveryBudget.allocate()`. Probes P06a–c recomputed: 10 slots → 4 reserved / 6 core / 3 rising / 1 unused; with zero rising candidates the core still gets only 6 and `reserved_unused = 4` — reserved slots are never handed to the stale loop. **Gap:** `DiscoveryBudget` has **no production caller** — it is exercised only by `tests/test_discovery.py` and `tests/test_integration.py`. No discovery cycle in the app applies the reservation (the s01/s02 sweep never imports it; the s04 pipeline never uses it), so in the running system the 40% is reserved nowhere. |
| 25 | **TICK** | "Measure breakout performance by views-per-hour divided by that channel's rolling 20-video median so a 15k-subscriber creator hitting 120k views outranks stale mega-channels." | `slices/s03_graph/velocity.py:40` `breakout_score()` (`views_per_hour / baseline_median_views`); `slices/s03_graph/baselines.py:57` `rolling_baseline()` (`ROLLING_WINDOW = 20`, `:15`). Probes P07a–b with my own numbers: 120k views @ 60 min / median 2k = **60.0**; mega 500k @ 60 min / median 200k = **2.5** — small creator outranks mega. P07c: 25 videos with 5 ancient 9,999,999-view flukes → baseline uses last 20 only, median 2000. Wiring proven in `tests/test_integration.py:50–52` (baseline → score → `tick()` → active slot). |
| 26 | **PARTIAL** | "Use median and median absolute deviation (MAD) instead of mean and standard deviation so one old viral fluke never hides a small creator's real baseline." | `slices/s03_graph/baselines.py:42` `median()`, `:49` `mad()`, `:57` `rolling_baseline()`, `:29` `Baseline.robust_zscore()`. Probes P08a–c recomputed: median([1k,2k,3k,2k,1M]) = **2000** (mean would be 201,600); MAD = 1000; 19×2k + 1M fluke → median 2000, MAD 0.0, z-score(1M) = 998,000. P08d: `grep` for `statistics.mean|stdev|pstdev|variance` across s03+s04 non-test code → **zero hits**. **Gap:** the MAD half is dead code — `mad_views` / `robust_zscore` have **zero production callers** (only `baselines.py` itself and `tests/test_baselines.py` reference them). Median is consumed by real decisions (probation demotion, surge tie-break, baseline rate); MAD is computed, unit-tested, and used by nothing. |
| 27 | **TICK** | "Measure `1st-hour acceleration` (`views / (age_min * channel_baseline_rate)`) in minutes `15–60` instead of waiting for lifetime median, catching breakouts `12+` hours before `Khabri 2.0` uploads." | `slices/s03_graph/velocity.py:61` `first_hour_acceleration()`; `:16–17` window 15–60; `:50` `baseline_rate_per_min()` (median of per-video rates). Probes P09a–d: rates [100, 100, 1500] → median rate **100** (mean would be 566.7); accel = 6000/(30×100) = **2.0** at age 30; `None` at ages 10 and 61, defined at 15 and 60; `None` with zero baseline rate. Caveat: the "12+ hours before Khabri 2.0" lead is NOT-PROVABLE-HERE (needs real upload timestamps vs Khabri — see §3). |
| 28 | **TICK** | "Weight comment-to-view ratio and early share velocity alongside raw views to separate genuine audience eruption from paid boosts or bot traffic." | `slices/s03_graph/velocity.py:83` `authenticity()`; `:22–26` bands (floor 0.0005, genuine 0.001, ceiling 0.05, suspicious ≥50k views); `:76` `comment_to_view_ratio()`. Probes P10a–c: bought case (100k views, 10 comments, ratio 0.0001) → **suspicious** with `low_comment_ratio`; genuine case (ratio 0.005, shares 0.6× baseline) → **genuine**, score 1.0. Judgement-call note: the band constants are author-chosen (SOP gives no numbers). |
| 29 | **PARTIAL** | "Place rising Desi creators outside the `1,368`-entity roster onto a 14-day probation watchlist when their view-to-subscriber ratio spikes." | `slices/s03_graph/probation.py:26` `PROBATION_DAYS = 14`, `:29` `VIEW_TO_SUB_SPIKE = 1.0`, `:77` `place()`, `:47` `view_to_sub_ratio()`. Probes P11a–d: 120k/15k outsider placed at ratio **8.0**, `expires_at` exactly start + 14d; roster member not placed; ratio 0.5 not placed. **Gap:** the "Desi" qualifier is unenforced — `place()` takes no region/nationality argument (P11e), so any non-roster creator worldwide qualifies. |
| 30 | **TICK** | "Graduate probation creators into the active Tier-1 watchlist automatically after two independent velocity spikes, and demote them if five uploads stay below median." | `slices/s03_graph/probation.py:32–36` (`GRADUATION_SPIKES = 2`, `SPIKE_INDEPENDENCE_HOURS = 24.0`, `DEMOTION_STREAK = 5`); `:98` `record_spike()` (different video AND ≥24h apart); `:122` `record_upload()`; `:139` `expire()`. Probes P12a–f: repeat spike on same video doesn't count; 2nd video 19h later doesn't count; 2nd video 25h later → **graduated**; 4 sub-median uploads still probation, 5th → **demoted**; one at/above-median upload resets the streak. Design note (not a gap against the literal text): graduated creators can never be demoted — `record_upload` returns `"unknown"` after graduation (P12g). If "demote them" was meant to cover graduated creators too, that path is missing. |
| 31 | **PARTIAL** | "Measure discovery health by entity turnover rather than raw post volume; if the same 10 to 20 handles dominate seven straight days, widen search terms to adjacent sub-niches automatically." | `slices/s04_recruitment/recruitment/turnover.py:14–16` (`DOMINANCE_DAYS = 7`, `DOMINANCE_TOP_N = 20`, `DOMINANCE_MIN_SHARED = 10`); `:33` `jaccard_turnover()`, `:51` `dominant_handles()`, `:75` `widen_search_terms()`, `:97` `assess_discovery_health()`. Probes P13a, P13c–d with sets: 12 shared handles × 7 days → dominated, widened terms include "diss track"; Jaccard identical 0.0 / disjoint 1.0; 6-day window never dominates. **Gap 1 (defect, reproduced):** `assess_discovery_health` **crashes with `TypeError: unsupported operand type(s) for |: 'list' and 'list'`** on ordered-list daily windows (probe P13b2) — the exact input shape `dominant_handles()` documents ("Each day may be an ordered list…") and its own tests use. The same crash propagates through `RecruitmentEngine.daily_maintenance` (probe P24e). No shipped test passes lists to `assess_discovery_health` (all use sets via `tests/fixtures.py::daily_sets`), so the suite stays green while the main entry point is broken for that shape. **Gap 2:** widened terms are produced but never applied — no collector in s01/s02 consumes them (module docstring admits this; grep confirms zero consumers outside s04/tests). |
| 32 | **PARTIAL** | "Expand the network on every verified lead by recruiting newly tagged editors, podcast guests, co-hosts, and rival responders into the candidate pool." | `slices/s04_recruitment/recruitment/recruitment.py:62` `recruit_from_lead()`, `:38` `is_verified_lead()`, `:123` `detect_collision()` (task 33); engine wiring `slices/s04_recruitment/recruitment/pipeline.py:73` `process_verified_lead()` (recruits + buds 2nd-degree, `:195` `save_candidates()` persists to JSONL). Probes P14a–c: verified lead + tagged editor → candidate; unknown role kept as `"tagged"` (never dropped); known handles skipped; blocked lead recruits nobody. P24a–b: engine recruits + buds + persists 4 candidates, reload round-trips. **Gaps:** (a) "verified" is a slice-local proxy (`blocked_reason == ""` + live status + earliest-receipt URL, `recruitment.py:38`) because core `Lead` has no verified flag — the SOP's verified lead (presumably s07-corroborated) is not actually connected; (b) no production caller feeds real verified leads into `process_verified_lead`; (c) role tagging itself is human/Gemini-Web input by design (SOP engine split — acceptable, noted). |
| 33 | **PARTIAL** | "Trigger collision-based recruitment the instant an unknown or small creator clashes with an established big name via a callout, podcast clip, or legal notice." | `slices/s04_recruitment/recruitment/recruitment.py:123` `detect_collision()`; `:35` `BIG_SUBSCRIBER_FLOOR = 200_000`; engine `pipeline.py:121` `process_collision()`. Probes P15a–d: unknown/small vs 500k-sub active big via callout → **urgent** candidate; both-established → `None`; non-collision kind → `None`; unknown big name → `None`. **Gap:** "the instant" — detection is synchronous at ingest, but there is no live event feed anywhere in the app calling `detect_collision`/`process_collision` (grep: zero consumers outside s04/tests). The detector exists; nothing triggers it. |
| 34 | **TICK** | "Bud second-degree connections around rising entrants early so their close circle is already tracked before the next escalation." | `slices/s04_recruitment/recruitment/second_degree.py:20` `bud_second_degree()` (BFS depth 2, `min_weight = 1.0`, cap 25). Probes P16a–b: entrant→bud_a (2.0) →bud_b (1.5) returns both with degrees 1/2 and full relation path; sub-weight (0.4) edge ignored. Wired into `pipeline.py:73` `process_verified_lead()` and proven end-to-end in probe P24a. Tests: `tests/test_second_degree.py` (green). |
| 35 | **PARTIAL** | "Track cross-platform identity aliases across YouTube, Instagram, X, Facebook, and TikTok as one canonical node so a spike on one surface triggers monitoring on all linked surfaces." | `slices/s04_recruitment/recruitment/aliases.py:33` `AliasIndex` (`:53` `resolve()`, `:60` `fan_out()`, `:76` `merge_nodes()`); engine `pipeline.py:131` `fan_out_spike()`. Probes P17a–d: a node with yt/ig/x aliases resolves from every platform to one canonical id; `fan_out` returns all linked surfaces with the spiked one first (`["x", "instagram", "youtube"]`); merge unions aliases and takes max subscribers. **Gap:** the operative clause — "a spike … **triggers monitoring** on all linked surfaces" — has no consumer. The s02 sweep never imports `AliasIndex`/`fan_out`, so no polling is ever re-prioritised. The trigger list is produced; the trigger doesn't fire. |
| 36 | **PARTIAL** | "Let quiet, low-yield creators decay out of active daily scanning on their own so the active roster stays fast and cheap." | `slices/s04_recruitment/recruitment/decay.py:16–17` (`QUIET_DAYS = 7`, `DEMOTE_AFTER_DAYS = 14`); `:38` `decay_quiet_creators()`; wired into `pipeline.py:151` `daily_maintenance()` (proven in P24c). Probes P18a–b: active + 16d quiet → demoted; demoted + 26d quiet → cold; fresh and no-evidence nodes untouched (fail-safe). **Gap:** the module measures only **quietness** (recency of last activity), never **yield**. A creator posting daily below-median videos is low-yield but not quiet, and never decays via this module. The s04 agent's own report concedes this ("quietness … the observable proxy available without s03's yield metric"). |
| 37 | **TICK** | "Downrank recycled loops between exhausted legacy creators unless a fresh shock like an FIR, leaked receipt, or rising challenger mutates the story." | `slices/s04_recruitment/recruitment/loops.py:19–21` (`SHOCK_WINDOW_DAYS = 30`, `DOWNRANK_FACTOR = 0.5`, `DOWNRANK_FLOOR = 0.1`); `:42` `apply_loop_downrank()`; `:90` `record_loop()`. Probes P19a–e: loop_count 2, no shock → ×0.5 `downranked`; fresh FIR (≤30d, touching pair) → ×1.0 `mutated`; 60-day-old FIR does not mutate; floor clamps 0.15×0.5 → 0.1; first-time loop untouched. Wired into `pipeline.py:151` + `record_loop_for()`. Note: "exhausted legacy" status is not checked — any pair at loop_count ≥ 2 downranks; shock kinds are a superset of the SOP's examples (also `legal_notice`, `new_receipt`), which is a faithful extension. |
| 38 | **PARTIAL** | "Rank rising creators by sudden view-to-subscriber surges during a live clash rather than chasing legacy channels with dead subscriber counts." | `slices/s04_recruitment/recruitment/surge.py:27` `rank_clash_risers()` (`:13` `surge_ratio()`, `:20` `baseline_multiple()`). Probe P20a–c with my numbers: 15k subs / 120k views → surge **8.0**, rank 1; stale mega 500k / 300k → surge **0.6**, rank 2; non-clash row excluded despite 9,999,999 views. **Gap:** `rank_clash_risers` has **no production caller** — it is not in the s04 pipeline, not called by any other slice; only `tests/test_surge.py` and the package `__init__` export use it. Nothing ranks risers during a live clash in the running system. |
| 39 | **TICK** | "Cool down entities linked to past Mittified flops to weekly checks unless a verified multi-platform spike triggers a fresh alert." | `slices/s04_recruitment/recruitment/flops.py:19` `record_flop()` (default `cooldown_days = 7`), `:35` `weekly_due()`, `:45` `should_check_now()`; `:16` `MIN_SPIKE_SURFACES = 2`; engine `pipeline.py:138` `flop_check()`. Probes P21a–f: never-checked → due; checked 1 day ago → not due; verified 2-surface spike → `(True, "verified_multi_platform_spike")`; unverified spike and verified single-surface spike → `(False, "in_cooldown")`. The `verified` flag is consumed from s07's corroboration gate by design (module docstring) — the flag's producer exists; the caller that feeds live spikes is the future feed wiring. |
| 40 | **TICK** | "Surface rising regional and niche creators (gaming, music, podcasts, lifestyle, local news) whenever their breakout velocity crosses Pakistani/Indian commentary thresholds." | `slices/s04_recruitment/recruitment/regional.py:16` `NICHE_THRESHOLDS` (gaming/esports 3.0, rap/music/podcasts 2.5, lifestyle/local_news/civic 2.0); `:30` `breakout_velocity()`; `:37` `surface_regional_risers()`; wired into `pipeline.py:151` `daily_maintenance()` (proven in P24c). Probes P22a–b: rap/PK velocity 3.0 ≥ 2.5 surfaced; velocity 2.0, region US, and no-niche candidates all excluded; regional velocity formula is numerically identical to the task-27 formula for the same inputs (both 2.0). Judgement-call note: thresholds are author-chosen constants, uncalibrated against the corpus (no corpus in this workspace); they are plain data, retunable without code changes. |

## Every PARTIAL / FAIL / NOT-PROVABLE-HERE — exact gaps

### PARTIAL — 9 tasks

1. **Task 24 (40% reservation):** `DiscoveryBudget.allocate()` is mathematically exact
   (probes P06a–c) but is called by nothing except tests. No discovery cycle applies
   the reservation. Fix: have the sweep/discovery cycle (s01/s02) actually allocate
   through `DiscoveryBudget` per cycle, or delete the reservation claim.
2. **Task 26 (median + MAD):** MAD is computed and unit-tested but consumed by
   nothing — `Baseline.mad_views` / `robust_zscore` have zero production callers
   (grep-verified). Fix: use `robust_zscore` in at least one real decision
   (e.g. breakout gating or probation demotion), or drop the MAD claim.
3. **Task 29 (probation):** no Desi/region filter — `ProbationWatchlist.place()`
   (`probation.py:77`) takes no region argument; any non-roster creator qualifies.
   Fix: add a region parameter and enforce it at the call site.
4. **Task 31 (discovery health):** **reproduced crash** — `assess_discovery_health`
   with ordered-list daily windows raises
   `TypeError: unsupported operand type(s) for |: 'list' and 'list'`
   (`turnover.py:44` → `:38`, `turnover_over_window` passes lists straight into
   `jaccard_turnover`, which does set union). Minimal repro (ran by me):
   ```python
   from recruitment.turnover import assess_discovery_health
   days = [[f'h{i}' for i in range(12)] + [f'd{d}_x{i}' for i in range(8)] for d in range(7)]
   assess_discovery_health(days, ['drama'])
   # TypeError: unsupported operand type(s) for |: 'list' and 'list'
   ```
   The same crash propagates through `RecruitmentEngine.daily_maintenance`
   (probe P24e). No shipped test covers list input to `assess_discovery_health`
   (all use sets), which is why the suite is green while the entry point is
   broken for the shape `dominant_handles()` documents. Second gap: widened terms
   are produced but never applied to any collector.
5. **Task 32 (recruit from verified leads):** "verified" is a slice-local proxy
   (`recruitment.py:38`: `blocked_reason == ""` + live status + receipt URL) because
   core `Lead` has no verified flag; no production caller feeds real verified leads
   into `process_verified_lead`. Fix: wire the s07 gate verdict into the lead flow.
6. **Task 33 (collision recruitment):** detector logic is correct (probes P15a–d) but
   nothing calls it — no live event feed exists, so "the instant" never happens.
7. **Task 35 (aliases):** `fan_out()` is correct but the sweep never consumes it, so
   a spike triggers no re-prioritised monitoring. Fix: s02 sweep must consume the
   fan-out list on spike.
8. **Task 36 (quiet decay):** only quietness (recency) is measured; low-yield
   (sub-median output) is never measured, so a daily below-median poster never decays.
9. **Task 38 (surge ranking):** `rank_clash_risers()` is correct (probe P20) but has
   no production caller — not even in the s04 pipeline. Nothing ranks risers during
   a live clash.

### FAIL — none

No task is missing outright or broken across the board. The one hard defect is the
task-31 list-input crash (counted under PARTIAL above, since the set-input path works).

### NOT-PROVABLE-HERE (cross-cutting, attached to otherwise-TICK tasks)

- **Task 21 / real corpus:** the 1,368-entity `Table data.csv` and 78 transcripts live
  on `E:/Daily/Project-MzMongol/` and are not in this workspace. Loaders are proven
  only against the 5-entity fixture CSV (`P23a`). Loading the real corpus at scale
  (1,368 nodes, decay/save/load round-trip, performance) is unproven here.
- **Task 27 / "12+ hours before Khabri 2.0":** the acceleration metric is proven, but
  the claimed 12-hour lead over Khabri 2.0 uploads needs real upload timestamps for
  both channels — no such data exists here.
- **Tasks 24/31/33/35/38 / live behaviour:** the "automatic" / "instant" / "trigger"
  halves of these tasks can only be proven with a live feed + a running sweep cycle,
  which does not exist in this workspace yet. That is the common thread behind five
  of the nine PARTIALs: the pure logic is proven, the wiring that makes it happen
  on its own is not.

## Minor notes on TICK tasks (limitations, not verdict changes)

- Task 21: node-level decay is mediated through edges + `tick()` re-earning
  (probe P03b) — `decay()` alone never fades an edge-bearing node, however stale.
- Task 23: `@a-b` parses as `@a` (probe P05b) — handle regex stops at `-`.
- Task 25: the mega-channel also clears the absolute 1.5 floor (score 2.5 → active,
  probe P25a) — "outranks" is about rank order, not the slot.
- Task 27/28/40: band/threshold constants (comment ratios 0.0005/0.001/0.05; niche
  thresholds 3.0/2.5/2.0) are author-chosen; the SOP gives no numbers.
- Task 30: graduated creators can never be demoted (probe P12g) — open design
  question, not a failure of the literal text.

## Reproduction

```bash
cd ~/workspace/mittified_monitor
.venv/bin/python -m pytest slices/s03_graph -q        # 58 passed
.venv/bin/python -m pytest slices/s04_recruitment -q  # 94 passed
.venv/bin/python /tmp/p2_probe.py                      # 91/93 (2 fails = task-31 bug)
```
Probe script: `/tmp/p2_probe.py` (ephemeral — rerun from this report's P-checks if
needed; all probe numbers are my own, independent of the shipped test files).
