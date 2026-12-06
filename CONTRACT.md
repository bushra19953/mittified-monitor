# Mittified Monitor — Windows App Build Contract

Target: **Windows 10/11 desktop app** (Zubair's machine). Python 3.11+, tkinter
stdlib UI, flat JSONL files, native Windows Task Scheduler for sweeps, Playwright
`storage_state.json` for read-only browser sessions. No web backend, no paid
services, no cloud database.

Spec: `~/workspace/user/files/02a_social_monitoring_sop.md` — 100 tasks, 5 pillars.
Read it in full before writing code. The empirical corpus it cites (451 videos,
1,368 entities, 78 transcripts on `E:/Daily/Project-MzMongol/`) is NOT present in
this workspace: build loaders/structures that accept that corpus when present,
and use small fixtures as stand-ins. Never invent corpus data as real.

## Layout (ownership — do not write outside your slice)

- `src/mittified_monitor/core/` — PARENT-OWNED. Shared dataclasses + JSONL store.
  Read it, import from it, never edit it.
- `src/mittified_monitor/ui/` — Agent 9 only (triage screens).
- `slices/s01_foundation/` … `slices/s10_learning/` — one agent per slice, see below.
- `src/mittified_monitor/__main__.py` — PARENT-OWNED thin entry point.
- `data/` — runtime flat files + fixtures. Never commit real personal data here.
- `tests/` — parent smoke tests only; slice tests live inside each slice dir.

## Slice map (10 agents, 10 tasks each)

- s01_foundation — tasks 1–10 (Pillar 1: $0 feeds, account independence, asset
  isolation, ban-risk ceiling, flat files, surface independence, pacing, light
  change detection, circuit breaker, text-first ingestion)
- s02_sweep — tasks 11–20 (read-only cookies, mirror fallback, bounded sweep,
  snapshots, retention pruning, plain-text config, attribution tags, jittered
  cycles, dead-handle pruning, raw backup)
- s03_graph — tasks 21–30 (weighted graph + 30-day decay, no VIP whitelist,
  discovery from mentions/credits, 40% bandwidth reservation, breakout metric,
  MAD, 1st-hour acceleration, comment/share velocity, probation, graduation)
- s04_recruitment — tasks 31–40 (turnover health, recruitment, collision
  recruitment, 2nd-degree buds, cross-platform aliases, decay, downranking,
  surge ranking, flop cooldown, regional surfacing)
- s05_spillover — tasks 41–50 (unified feed, news/FIR pairing, TikTok
  triangulation, spillover detection, origin tracing, podcasts, escalation
  triggers, attention shifting, comment spike phrases, parasitic overlap)
- s06_comments — tasks 51–60 (proof-request grouping, evidence saving,
  deleted-post echoes, two-way friction, noise pruning, story merging,
  convergence lock, temperature tags, privacy boundaries, broad discovery)
- s07_gates — tasks 61–70 (event clustering, Roman-Urdu normalization, dedupe,
  earliest receipt, Khabri gap gate, corroboration gate, credibility ledger,
  skepticism weighting, single-clip filter, rumor quarantine)
- s08_scoring — tasks 71–80 (SNR scoring, phase transitions, hysteresis,
  TikTok noise penalty, friction reward, feud fingerprints, Launch Card,
  Gemini Web batching, clip prep, missing-evidence flags)
- s09_triage — tasks 81–90 (morning queue, two-tier triage, one-click
  Cover/Watch/Kill, autosave, lead cards, context packaging, feud context,
  inline previews, background preload, 48h expiry) + the tkinter triage UI in
  `src/mittified_monitor/ui/`
- s10_learning — tasks 91–100 (priority badges, ranked shortlist, decision
  learning loop, performance feedback, lead_minutes/win-loss, gap mining,
  miss-audit, threshold recalibration, judgment-only UX, benchmark
  verification) + Windows packaging (PyInstaller spec + Task Scheduler XML)

## Shared schemas (`core/models.py`)

`AssetPacket`, `Lead`, `GraphNode`, `GraphEdge`, `Cluster`, `LaunchCard`,
`TriageDecision`. Every packet carries `source_url`, `captured_at`,
`creator_handle`. Every store is append-only JSONL via `core.store`.
If your slice needs a field the core models lack, add it ONLY to your own
slice-local dataclass and note it in your report — do not edit core.

## Hard rules (non-negotiable, from the SOP + standing rules)

- $0 forever: public feeds, RSS, official embeds, public search. No paid API
  key, no paid proxy, no paid scheduler, no paid database.
- Public data only. NEVER automate scraping of private DMs, WhatsApp chats,
  or closed groups (task 59). Human-forwarded tips are manual inputs only.
- No login-wall bypass, no anti-detect, no fake accounts, no credential use.
  If a surface demands login/proxy/payment, drop it and fall back to public
  mirrors or the manual bookmark queue (tasks 2, 4, 12).
- Isolate automated sessions from Zubair's real YouTube/AdSense/Meta/Google
  logins (task 3). Read-only cookies during passive sweeps (task 11).
- Pacing: >= 2s per host, jittered 1–2h cycles (20–30 min on active spikes,
  24h backoff on stale handles). Circuit breaker pauses a platform on the
  first 429 / captcha / blank response — never retry into a flag (task 9).
- Gemini Web does the smart reading, and it is HUMAN-side: build the <= 5-item
  batch export for it. Never call any paid AI API from code.
- Tests use fixtures only. No real handles, phones, or personal data in tests
  or fixtures. Network calls to real platforms are FORBIDDEN in tests — use
  recorded samples / fixtures.
- Windows paths only. Data dir is configurable (`MITTIFIED_DATA` env or
  `%LOCALAPPDATA%/MittifiedMonitor` default); never hardcode `E:/...`.
- Every gate that blocks a lead must name its refusal reason in code
  (`blocked_reason`), and every entry point must enforce it — no silent
  bypass, no computed-but-unread gate result.

## Deliverable per agent

Working Python modules in your slice dir + pytest tests (run them, report the
count) + a short report: files written, tests green, what is real vs stubbed,
and any SOP item that cannot be built as written + why. No commit/push (no
repo here). Nothing is sent, published, or posted by this build.
