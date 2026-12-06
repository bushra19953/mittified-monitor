# s10_learning — Report (tasks 91–100 + Windows packaging)

## Tests: 92/92 green

`python -m pytest slices/s10_learning/ -q` → **92 passed**.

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

## Files written (slice)

`slices/s10_learning/` — `badges.py` (91), `shortlist.py` (92),
`learning.py` (93), `performance.py` (94), `race.py` (95),
`gap_mining.py` (96), `miss_audit.py` (97), `recalibration.py` (98),
`judgment.py` (99), `benchmarks.py` (100), `__init__.py`, `tests/`
(10 files + conftest), `fixtures/` (4 synthetic JSON files).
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
