# s10_learning — Report (tasks 91–100 + Windows packaging)

## Blocker 1 — Headless learning (2026-12-06)

The tkinter bottleneck is killed: s10 Learning no longer waits for a
human to click Cover / Watch / Kill. `slices/s10_learning/view_tracking.py`
is the new headless loop (no tkinter anywhere in its import chain), in
two halves:

- **Network half — `run_view_tracking_stage(base)`**: re-checks the view
  counts of tracked videos (Mittified's own clips + Khabri 2.0 / Soomro
  Says, from `packets.jsonl`) via the existing yt-dlp adapter
  (`performance.fetch_video_views`: public metadata, no login, no
  cookies, no paid API) and appends one row per observation to
  `view_series.jsonl`. It runs OUTSIDE `sweep.py`'s main loop, at the
  stage boundary, with its own bounded budget (40 fetches/run,
  least-recently-checked first, ≥2s pacing, 24h backoff after a
  bot-check/network failure — a failure is never a flop). It also syncs
  covered videos' 48h/7d observations into `performance.jsonl`, so the
  existing task-94 path folds them.
- **Pure half — `apply_objective_learning(base, weights)`**: no network,
  wired into `run_learning_stage` as step 4b (before recorded
  performance, so freshly synced 48h/7d rows apply in the same run).
  Folds OBJECTIVE outcomes into `weights.json`: breakouts (a tracked
  video ≥1.5× its channel's median views, ×1.10, attributed to its lead
  via packet → cluster → lead, else platform-only), race-breakout wins
  (a race win whose own video also broke out vs the competitor's
  baseline, ×1.10 on the first surface), and cross-surface convergence
  (a lead spanning 2+ platforms, ×1.02 — Watch-scale, because leads
  share platform features and Cover-scale would compound 14 converged
  leads into the 3.0 clamp in one run). Every outcome applies once
  (`breakouts.jsonl` dedupe, `learning_state.json` convergence ledger),
  so re-runs never compound. Human decisions stay as step 1 — one more
  optional signal, never a requirement. `run_learning_stage` takes
  `fetch_views=False` by default (no network surprise); the scheduler
  enables it at the stage boundary, or calls `run_view_tracking_stage`
  directly (parent wires the one line in `__main__.py` — parent-owned,
  not edited here).

**Live proof** (`scratch_headless_proof/`, `PROOF.json`): a full copy of
`data_live` (29M; `data_live` itself untouched — its `weights.json`
still reads `platform:youtube 1.4641`, no `view_series.jsonl` there).
`run_view_tracking_stage` fetched **40/45** tracked videos live
(40-cap, 0 failures; the 5 newest left for the next run) and stored 40
series rows. Real baselines from real counts: Khabri 2.0 median 60,376
(6 videos), Soomro Says 17,439, Mitti Fied 694. **4 real breakouts**,
all attributed to leads: Soomro `wKfPfQ1d5mA` 103,757 views (5.95×),
`nuupRecgi50` 88,706 (5.09×), `TC9FcxvUjg0` 86,173 (4.94×), and an
OWN-video breakout — Mittified `WfQYCcNGGtw` 2,196 views (3.16× its own
baseline). `run_learning_stage` with **0 decisions on file** applied 4
breakouts + 14 convergences (0 race-breakout wins — honest: our race
videos sit far below Khabri's baseline; the 4 race wins were already
promoted in earlier runs) and moved `weights.json` from 1 feature to
**42 features**, `platform:youtube` 1.4641 → **2.1094** (below the 3.0
clamp). A second learning run on the same copy applied 0 of everything
with weights byte-identical — idempotent. No covered videos exist in
the live store yet, so 48h/7d performance applied 0 (honest, not
stubbed). Caveat: the Khabri bot-check seen in recon (9/15 failed an
hour earlier) did NOT recur in the proof run (0/40 failed) — it is
intermittent; the 24h backoff path is unit-tested, not live-proven.

**Tests: 138 passed, 2 failed** (`python -m pytest slices/s10_learning/ -q`).
The 2 failures are `test_packaging.py` (scheduler XML has no
CalendarTrigger; IG roster is now 17 handles, not 3) — both assert on
files other coordinators are editing concurrently in the working tree
(`MittifiedMonitor-Sweeps.xml`, `slices/s02_sweep/config.py`); neither
file is touched by this change and the failures are unrelated to it.

| File | Tests | Covers |
|---|---|---|
| test_badges.py | 6 | task 91 |
| test_shortlist.py | 7 | task 92 |
| test_learning.py | 8 | task 93 |
| test_performance.py | 9 | task 94 |
| test_race.py | 7 | task 95 |
| test_gap_mining.py | 6 | task 96 |
| test_miss_audit.py | 5 | task 97 |
| test_recalibration.py | 8 | task 98 |
| test_judgment_benchmarks.py | 10 | tasks 99 + 100 |
| test_packaging.py | 4 | spec / XML / INSTALL.md |
| test_view_tracking.py | 18 | Blocker 1: headless view tracking + objective learning |

## Files written (slice)

`slices/s10_learning/` — `badges.py` (91), `shortlist.py` (92),
`learning.py` (93), `performance.py` (94), `race.py` (95),
`gap_mining.py` (96), `miss_audit.py` (97), `recalibration.py` (98),
`judgment.py` (99), `benchmarks.py` (100), `view_tracking.py`
(Blocker 1: headless view tracking + objective-outcome learning),
`__init__.py`, `tests/` (11 files + conftest), `fixtures/` (4 synthetic
JSON files).
No core files edited (`src/mittified_monitor/__init__.py` and
`core/__init__.py` already existed).

## Files written (packaging, project root)

- `launcher.py` — frozen-exe entry point (see below).
- `mittified_monitor.spec` — PyInstaller one-folder build.
- `MittifiedMonitor-Sweeps.xml` — Task Scheduler 1.2 task (daily 07:00,
  hourly repetition 16h, 30-min RandomDelay = jittered 1–2h sweeps).
- `INSTALL.md` — exact Windows setup steps.
- `.gitignore` — added `build/` + `dist/` (packaging hygiene only).

## What is real vs stubbed

**Real, working:** badge levels; ready-to-cut shortlist with exclusion
reasons; decision learning loop (multiplicative weights, clamped
0.10–3.0, plain-JSON persistence); performance feedback (flop drops
platform+creator weights ×0.85, hit lifts ×1.05, 48h early-flop warning);
lead_minutes/win-loss (positive = Mittified led) + 1.5x breakout trigger
+ first-surface promotion; gap mining (orphaned-demand phrase heuristics
on recorded comments, ≤5-item Gemini Web batches); weekly miss-audit
(due check, missed creators/slang/clusters, candidate pool + slang
boost); threshold recalibration (median winning ratio ×0.9, 10%
hysteresis, bounds 0.5–10.0); judgment-only card contract (7 required
inline fields); benchmark harness (precision/recall/F1, fixture loading
with a hard error — never invented data — when a fixture is missing).

**Packaging proven on this Linux box:** `pyinstaller
mittified_monitor.spec` builds clean (0 hidden-import errors);
`dist/MittifiedMonitor/MittifiedMonitor` (32M) launches the tkinter
triage UI — proven under `xvfb-run` (ran 8s until the timeout killed
it; exit 124 = timeout, not an app error). Headless without a display
it exits 2 with a clear "no display" message. The shipped Windows
build must still be run once on Windows itself (this binary is Linux).

**Stubs / boundaries:** no network calls anywhere in the slice; all
inputs are recorded values or fixtures. The real corpus (451 videos,
1,368 entities, 78 transcripts) is NOT in this workspace — benchmarks
run against clearly-marked synthetic fixtures only. Comment/video
fetching is other slices' work; gap mining and miss-audit consume
recorded data. Gemini Web batches are exports for human-side use, never
sent by code.

## Two real bugs found and fixed during packaging

1. **Spec entry point:** pointing PyInstaller at
   `src/mittified_monitor/__main__.py` directly breaks the frozen exe —
   a script run as `__main__` has no parent package, so its relative
   import (`from .ui.shell import run`) always fails. Fixed with
   `launcher.py`, which imports the package properly.
2. **Slice bundling:** copying slices as datas is not enough —
   PyInstaller never scans data files for imports, so slice code failed
   at runtime on its own imports (`mittified_monitor.core.store`).
   Fixed: slice modules travel as `hiddenimports` (analyzed, with
   `slices/` on pathex); datas carry fixtures only. Also found while
   fixing this: a sibling slice's `.venv` was being walked into the
   bundle — the spec now excludes `tests`, `__pycache__`, `.venv`,
   `venv`, and hidden dirs.

## Integration points for the parent (not mine to decide)

- `__main__.py` (parent-owned) must accept `--sweep` and
  `--miss-audit` for the scheduled runs in the XML / INSTALL.md.
  Until then, scheduled tasks have no headless entry point.
- **Blocker 1 hook (parent, one line):** the view-tracking stage needs
  a scheduler entry — either a `--view-tracking` flag calling
  `s10_learning.view_tracking.run_view_tracking_stage(base)` after the
  sweep / before learning, or `run_learning_stage(base,
  fetch_views=True)`. Without it the learning stage still moves weights
  on the stored series, but no fresh view counts are ever fetched.
  `sweep.py` itself is untouched by design (another worker owns its
  budgets).
- The s09 shell loads `s09_triage` at runtime; the spec bundles it.
  If the parent later moves slice modules into `src/`, the spec's
  slice helpers become unnecessary — delete them then.
- `build/` + `dist/` (32M) are left in the project root as proof of
  the build; both are now gitignored.

## SOP items that cannot be built as written

- **Task 100 (benchmarks on Top-78 + rising 2023–2025):** cannot be run
  against the real corpus — it is not in this workspace. The harness
  is real and fixture-verified; real benchmark numbers need the corpus
  loader (parent) or the corpus files present.
- **Task 96 (comment mining on dormant Khabri YT):** the mining itself
  is Gemini-Web-side; this slice builds the batch export and the
  demand heuristics on recorded comments. Live comment fetching is a
  collector concern (s01/s06), not this slice.
- **Task 99 (judgment-only UX):** this slice is the testable contract
  (`audit_lead_card`); the UI that must satisfy it is s09's.
