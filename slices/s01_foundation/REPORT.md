# s01_foundation — delivery report (SOP tasks 1–10)

## Tests

**76 passed, 0 failed** — `.venv/bin/python -m pytest tests/ -q`
(1.12s). Run from `slices/s01_foundation/`; pytest 9.2.0 in the slice-local
`.venv` (system pip is PEP 668-blocked, so the venv lives in the slice dir).

## Files written (all under `slices/s01_foundation/`)

- `feeds.py` — task 1: `PublicFeedClient` (RSS 2.0 / Atom / JSON Feed,
  stdlib `urllib`, no cookies/auth/proxy); refuses credential URLs,
  non-http(s) schemes, and any api-key/token/auth config key.
- `sessions.py` — tasks 2–3: isolated profile dir under the app data dir;
  `guard_real_profile_path` refuses real Chrome/Firefox/Edge/Brave/Opera
  profile paths; `validate_storage_state` refuses authenticated cookies for
  YouTube/Google/AdSense/Meta/Facebook/Instagram; `fallback_plan` maps each
  platform to an unauthenticated public surface.
- `ban_risk.py` — task 4: `classify_demand` + `BanRiskCeiling` (drop with
  named `blocked_reason`, fallback to manual bookmark queue or
  cross-platform mirror); `BookmarkQueue` (append-only JSONL via
  `core.store`); `mirror_candidates`.
- `registry.py` — task 6: `SurfaceRegistry.run_all()` contains each
  surface's failure; pause/drop/resume persisted as flat `surfaces.json`.
- `pacing.py` — task 7: `Pacer` with hard >= 2s per-host floor (lower
  values refused), jitter, 1–2h cycle / 20–30 min spike / 24h stale delays.
- `change_detection.py` — task 8: GUID / publish-timestamp / reply-count
  deltas only; flat JSON seen-state, corrupt state restarts empty.
- `circuit_breaker.py` — task 9: `classify_response` (429 / retry-after /
  captcha markers / blank 200 / login wall / transport error); breaker trips
  on the first hit, ignores further records while open, one probe after
  cooldown, state persisted as flat JSON.
- `ingest.py` — tasks 5, 10: text-first `AssetPacket` capture (4000-char
  cap) into flat JSONL via `core.store`; every packet carries
  `source_url` / `captured_at` / `creator_handle`; URL-less items skipped.
- `pipeline.py` — tasks 1–10 wired: breaker gate -> pacing -> fetch ->
  classify -> ceiling (login wall drops surface + queues bookmark) ->
  change detect -> ingest.
- `tests/` — `conftest.py` (sys.path + `MITTIFIED_DATA` tmp isolation,
  `FakeClock`/`RecordingSleeper`), 9 test files, 2 recorded fixtures
  (`sample_feed.xml`, `sample_atom.xml` — fictional `example.invalid`
  content only).
- `README.md`, `REPORT.md` (this file).

Only core edits (allowed by the brief): created empty
`src/mittified_monitor/__init__.py` and `core/__init__.py` so the package
imports. No other core file touched.

## What is real vs stubbed

- REAL: RSS/Atom/JSON parsing, pacing floor + jitter math, change
  detection, breaker state machine + persistence, registry containment,
  bookmark queue, packet capture to JSONL, and the full pipeline with
  injected transports — all exercised by tests.
- REAL but untested live: the default `urllib` transport (no test calls it;
  tests inject fake transports per the no-real-network rule). It is plain
  stdlib, no cookies, no auth.
- STUBBED / OUT OF SLICE: the actual per-platform collectors (registry
  takes injected callables; concrete YouTube/IG/X/FB/TikTok/news collectors
  are s02's bounded sweep), the native Windows Task Scheduler wiring for
  task 5 (s10 packaging), and the Playwright read-only browser session
  (contract-level; this slice validates/isolates its storage state but does
  not launch a browser).

## Import note (deviation from the brief's shorthand)

The brief said "import shared models from core". In this tree `core/` is
nested at `src/mittified_monitor/core/`, so imports are
`mittified_monitor.core.models` / `mittified_monitor.core.store` with `src/`
on `sys.path` (as conftest does). No behaviour difference.

## SOP items that cannot be built as written

- **Task 5 (native OS schedules):** only the flat-file half is built here.
  The Windows Task Scheduler XML/scheduling itself is s10's packaging
  slice; nothing in this slice schedules anything.
- **Task 1 ("read-only browser sessions"):** this slice builds the
  public-feed/RSS path fully and the session-isolation/validation half.
  A live read-only browser session (Playwright `storage_state.json`) is
  not launched here — no browser automation runs in this slice, and no
  test depends on one.
- **Task 3 ("isolate from Zubair's real … logins"):** enforced
  structurally (profile-dir guard + auth-cookie denylist), but it cannot
  be *proven* against his real machine from this workspace — the real
  profile paths cited in the SOP (`E:/Daily/...`) are not present here.
  The guard is written against the standard Windows browser profile
  locations instead.
- Nothing else in tasks 1–10 is unbuildable: all ten are implemented and
  covered by the 76 tests above.
