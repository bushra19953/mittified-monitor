# s09_triage — Zero-Friction ADHD Triage (SOP tasks 81–90)

Morning queue, two quiet tiers, one-click Cover/Watch/Kill with
autosave, 3-line lead cards, context packaging, feud context, inline
previews, background preload, 48h expiry — plus the tkinter triage UI
in `src/mittified_monitor/ui/shell.py` (`run()`).

## Run

```bat
REM Windows, from the project root:
python -m pytest slices\s09_triage -q
python -m mittified_monitor        REM from src\
```

On this Linux dev box pytest needed an explicit path because user
site-packages is disabled in the system Python:

```sh
PYTHONPATH=$HOME/.local/lib/python3.12/site-packages python3 -m pytest slices/s09_triage -q
PYTHONPATH=$HOME/.local/lib/python3.12/site-packages xvfb-run -a python3 -m pytest slices/s09_triage -q  # incl. UI tests
```

UI tests skip cleanly without a display (8 tests); under Xvfb all 51
pass.

## Modules

| File | Tasks | What it does |
|---|---|---|
| `queue.py` | 81, 82 | Pre-sorted morning queue; fixed shortlist sized to the 3-min budget; Breakout Flash (≥3x velocity, ≤2h, ≥2 surfaces, max 1/day, persisted per-day state). Reads `leads.jsonl`, `velocity.jsonl` (s03 feed), `triage_state.json`. |
| `decisions.py` | 83, 84 | One-click Cover/Watch/Kill. Appends to `decisions.jsonl` (audit + s10 input) and rewrites `triage_state.json` atomically (temp file + `os.replace`) after every click. |
| `cards.py` | 85, 86 | 3-line reality check (who / receipt / why now), each line ≤140 chars, card ≤400 chars. Lead package: primary clip/post + top heated comments (by stored `heat`) + prior non-comment mentions. |
| `context.py` | 87 | Feud context from `clusters.jsonl` + prior coverage from covered leads; verdict new / escalation / recycled. |
| `previews.py` | 88, 89 | Inline previews built from LOCAL cached assets only (never a live fetch). Daemon-thread `Preloader` for the next lead. `open_preview_local` uses the OS media player, never a browser. |
| `expiry.py` | 90 | 48h-flat expiry, derived on every queue build: undecided + older than 48h + no overlapping packet in the window. Unknown age never expires. |
| `../ui/shell.py` | 81–90 | `TriageApp` + `run()`. Queue list (flash pinned), lead detail, Cover/Watch/Kill buttons, C/W/K + arrow keys, progress vs 3-min budget. |

## Design decisions (for the parent / other slices)

- **Decisions live in their own store.** `decide()` does NOT rewrite
  `leads.jsonl`: the pipeline owns lead status, and a later re-score
  appending a fresh Lead copy must never resurrect a decided lead.
  The queue excludes by `triage_state.json` (primary) and by terminal
  lead status (`covered`/`killed`/`quarantined`) as a backstop.
- **Latest lead wins.** `latest_leads()` dedupes `leads.jsonl` by id,
  last record wins (append-only store).
- **Flash needs the s03 velocity feed** (`velocity.jsonl`). No feed =
  no flash, never invented. Flash fires once per calendar day and the
  state is written at queue-build time.
- **Comment heat is read, not mined.** Ranking uses the `heat`
  metric on stored comment packets (s06's mining). Without it,
  comments fall back to most-recent-first.
- **Slice loading for the UI.** `ui/shell.py` finds `slices/s09_triage`
  by walking up from its own file to the project root. For the
  PyInstaller build (s10), either bundle `slices/s09_triage` or move
  these modules into `src/mittified_monitor/triage/` and drop the
  loader.
- **Config:** optional `triage_config.json` in the data dir
  (`shortlist_size`, `review_seconds_per_card`). Corrupt/missing
  config falls back to constants, never crashes triage.

## Real vs stubbed

- REAL: queue sorting/exclusions, flash detection + once-per-day
  persistence, decisions + atomic autosave, reality-check caps,
  packaging, feud/coverage verdicts, 48h expiry, background
  preloader, full tkinter UI incl. keyboard shortcuts.
- STUBBED / PARTIAL:
  - **Embedded video playback (task 88, partial).** tkinter stdlib
    has no video player. Stills (PNG/GIF) render inline; cached
    clips "play" via the OS default media player (`os.startfile` on
    Windows) — not a browser tab. True embedded playback would need
    a non-stdlib player (e.g. vlc.py), outside the stdlib-only
    contract.
  - **Velocity feed (task 82).** Flash logic is real but consumes
    s03's `velocity.jsonl`; until s03 lands, no flash can fire.
  - **Corpus history (tasks 86/87).** Prior mentions / feuds read
    local `packets.jsonl` / `clusters.jsonl` / covered leads. The
    1,368-entity corpus on `E:/` is not present here; loaders accept
    it when present and read empty as "no history", never invented.

## SOP items that cannot be built as written

- **Task 88, "playable previews" inline** — see above: no stdlib
  video widget exists. Implemented as inline stills + excerpts +
  OS-player playback of cached clips.
- **Task 82's flash, end-to-end** — the detection is built and
  tested, but it is only live once s03's velocity feed exists.
  Nothing in this slice fabricates velocity.
- **Task 81, "ready at a single click"** — the app opens straight
  into the queue (zero setup). The "single click" is launching the
  app; there is no extra button to press, which is the strictest
  reading of the item.

## Hard-rule compliance

No network calls anywhere in slice or UI code (verified by
construction: only `JsonlStore` file reads + local file checks).
Tests use fictional handles (`@fixture_creator_*`) and
`example.invalid` URLs only. No login-wall bypass, no anti-detect,
no proxies, no fake accounts, no private DMs/groups.
