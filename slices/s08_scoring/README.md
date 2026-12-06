# Slice s08_scoring — SOP tasks 71–80

Pillar 4 continued: signal-to-noise scoring + 1D clip readiness for the
Mittified Monitor Windows app. Pure Python, no network, no paid APIs.

## Task map

| Task | Module | What it does |
| --- | --- | --- |
| 71 | `scoring.py` | SNR = verifiable primary receipts ÷ speculative rumor volume; writes `Lead.score` / `Lead.signal_to_noise` |
| 72 | `phases.py` | Forward-only phase detection: claim → response → counter-receipt → institutional; stamps `Cluster.phase` |
| 73 | `hysteresis.py` | Alert trigger/clear thresholds (high bar to fire, lower bar to clear); persistable state |
| 74 | `scoring.py` | Isolated single-source TikTok noise ×0.5 unless another platform corroborates with real evidence (a rumor repost on a second platform does NOT lift the penalty; a TikTok packet self-marking evidence=corroboration does not either) |
| 75 | `scoring.py` | Two-sided friction + curiosity-gap bonus; recycled PR stunt with zero new receipts ×0.4 |
| 76 | `feuds.py` | Feud fingerprint (entity pair + 7-day window); names canonicalised through s07 `normalize_entity`, so handle/display variants are one feud and a handle-style reply reopens a display-style feud; muted until genuinely new proof or a direct reply |
| 77 | `launch_card.py` | Validated core `LaunchCard`: 1 hook line, ≤3 timestamped <5s exhibits, gap angle, verbatim text |
| 78 | `gemini_batch.py` | ≤5-item Gemini Web batch export (JSON + paste-ready Markdown); human-side only, zero OCR, zero APIs |
| 78 | `gemini_export.py` | **BLOCKER 5 — delta exporter (export-only, never a gate)**: admitted delta survivors → ≤5-item `story` batches + one 1D Launch Card (JSON + MD) per story under `<out>/batches/` + `<out>/cards/`; Khabri 2.0 top-50 YouTube comments ranked by likes with unanswered proof/clip gaps; watermark `export_state.json` in the output dir (never the store) so re-runs export only the new delta; store-only rule — missing exhibits / timestamps / comments are named under `missing`, never invented |
| 79 | `clip_prep.py` | Silence auto-detected with ffmpeg `silencedetect` (`auto_plan_trim` feeds detection into the trim); clutter labels still human/Gemini input; ffmpeg trim when installed, else exact command file; original never touched (sha256 checked) |
| 80 | `evidence.py` | Explicit `[MISSING_EVIDENCE]` flags on the lead; nothing is ever guessed |
| 25–27 | `velocity.py` | FIX 4c: first-window arrival-rate velocity measured from the packets (packets/hour in the 1st hour after the story's earliest published date) against the corpus median+MAD baseline → `(velocity_ratio, velocity_z)` fed to `derive_early_signals`, so the `_velocity_bonus` gates finally evaluate on real values; view-delta velocity is a clean optional input (`view_series_by_lead`) that supersedes the arrival proxy when a measurable series exists — no series exists yet (headless-learning worker builds it), so arrival rate alone drives the bonus today |
| — | `scoring.py:run_scoring_stage` | **Stage 4 runner**: scores every non-quarantined lead from `leads.jsonl`/`packets.jsonl` (+ `clusters.jsonl` linkage, entity-overlap fallback), appends scored rows, exports ≤5-item Gemini Web batches for leads needing human reading under `<base>/gemini_batches/` |

## Stage-4 linkage rule

Core `Lead` carries no packet list, so the runner derives it — never
invents it: (1) a `clusters.jsonl` cluster whose `cluster_id` equals the
lead's `lead_id` (one lead per admitted cluster, the gates-stage
convention); (2) fallback, packets whose `metrics["entities"]` or
`creator_handle` matches a lead entity (case-insensitive). A lead with
no cluster and no matching packet scores with an empty packet set and
is flagged for human reading. A lead needs human reading when it has
no packets, carries `[MISSING_EVIDENCE]` flags, or its SNR is in the
"poor" band (< 0.5). Re-runs are safe: scoring is deterministic from
the packets, so re-scored rows carry identical scores and the flags
are deduped.

## Tunable weights (module constants in `scoring.py`)

`TIKTOK_SINGLE_SOURCE_FACTOR = 0.5`, `PR_STUNT_FACTOR = 0.4`,
`FRICTION_PER_EXTRA_SIDE = 0.25` (cap 0.5), `CURIOSITY_BONUS_CAP = 0.5`,
`SCORE_MAX = 10.0`. Feud window is 7 days (`feuds.py`).

## Real vs stubbed

- REAL: SNR arithmetic, phase detection, hysteresis, feud fingerprints +
  registry (JSONL-backed), Launch Card validation, batch export, clip
  trim planning + ffmpeg execution when ffmpeg is installed.
- HUMAN-SIDE BY DESIGN (not stubs): Gemini Web reading (task 78) — the
  operator pastes the exported batch into Gemini Web; semantic judgements
  ("is this reply a real rebuttal?", "is this a PR stunt?") arrive as
  `FrictionSignals` / `metrics["evidence"]` inputs, never from code.
- PLANNED-ONLY PATH: `clip_prep.apply_plan` returns `status="planned"` with
  an exact ffmpeg command file when ffmpeg is absent, instead of faking
  an output file.

## Tests

Run from the repo root with the slice venv (or any Python 3.11+ with
pytest>=8): `python -m pytest slices/s08_scoring/ -q`.
Tests use fictional handles only (`creator_alpha`, …) and fixtures — no
network, no real platform calls, no real personal data.

## Notes / items that cannot be built exactly as written

- Task 78's "1D transcription … run in free Gemini Web" is human-side by
  design: no code can invoke Gemini Web. The slice exports the batch; the
  operator runs it. This is the SOP's own engine split, not a gap.
- Task 77's exhibit timestamps are candidate <5s windows starting at 0s;
  exact cut points need a human (or clip-prep) pass — `pick_exhibits`
  says so in its docstring. The BLOCKER 5 exporter (`gemini_export.py`)
  deliberately does NOT use `pick_exhibits` / `build_launch_card`: those
  require numeric trim points and the store carries none, so the exporter
  writes `"timestamp": "missing"` on every exhibit instead of inventing
  0.0–4.5s windows. A card whose story has no clip/reel packet has an
  empty exhibits list and says so under `missing`.
- Task 72's phase detection is rule-based (packet order + creator +
  evidence flags + institutional markers). It cannot semantically judge
  whether a reply is a genuine rebuttal; that judgement is Gemini Web's.
- Task 74's "corroboration" counts a news-platform packet as corroborating
  evidence; a news post that merely repeats the TikTok claim without
  independent reporting would over-credit. Distinguishing that is a
  Gemini Web judgement, flagged here as a known limit.
- Task 79's silence detection is automatic (ffmpeg `silencedetect` via
  `auto_plan_trim`); CLUTTER detection is not — end-cards, overlays and
  dead intros are still labelled by a human or Gemini Web and passed to
  `plan_trim` as `ClipSegment`s. The detector finds silence, not clutter.
- Task 62 (s07) now transliterates Urdu-script and Devanagari tokens to
  Roman before the variant fold (word map for the known vocabulary +
  character maps as fallback); the char maps are approximate for words
  outside the known vocabulary — see `normalize.py`.
- Early-trend layer (2026-12-06): `score_story(..., early=EarlySignals)`
  adds capped correlation / velocity / phase bonuses and muted-feud ×0.25
  + credibility-ledger multipliers; without `early` the score is
  bit-for-bit the old arithmetic (regression-tested). Friction signals
  have NO automated supplier yet — every live story scores with zero
  friction, and no human read may fill them (no-human-side rule); the
  unblock is an automated comments pipe (yt-dlp). The Gemini Web batch
  export (task 78) is a pre-existing human-side component this layer
  does not use or depend on.
