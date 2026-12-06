# s01_foundation — Pillar 1 foundations (SOP tasks 1–10)

Windows app slice: $0 public-feed collection, session isolation, ban-risk
ceiling, surface independence, pacing, lightweight change detection,
circuit breaker, text-first ingestion.

## Run tests

```powershell
cd slices\s01_foundation
py -m venv .venv
.venv\Scripts\pip install pytest
.venv\Scripts\python -m pytest tests\ -q
```

Linux check (same tree): `.venv/bin/python -m pytest tests/ -q`

Tests use recorded fixtures only — no real platform is ever contacted.

## Modules

| Module | Tasks | What it does |
|---|---|---|
| `feeds.py` | 1 | $0 RSS/Atom/JSON-Feed client (stdlib `urllib`); refuses credentials, non-http(s), API keys |
| `sessions.py` | 2, 3 | Isolated automation profile dir; refuses real browser profiles and real-login cookies; unauthenticated fallback plans |
| `ban_risk.py` | 4 | Hard ban-risk ceiling; drops login-wall / paid-proxy / paid-tool / captcha surfaces; manual bookmark queue (JSONL) |
| `registry.py` | 6 | Surface registry; one surface failing never stalls the rest; pause/drop/resume persisted as flat JSON |
| `pacing.py` | 7 | >= 2s per-host floor + jitter; jittered 1–2h cycles, 20–30 min spike, 24h stale backoff |
| `change_detection.py` | 8 | GUID / publish-timestamp / reply-count deltas only; flat JSON seen-state |
| `circuit_breaker.py` | 9 | Trips on first 429 / captcha / blank; no retry while open; one probe after cooldown; state persisted |
| `ingest.py` | 5, 10 | Text-first `AssetPacket` capture into flat JSONL via `core.store`; attribution on every packet |
| `pipeline.py` | 1–10 | One bounded pass wiring breaker -> pacing -> fetch -> classify -> ceiling -> detect -> ingest |

## Notes

- Core imports use the full package path (`mittified_monitor.core...`)
  because `core/` is nested under `src/mittified_monitor/`; `src/` must be
  on `sys.path` (conftest does this).
- `src/mittified_monitor/__init__.py` and `core/__init__.py` were empty
  files created by this slice (the only core edits allowed) so the
  package imports.
- `.venv/` is a local pytest environment, not part of the deliverable.
