# Pillar 1 Verification — SOP Tasks 1–20 (Mittified Monitor)

**Date:** 2026-12-06 · **Verifier:** independent probe run (read-only; no source changed)
**Spec:** `~/workspace/user/files/02a_social_monitoring_sop.md` (tasks 1–20)
**Code:** `~/workspace/mittified_monitor/` — `slices/s01_foundation` (tasks 1–10),
`slices/s02_sweep` (tasks 11–20)

## Method

For every task: (1) exact SOP requirement quoted; (2) implementing code cited
file:line; (3) proven by running the slice's pytest suite **plus** a live probe
script against the real modules (fixtures only, zero network calls, no real
handles/phones). Two probe scripts were run with the project venv:

- `/tmp/p1_probe.py` — 69 checks, 67 passed. The 2 failures were **my probe's
  own wrong expectations** about the fixture (assumed 4 packets per adapter;
  the fixture has 4 packets total across surfaces), not code bugs.
- `/tmp/p1_probe2.py` — corrected follow-ups for those 2 checks; **all passed**.

## Test suites (each in its own process, never combined)

| Suite | Command | Result |
|---|---|---|
| s01_foundation | `.venv/bin/python -m pytest slices/s01_foundation -q` | **76 passed** |
| s02_sweep | `.venv/bin/python -m pytest slices/s02_sweep -q` | **61 passed** |

## Verdict counts

- **TICK: 12** (1, 3, 4, 6, 7, 8, 9, 10, 12, 14, 16, 17)
- **PARTIAL: 8** (2, 5, 11, 13, 15, 18, 19, 20)
- **FAIL: 0**
- **NOT-PROVABLE-HERE: 0**

## Per-task table

| # | SOP requirement (verbatim, trimmed) | Verdict | Evidence — code + command run + result |
|---|---|---|---|
| 1 | "Run every collector on $0 public feeds, RSS endpoints, or read-only browser sessions so no subscription fee or paid API key ever gates daily monitoring." | **TICK** | `s01_foundation/feeds.py:55-78` — `validate_feed_config` refuses non-http(s), embedded credentials; `validate_no_api_key` refuses `api_key/token/auth/secret/password` keys. `feeds.py:188-215` — `PublicFeedClient` uses stdlib `urllib` only. Probe: fixture RSS parsed (3 items, status 200); credential URL, `api_key` config, `ftp://` URL all refused with `FeedRefusedError`. Tests: `test_feeds.py` (10 tests). Caveat (not a fail): shipped `[mirrors]` defaults are all empty, so a fresh install collects nothing until Zubair configures feed URLs. |
| 2 | "Never tie monitoring survival to one personal account; fall back to unauthenticated public surfaces (RSS, official embeds, public search) whenever a session expires." | **PARTIAL** | `s01_foundation/sessions.py:112-126` — `fallback_plan` returns unauthenticated modes for all 6 surfaces (youtube→rss, instagram→embed, news→rss, x→public_search, facebook→public_search, tiktok→mirror); `sessions.py:162-166` — `IsolatedSession.expired_fallback` returns the plan. Probe: all 6 plans verified login-free. **Gap:** `grep` proves `fallback_plan` is called only from `expired_fallback`, and `expired_fallback` is called only by its own test (`test_sessions.py:95`). No sweep/pipeline code ever invokes either on session expiry — the fallback exists but is unwired, so an expired session does not actually trigger it in production. |
| 3 | "Isolate all automated sessions from Zubair's real YouTube channel, AdSense, and personal Meta or Google logins so no restriction can touch core assets." | **TICK** | `s01_foundation/sessions.py:23-47` — real-profile path markers (Chrome/Edge/Firefox/Brave/Opera user-data dirs), protected domains (youtube/google/adsense/facebook/instagram/meta), auth cookie names (SID/c_user/xs/sessionid/…). `:58-67` `guard_real_profile_path` raises; `:76-108` `validate_storage_state` refuses real-login cookies/localStorage; `:155-160` `save()` enforces both. Probe: real Chrome profile path refused; `SID` cookie for `.youtube.com` refused; `save()` with real-login state refused; isolated dir is `<data>/sessions/isolated`. Tests: `test_sessions.py` (13). Note: proving it against Zubair's actual live logins still needs his machine — the guard mechanism itself is fully proven here. |
| 4 | "Enforce a hard ban-risk ceiling: if a site demands login-wall bypasses, paid proxies, or paid tools, drop scraping there and switch to human-assisted bookmarking or cross-platform mirrors." | **TICK** | `s01_foundation/ban_risk.py:28-48` `classify_demand`; `:58-88` `BanRiskCeiling.evaluate`/`drop_surface` — every non-OK demand returns `allowed=False` with a named `blocked_reason`, fallback `manual_bookmark_queue` (or `cross_platform_mirror` for captcha). Probe: login-wall → dropped + reason; paid-proxy → dropped; `drop_surface` enqueued 1 bookmark (`pending()==1`). Pipeline wires it: `pipeline.py` drops the surface + queues a bookmark on `login_wall`. Tests: `test_ban_risk.py` (12), `test_pipeline.py` (4). |
| 5 | "Keep daily storage in plain flat files and native OS schedules instead of paid cloud databases or paid schedulers so operating cost stays $0 forever." | **PARTIAL** | Flat-file half **proven**: `core/store.py` `JsonlStore` round-trips (`probe_packets.jsonl` on disk); snapshots are flat JSON; config is plain INI. Schedule half **present but unexecuted**: `MittifiedMonitor-Sweeps.xml` exists, calls `MittifiedMonitor.exe --sweep` with `RandomDelay PT30M` + hourly repetition 16h; `__main__.py --sweep` entry point exists (parent previously smoke-proved the fixture pass). **Gap:** the `schtasks /create` import and the first scheduled run have never executed anywhere — that needs a Windows machine. |
| 6 | "Require surface independence so a layout break or block on one platform never stalls leads from the remaining surfaces." | **TICK** | `s01_foundation/registry.py:94-137` `run_all` — per-surface try/except, failures recorded, others continue. `s02_sweep/sweep.py:127+` `SweepRunner.run` — same per-adapter containment. Probe: registry with one raising collector + one good → good still `ok=True` with its items; sweep with a raising X adapter → youtube + news still `ok`, X `failed`. Tests: `test_registry.py` (5), `test_sweep.py` (6). |
| 7 | "Match natural human browsing speed by capping request bursts and randomizing check intervals well below normal phone-scrolling pace." | **TICK** | `s01_foundation/pacing.py:18-70` — `Pacer` refuses `min_interval_s < 2.0` with `ValueError`; `wait()` enforces the ≥2s per-host gap; `next_interval_s` adds uniform jitter; `cycle_delay_s` 1–2h, `spike_delay_s` 20–30 min, `stale_delay_s` 24h. Probe: sub-2s floor refused; fake-clock wait slept exactly the 1.5s remainder of the 2s floor; 200 samples: cycles in [3601s, 7175s], spikes in [1202s, 1794s], stale exactly 86400s. Tests: `test_pacing.py` (7). |
| 8 | "Prefer lightweight change detection (upload timestamps, RSS diffs, public reply counts) over heavy full-page scraping to stay invisible to anti-bot systems." | **TICK** | `s01_foundation/change_detection.py:51-76` `detect` returns only new GUIDs, newer timestamps, or grown reply counts; state is one flat JSON file; corrupt state restarts empty. No full-page fetch anywhere in the path. Probe: first sight returns both items; repeat sight returns `[]`; reply-count growth and newer timestamp each return the item. Tests: `test_change_detection.py` (7). |
| 9 | "Trigger an automatic circuit breaker that pauses collection on a platform at the first rate-limit warning, captcha, or blank response instead of retrying into an IP flag." | **TICK** | `s01_foundation/circuit_breaker.py:28-56` `classify_response` (429 / `retry-after` / `x-ratelimit-remaining: 0` → `rate_limited`; captcha markers → `captcha`; empty 200 → `blank`); `:59` `TRIP_CLASSES = (rate_limited, captcha, blank)`; `:121-153` `record` trips on first hit, `allow()` is False while open, one probe after cooldown, second failure re-trips; state persisted as flat JSON. Probe: all three classifications verified; first 429 → `open`, `allow()==False`; after cooldown → single `half_open` probe; second 429 → re-tripped. `login_wall` correctly does NOT trip the breaker (the ceiling handles it). Tests: `test_circuit_breaker.py` (14). |
| 10 | "Keep daily ingestion text-first and lightweight so checks finish cleanly on modest hardware with zero proxy bills or quota anxiety." | **TICK** | `s01_foundation/ingest.py:18` `MAX_TEXT_CHARS = 4000`; `:27-73` `ingest_items` keeps text + reply count only, no media downloads, URL-less items skipped. Probe: 5000-char item stored as exactly 4000 chars; packet carries `source_url/captured_at/creator_handle`, `metrics == {}`; URL-less item skipped. Tests: `test_ingest.py` (4). |
| 11 | "Keep local browser cookies isolated and strictly read-only during passive sweeps to avoid shadowbans or account locks on Instagram, X, and Facebook." | **PARTIAL** | The jar itself is **genuinely read-only and proven**: `s02_sweep/cookies.py:63-97` `load_storage_state` accepts only Playwright `storage_state.json` (non-JSON cookie stores refused); `:99-128` `ReadOnlyCookieJar` exposes no write method (`save/set_cookie/add_cookie/delete` all absent), `verify_unchanged()` re-hashes the source file. Probe: fixture jar loads 2 cookies; header only for matching URL; fingerprint True, then False after the file is mutated. **Gap:** no production code path consumes the jar — `RssAdapter` uses cookie-less `urllib`, and no Playwright session is launched anywhere in s01/s02. The read-only mechanism is proven; the "during passive sweeps" half is not realized end-to-end. |
| 12 | "Fall back cleanly to public mirrors or a manual bookmark queue whenever a free tier hits a temporary rate cap, without halting the rest of the sweep." | **TICK** | `s02_sweep/fallback.py:42-67` `FallbackResolver.resolve`: rate-cap/captcha/blank/layout-break → configured mirror, else bookmark; `login_wall` → bookmark **even when a mirror is configured** (never bypassed); unknown signal → drop, no retry. Probe: all four branches verified, including login-wall-with-mirror → `bookmark`, not `mirror`. Bookmark queue is append-only JSONL. Tests: `test_fallback.py` (7). Note: shipped `[mirrors]` are empty, so in practice every rate-cap fallback lands in the bookmark queue until Zubair configures mirrors — that is the documented designed behaviour. |
| 13 | "Finish the daily sweep across YouTube, Instagram, News/TV, X, Facebook, and TikTok in one bounded pass with zero constant babysitting." | **PARTIAL** | The runner is **proven**: `s02_sweep/sweep.py:41` six surfaces; `:127+` one bounded pass with `max_items_per_surface` / `max_items_total` / wall-clock budget, per-surface containment, unattributed packets diverted to `blocked.jsonl`. Probe: six fixture adapters → all `ok` in one pass (3 accepted + 1 blocked unattributed); total budget cap honoured (5 max → 3). **Gaps:** (a) **Duplicate bug (proven):** an identical second pass re-appends the same packets — `packets.jsonl` rows went 1 → 2 with no dedup or change filter in `SweepRunner.run` (the `ChangeDetector` from task 8 exists only in s01's `pipeline.run_surface_once`, which the runner never calls). Every daily pass therefore grows the store with duplicates. (b) No live adapters exist for Instagram/X/Facebook/TikTok — only `RssAdapter` (YouTube/News RSS) and fixture replay, so a real six-surface sweep cannot run today. (c) The scheduled run on Windows is unproven (see task 5). |
| 14 | "Capture a lightweight local snapshot of volatile posts, captions, and counts at discovery so deleted tweets or edited Reels never erase context." | **TICK** | `s02_sweep/snapshots.py:30-41` `SnapshotStore.capture` is write-once: existing file is never overwritten; snapshot holds full packet (text, metrics/counts) + `snapshot_at`. Probe: captured `ORIGINAL TEXT` (replies 3); re-capture with edited text (replies 99) returned the same path and the file still held the original. Tests: `test_snapshots.py` (3). |
| 15 | "Auto-prune raw clip caches from rejected or published stories on a fixed retention window so local disk space never fills up." | **PARTIAL** | The prune function is **proven correct**: `s02_sweep/retention.py:31+` `prune_clip_cache` deletes only `kind=cache` + status rejected/published + older than the window; `raw_backup` entries, active stories, and unclassified files are never touched; missing manifest is a no-op. Probe: old rejected + old published deleted; old raw backup, old active, unclassified, and new rejected all kept. **Gap:** nothing ever calls it — `grep` across `slices/` + `src/` (excluding tests) finds only the `__init__.py` export. No sweep hook, no scheduled invocation, so disk will in fact fill up until someone calls it by hand. |
| 16 | "Keep source rules, scoring weights, and watchlist thresholds in plain text files that Zubair can inspect, override, or reset in under two minutes." | **TICK** | `s02_sweep/config.py:87-112` — one INI file (`config.ini`): `load_config` creates it from shipped defaults, `save_config` persists edits, `reset_config` restores defaults, `validate_config` reports problems (empty list on defaults; enforces numeric minima and min ≤ max windows). Probe: file created from defaults; override `max_items_per_surface=7` persisted across reload; reset restored the default; defaults validate clean. Tests: `test_config.py` (8). |
| 17 | "Tag every captured asset packet with its exact source URL, capture timestamp, and original creator handle so attribution never slips downstream." | **TICK** | `s02_sweep/attribution.py:33-56` `tag_packet` auto-fills a missing timestamp and sets `blocked_reason="missing_attribution: …"` on any missing/invalid field instead of dropping silently; `require_attribution` raises at strict entry points. `sweep.py` refuses blocked packets into `blocked.jsonl`. Probe: missing URL+handle → `missing_attribution: source_url empty; creator_handle empty`; complete packet passes with timestamp filled; corrected follow-up probe: X pass → 1 accepted (`pkt-gamma-001`), 1 blocked (`pkt-noattr-001`, reason `missing_attribution: source_url empty; creator_handle empty`), blocked packet absent from `packets.jsonl`. Tests: `test_attribution.py` (6), `test_sweep.py` (6). |
| 18 | "Poll on jittered 1–2 hour delta cycles (20–30 min on active spikes, 24h backoff on stale handles), passing only changed anomalies to Gemini Web so quotas and IPs stay safe." | **PARTIAL** | The cadence half is **proven**: `s02_sweep/schedule.py:62-90` `CycleScheduler.next_delay` — normal jitter 60–120 min, spike 20–30 min, ≥2 zero cycles → exactly 24h; `record_outcome` accumulates zero cycles and resets on activity. Probe: 100 samples normal [60.8, 119.9] min, spike [20.0, 29.9] min, stale exactly 24h. **Gap — "only changed anomalies" is false on the sweep path:** `SweepRunner.run` has no `ChangeDetector` and no dedup; corrected probe proved an identical second pass re-appends the same packet (`packets.jsonl` 1 → 2 rows). The change filter exists only in s01's `pipeline.run_surface_once`, which the runner never calls. The ≤5-item Gemini Web batching itself is s08's slice, out of this range. |
| 19 | "Prune dead or parked handles automatically after three consecutive cycles of zero activity and zero inbound mentions to keep runtime flat." | **PARTIAL** | The rule is **proven exactly**: `s02_sweep/handle_pruning.py:28-56` `HandlePruner.evaluate` returns `prune` only at ≥3 zero cycles **and** 0 mentions; `prune()` splits the roster and logs each pruned handle to append-only `cold_handles.jsonl`. Probe: (3, 0) → prune; (2, 0) → keep; (3, 5 mentions) → keep; prune split 1 kept / 1 pruned with cold-log entry. **Gap:** nothing ever calls it — `grep` across `slices/` + `src/` (excluding tests) finds only the `__init__.py` export. The scheduler tracks `consecutive_zero_cycles`, but no code path feeds states into the pruner, so dead handles are never actually removed in production. |
| 20 | "Preserve an untouched raw backup of every kept evidence clip alongside any trimmed working copy for fast fact checks." | **PARTIAL** | The store is **proven**: `s02_sweep/raw_backup.py:35-67` `RawBackupStore.store` is write-once (second store raises `FileExistsError`), sha256 manifest, `verify()` re-hashes. Probe: store + verify True + `read()` returns original bytes; second store raises; tampered bytes on disk → `verify()` False. **Gap:** nothing ever calls it — `grep` across `slices/` + `src/` (excluding tests) finds only the `__init__.py` export. The sweep runner stores snapshots, not raw backups, and no clip-capture path stores raw bytes, so no evidence clip actually gets a raw backup today. |

## Every PARTIAL — exact gaps

1. **Task 2 — fallback unwired.** `fallback_plan` / `expired_fallback`
   (`s01_foundation/sessions.py:119-126,162-166`) exist and are correct, but
   the only caller of `expired_fallback` is its own test
   (`tests/test_sessions.py:95`). No sweep, pipeline, or scheduler code calls
   either function when a session expires. To prove fixed: a session-expiry
   event in the sweep path must invoke `expired_fallback` and the sweep must
   continue on the returned public surface.
2. **Task 5 — schedule never executed.** `MittifiedMonitor-Sweeps.xml` is
   present and correct (`--sweep`, `RandomDelay PT30M`, hourly repetition),
   but `schtasks /create` has never run and no scheduled sweep has ever fired.
   Needs a Windows machine.
3. **Task 11 — read-only jar has no consumer.** `ReadOnlyCookieJar`
   (`s02_sweep/cookies.py:99-128`) is genuinely read-only (proven), but no
   fetch path uses it: `RssAdapter` is cookie-less `urllib`, and no Playwright
   session is launched in s01/s02. To prove fixed: a passive sweep must
   actually run through the jar (or the task must be re-scoped to RSS-only).
4. **Task 13 — duplicate bug + missing live adapters + unproven schedule.**
   (a) **BUG, reproduced:** two identical `SweepRunner` passes over the same
   fixture appended the same packet twice (`packets.jsonl` rows 1 → 2).
   Command: `.venv/bin/python /tmp/p1_probe2.py` → `T13 duplicate probe:
   rows after pass1=1, after pass2=2`. Cause: `SweepRunner.run`
   (`s02_sweep/sweep.py:127+`) has no `ChangeDetector` and no
   packet-id dedup. (b) No live adapters for Instagram/X/Facebook/TikTok —
   only `RssAdapter` and `RecordedSampleAdapter`. (c) Scheduled execution
   unproven on Windows (see task 5).
5. **Task 15 — prune never invoked.** `prune_clip_cache`
   (`s02_sweep/retention.py:31+`) is correct (proven) but has zero callers
   outside tests. No sweep hook, no scheduled job. Disk will fill until
   someone invokes it.
6. **Task 18 — "only changed anomalies" false on the sweep path.** Same
   duplicate evidence as task 13: the runner re-appends unchanged packets.
   The `ChangeDetector` (task 8) is wired only into s01's
   `pipeline.run_surface_once`, which `SweepRunner` never calls. Fix is to
   run adapter output through change detection/dedup inside `SweepRunner.run`
   (or route the sweep through the pipeline).
7. **Task 19 — pruner never invoked.** `HandlePruner`
   (`s02_sweep/handle_pruning.py:28-56`) is correct (proven) but has zero
   callers outside tests. Dead handles are never removed in production.
8. **Task 20 — raw backup never stored.** `RawBackupStore`
   (`s02_sweep/raw_backup.py:35-67`) is correct (proven) but has zero callers
   outside tests. No evidence clip gets a raw backup today.

## Notes (not verdicts)

- `[mirrors]` in the shipped `config.ini` defaults are all empty. That is the
  documented designed behaviour ("empty means fall back to the bookmark
  queue"), but it means a fresh install collects nothing from Instagram / X /
  Facebook / TikTok until Zubair configures mirrors (tasks 1, 12, 13).
- The single most consequential finding is the task 13/18 duplicate bug: it
  is the only defect found that corrupts stored data (duplicate rows in
  `packets.jsonl` on every repeat pass) and it directly contradicts the SOP's
  engine split ("Python handles … deduplication").
- No FAIL verdicts: every task has a real, tested implementation for its core
  mechanism. All 8 PARTIALs are wiring/integration gaps (uninvoked functions,
  missing live adapters, unexecuted Windows schedule), not missing code.
