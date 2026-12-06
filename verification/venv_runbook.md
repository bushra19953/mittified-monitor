# Mittified Monitor — venv runbook (target machine)

> **Run method: the project venv. No .exe.** Windows .exe packaging is
> skipped while stages 1A–1D are still evolving (second-brain decision
> 2026-12-06). Do not build or run a frozen exe; the PyInstaller spec
> (`mittified_monitor.spec`) and `launcher.py` stay in the repo unused.
>
> **Who this is for:** a non-technical operator on the target machine
> (Windows 10/11). Every command below was checked against the repo
> (`INSTALL.md`, `slices/s02_sweep/config.py`,
> `src/mittified_monitor/__main__.py`, both Task Scheduler XML files).
> Steps marked **[Windows-only — not verified from Linux]** could not be
> run from this machine; they are quoted exactly from the repo files.

Repo: <https://github.com/bushra19953/mittified-monitor> (branch `main`).

> **Decisions that change this runbook (Bushra, 2026-12-06 — after the
> first draft):**
>
> - **Q1 — queue evidence rule: `news_report` counts as evidence for
>   news-only leads.** Once the evidence-rule fix lands, the day-1
>   queue is expected to be 3 leads (FWICE 8.0, Ducky's Father GTA 6
>   7.0, DHA maid apology 1.5) instead of 89 unverified ones. Until
>   that fix is in, the queue stays empty — see step 6d.
> - **Q2 — IG/FB stories: a logged-in session is ALLOWED**, as an
>   isolated read-only `storage_state.json` on a dedicated account,
>   halting on captcha/429. The session file itself does **not** exist
>   yet: it needs a human one-time login, and who provides the
>   dedicated account is still open. There is no step in this runbook
>   that creates it — do not invent one. When the account and file are
>   ready, the runbook gains a step that points the app at the file;
>   until then, IG/FB stories stay uncollected and TikTok carries
>   stories.

---

## 0. What you need before you start

- A Windows 10 or 11 machine with internet access.
- About 30 minutes for the first setup, plus up to ~15 minutes for the
  first sweep (it fetches real public feeds).
- You will type commands into **Command Prompt** (`cmd`). Open it with
  `Win + R`, type `cmd`, press Enter.
- Nothing here needs a login, a password, a paid account, or a browser
  session — except the one pending IG/FB stories session (see the
  Decisions note above), which is not covered by any step below. If
  any other step asks you to log in anywhere, stop — that is not part
  of this setup.

---

## 1. Install Python 3.11+ **[Windows-only — not verified from Linux]**

1. Go to <https://www.python.org/downloads/> and install **Python 3.11
   or newer**.
2. On the installer, tick the box **"Add python.exe to PATH"** before
   you click Install. (If you miss it, Python will not be found later.)
3. Check it in Command Prompt:
   ```
   py --version
   ```
   It must print `Python 3.11` or newer (the project venv here runs
   Python 3.12.3). If `py` is not found, re-run the installer with the
   PATH box ticked.

## 2. Install Git **[Windows-only — not verified from Linux]**

1. Install **Git for Windows** from <https://git-scm.com/download/win>.
2. Check it in a fresh Command Prompt:
   ```
   git --version
   ```
   It must print a version number. If `git` is not found, re-open
   Command Prompt after installing.

## 3. Clone the project (never copy a venv)

In Command Prompt, from wherever you keep projects (for example
`C:\Users\<you>` — the folder shown when Command Prompt opens):

```
git clone https://github.com/bushra19953/mittified-monitor
cd mittified-monitor
```

This is the distribution step. **Never copy the `.venv` folder from
another machine** — it is machine-local (Linux-only, 221 MB, full of
absolute paths) and will not work on Windows. The venv is rebuilt from
scratch on this machine in step 4.

Check you are in the right folder: the command `dir` must show
`requirements.txt`, `INSTALL.md`, `src`, and `slices` in the list.

## 4. Create the venv and install dependencies

Run all three commands **from the project root** (the
`mittified-monitor` folder from step 3):

```
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
```

What this installs (from `requirements.txt`, verified): `pytest>=8`,
`yt-dlp>=2026.12.6`, `instaloader>=4.16.1`. There is **no Playwright**
and no browser step — Playwright was removed because no code imports
it, and the app never launches a browser.

**[Windows-only — not verified from Linux]:** the `py -m venv` and
`.venv\Scripts\activate` commands are the standard Windows forms from
`INSTALL.md`; they were not executed on Windows from here. If
`.venv\Scripts\python.exe` is not recognised afterwards, the venv was
never created or the Command Prompt is not in the project root — re-run
step 4 from the project root.

There is **no build step and no exe**. Re-running the three commands
above on a fresh clone rebuilds the venv from scratch.

## 5. How to run the app (the two ways — pick one, use it consistently)

The app is a Python package that lives in `src/`, so `python -m
mittified_monitor` only finds it when `src` is on the path. The flags
were verified locally (`python -m mittified_monitor --help`):

```
usage: mittified_monitor [-h] [--sweep] [--miss-audit] [--pipeline]

options:
  -h, --help    show this help message and exit
  --sweep       run one bounded headless sweep pass
  --miss-audit  run the weekly miss-audit (task 97)
  --pipeline    run the end-to-end pipeline: sweep -> graph -> gates ->
                scoring -> morning queue -> learning
```

With **no arguments** it opens the tkinter triage UI (see step 8).

**Method A — from the project root, with PYTHONPATH:**

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --sweep
```

**Method B — from `src/`** (no PYTHONPATH needed, because `python -m`
puts the current directory on the path):

```
cd src
..\.venv\Scripts\python.exe -m mittified_monitor --sweep
```

Use the same method everywhere, including in the scheduled tasks
(step 7 uses method B).

## 6. First run — sweep, then pipeline

### 6a. First sweep (one bounded pass, then it exits)

From the project root (method A):

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --sweep
```

Allow up to ~15 minutes (the sweep's own wall-clock budget is 900
seconds). When it finishes you must see a line like this (verified
live from a fresh data dir on 2026-12-06):

```
news: ok
podcasts: ok
x: ok
tiktok: ok
reddit: ok
...
packets=1000 blocked=0 failed_surfaces=none
```

What the lines mean:

- `news: ok`, `x: ok`, … — one line per surface polled. `ok` means
  that surface returned data.
- `packets=1000` — how many packets this pass stored. 1000 is the
  total cap (`max_items_total`); a fresh first sweep normally hits it.
- `blocked=0` — packets refused by the privacy gate (must be 0 on a
  clean public-feeds run).
- `failed_surfaces=none` — if a surface is listed here, that surface
  failed this pass (network error, rate limit, or a login wall). The
  sweep still exits 0 and the other surfaces' data is kept.
- `instagram: skipped (total item budget reached)` and similar
  `skipped` lines are **normal, not an error**: the 1000-packet total
  budget was reached before that surface's turn. It will be polled on
  the next pass.

**Exit code must be 0.** If the sweep prints `packets=...` and exits,
it worked even if one surface failed.

### 6b. Check the output files (where the data lives)

Data lives in `%LOCALAPPDATA%\MittifiedMonitor` by default, i.e.
`C:\Users\<you>\AppData\Local\MittifiedMonitor`. (Verified in
`src/mittified_monitor/core/models.py`: `MITTIFIED_DATA` env var
overrides it, otherwise `%LOCALAPPDATA%\MittifiedMonitor`.)

After the first sweep that folder must contain (verified live from a
fresh data dir on 2026-12-06):

| File / folder | What it is |
|---|---|
| `config.ini` | Created from the shipped defaults on first run (1,808 bytes). This is the feed list — see step 6c. |
| `packets.jsonl` | Every packet the sweep stored, one JSON object per line. |
| `snapshots/` | One snapshot file per collected packet (evidence stills). |
| `raw/` | Raw backups of collected packets. |
| `raw_backup_manifest.jsonl` | Index of the raw backups. |
| `attention.json` | Which surfaces poll faster/slower (first-break attention). |
| `first_breaks.json` | First-sighting ledger (task 48). |
| `discovery_candidates.jsonl` | Creators discovered from mentions/credits. |

If `packets.jsonl` is missing or empty, the sweep collected nothing —
check the per-surface lines it printed and the `blocked_reason`
entries in the data folder. (Do **not** expect decisions, weights, or
miss-audit ledgers after a sweep — those files only appear after
triage decisions and learning runs.)

### 6c. Check the feed list is the real 8-surface list (no editing needed)

Open `config.ini` in the data folder (Notepad is fine). It is created
from the shipped defaults, which are the real feed list verified live
on 2026-12-06 (verified: a fresh load passes validation with zero
problems). You must see:

- `[sweep] surfaces = youtube, instagram, news, x, facebook, tiktok,
  reddit, podcasts`
- `[mirrors] youtube =` three channel RSS feeds: Mittified
  (`UCR0Myphu-wGUk68UaJgQ71g`), Khabri 2.0
  (`UCud90kujwIuVfxWUhzegBrQ`), Soomro Says
  (`UCLQgDsN2g0xm2ZM1vUIEg2Q` — verified live, feed title
  "Soomro Says", latest video 2026-11-30).
- `[mirrors] instagram = mittified, duckybhai, soomrosays`
- `[mirrors] news =` 6 feeds (5 Google News searches + Dawn home feed)
- `[x] handles = duckybhai, AroobJatoi, rajabbutt94`
- `[facebook] pages = duckybhaivlogs, ThePakistanConnect, RajabButt.pk`
- `[tiktok] handles = duckybhai, raajabbutt1`
  (`comments_enabled = true`, `stories_enabled = true`)
- `[mirrors] reddit = Pakistan, PAK, Karachi` (Arctic Shift API)
- `[mirrors] podcasts =` 3 feeds (The Pakistan Experience, Thought
  Behind Things, Crime Stories of Pakistan)

Do **not** edit `config.ini` to add feeds unless you have verified the
handle/channel exists in public first. Never add a private account and
never guess a handle. To reset a broken `config.ini`, delete it and
re-run a sweep — it is recreated from the shipped defaults.

### 6d. First full pipeline run

From the project root (method A):

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --pipeline
```

This runs the whole chain in order — sweep → graph → gates →
scoring → morning queue → learning — and prints one count line per
stage, then a summary line (verified in
`src/mittified_monitor/__main__.py`):

```
sweep: packets=...
graph: nodes=... edges=...
gates: clusters=... admitted=... quarantined=...
scoring: leads_scored=... avg_score=...
queue: length=... considered=...
learning: decisions_seen=... gaps_found=...
pipeline OK: packets=... nodes=... edges=... leads=... queue=...
```

If any stage fails, the pipeline prints `pipeline FAILED at stage
<name>: <error>` and exits non-zero — no stage is silently skipped.
After a pipeline run the data folder also holds: `graph_state.jsonl`,
`clusters.jsonl`, `gated_stories.jsonl`, `leads.jsonl`,
`gap_candidates.jsonl`, `learning_state.json`, `weights.json`.

**Expected queue (after the Q1 evidence-rule fix lands):** 3 leads on
day 1 — FWICE (8.0), Ducky's Father GTA 6 (7.0), DHA maid apology
(1.5). Until that fix is in, the queue stays empty even with admitted
leads in `leads.jsonl` — that is the known evidence-flag block, not
a broken install.

**Note on `leads.jsonl`:** the file is append-only — the scoring stage
appends updated rows instead of overwriting, so one lead can appear
twice (once unscored, once scored). Count unique leads by `lead_id`,
not by lines. (A scoring-upsert fix is in progress; until it lands,
do not treat the line count as the lead count.)

### 6e. Weekly miss-audit (by hand, once)

From the project root (method A):

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --miss-audit
```

With no peer data yet it honestly prints:

```
No peer items in data/peer_items.jsonl — nothing to audit.
```

and exits 0. That is the correct result on a fresh install — the peer
items are built by the learning stage from the store over time. (The
path in the message is the store name; the real file is
`%LOCALAPPDATA%\MittifiedMonitor\peer_items.jsonl`.)

## 7. Schedule the runs (Task Scheduler) — venv python, not the exe

**[Windows-only — not verified from Linux]:** every `schtasks`
command and every Task Scheduler click below runs on Windows only.
The commands, task names, and paths are quoted exactly from
`MittifiedMonitor-Sweeps.xml`, `MittifiedMonitor-MissAudit.xml`, and
`INSTALL.md`.

Both tasks run the **project venv's python** (second-brain decision
2026-12-06):

```
%USERPROFILE%\mittified-monitor\.venv\Scripts\python.exe -m mittified_monitor --sweep
```

If you cloned the repo somewhere other than
`%USERPROFILE%\mittified-monitor`, edit the `<Command>` and
`<WorkingDirectory>` paths in the XML files to match **before**
importing. The working directory is the project's `src/` folder
(`%USERPROFILE%\mittified-monitor\src`).

### 7a. Sweeps task (hourly, around the clock)

In an **admin** Command Prompt, from the project folder:

```
schtasks /create /tn "MittifiedMonitor\Sweeps" /xml "MittifiedMonitor-Sweeps.xml" /f
```

The task name must match the `<URI>` inside the XML
(`\MittifiedMonitor\Sweeps`) or the import fails.

What the schedule does (verified in the XML):

- One-time trigger on 2026-12-07 at 07:00 (`TimeTrigger` — not a
  daily trigger), with a **1-hour random delay on that first run**
  (`RandomDelay PT1H`), so the first sweep lands 07:00–08:00.
- Then hourly repetition indefinitely (`PT1H` interval, **no
  `Duration`** — no daily recurrence, no 24h window), so sweeps run
  around the clock, overnight included.
- Task Scheduler jitters only the trigger start, not each
  repetition, so gaps after the first run are a fixed 1h; the
  per-handle 1–2h jitter is the sweep's own `CycleScheduler`
  (task 18, 60–120 min per handle).
- Hidden (`<Hidden>true</Hidden>`) — no console window flashes on
  every run.
- Runs as your interactive user with least privilege
  (`InteractiveToken`, `LeastPrivilege`) — never as admin.
- Only when the network is available (`RunOnlyIfNetworkAvailable`).
- Execution capped at 30 minutes per run
  (`ExecutionTimeLimit PT30M`).
- One bounded headless sweep pass per run, then it exits.

Verify the import:

```
schtasks /query /tn "MittifiedMonitor\Sweeps" /v
```

Run one sweep on demand (without waiting for the schedule):

```
schtasks /run /tn "MittifiedMonitor\Sweeps"
```

Check it in the Task Scheduler GUI **[Windows-only — not verified
from Linux]**: open Task Scheduler (`Win + R`, type `taskschd.msc`,
Enter) → in the left tree, Task Scheduler Library → the
`MittifiedMonitor` folder → the `Sweeps` task must be listed as
Enabled, with Next Run Time showing the next hourly slot. (Folder and
task names come from the `<URI>` `\MittifiedMonitor\Sweeps` in the
XML; the GUI path itself was not clicked from this machine.)

### 7b. Weekly miss-audit task (Sunday 09:00)

Same pattern, its own XML:

```
schtasks /create /tn "MittifiedMonitor\MissAudit" /xml "MittifiedMonitor-MissAudit.xml" /f
```

What it does (verified in the XML): every Sunday at 09:00, with a
30-minute random delay (`RandomDelay PT30M`), it runs the same venv
python once:

```
%USERPROFILE%\mittified-monitor\.venv\Scripts\python.exe -m mittified_monitor --miss-audit
```

Hidden, least privilege, network-required, 30-minute cap — same as the
sweeps task. Verify it with:

```
schtasks /query /tn "MittifiedMonitor\MissAudit" /v
```

## 8. Open the triage UI **[Windows-only — not verified from Linux]**

From `src/` (method B):

```
cd src
..\.venv\Scripts\python.exe -m mittified_monitor
```

With no arguments the app opens the tkinter triage UI: 7 tabs
(Morning Queue, Surfaces, Leads, Creators, Comments, Trends,
Learning). The UI itself was proven under xvfb on Linux with real
data (screenshots in `verification/ui_screenshots/`), but the
no-argument launch **on Windows** was not run from this machine — if
the window does not open, check step 4 (venv) and step 5 (run from
`src/`), then see Troubleshooting.

## 9. Run the tests (optional check that the code is healthy)

From the project root:

```
.venv\Scripts\python.exe run_tests.py
```

**[Windows-only — not verified from Linux]:** this exact Windows
command form was not run here, but the same runner was verified on
Linux (`python run_tests.py` → `10/10 slices green`, 2026-12-06).
Run each slice in its own process through this runner — do **not**
run a single `pytest` across all slices (the slices collide on shared
helper names). Expect `10/10 slices green` at the end.

## 10. Uninstall

```
schtasks /delete /tn "MittifiedMonitor\Sweeps" /f
schtasks /delete /tn "MittifiedMonitor\MissAudit" /f
```

Then delete the project folder (`%USERPROFILE%\mittified-monitor`,
including its `.venv`) and, if you want all local data gone too,
`%LOCALAPPDATA%\MittifiedMonitor`.

## 11. Troubleshooting

- **`py` is not recognized** — Python was installed without "Add to
  PATH". Re-run the installer with the box ticked (step 1).
- **`git` is not recognized** — install Git for Windows (step 2) and
  re-open Command Prompt.
- **`No module named mittified_monitor`** — the package lives in
  `src/` and `python -m` only finds it when `src` is on the path.
  Either run from `src/` (step 5, method B) or set
  `PYTHONPATH=src;slices` first (step 5, method A). Do not move the
  package out of `src/` to fix this.
- **`.venv\Scripts\python.exe` is not recognized** — the venv was
  never created, or the Command Prompt is not in the project root.
  Re-run step 4 from the project root.
- **XML import error 0x80041319 / "task name" mismatch** — the `/tn`
  in the `schtasks` command must equal the `<URI>` in the XML
  (`\MittifiedMonitor\Sweeps`, `\MittifiedMonitor\MissAudit`).
- **Sweep runs but nothing is collected** — check the network
  requirement (the task only starts with network available) and the
  per-surface lines: a surface listed under `failed_surfaces` failed
  that pass only. Check `blocked_reason` entries in the data folder.
  `skipped (total item budget reached)` is normal (step 6a).
- **Task runs as admin / asks for elevation** — it should not. The
  XML uses `LeastPrivilege` + `InteractiveToken`. If you imported it
  from an elevated prompt with different principals, delete and
  re-import it (steps 7a/7b, step 10).
- **`No peer items in data/peer_items.jsonl — nothing to audit.`**
  after `--miss-audit` — correct on a fresh install (step 6e). Peer
  items are built by the learning stage over time.
- **A surface demands a login** — the app drops it and falls back to
  public mirrors. Never log in on behalf of the app and never paste a
  session cookie — except for the one allowed case: IG/FB stories may
  use an isolated read-only `storage_state.json` on a dedicated
  account (Q2 decision, 2026-12-06). That session file does not exist
  yet and no step in this runbook creates it; until it exists, IG/FB
  stories stay uncollected and TikTok carries stories.

## 12. The corpus files (only if Zubair sends them)

The empirical corpus the SOP cites (451 videos, 1,368 entities, 78
transcripts) lives on Zubair's machine, not in this workspace. The
second-brain decision is to copy **only** the lightweight files to
the target machine: `Table data.csv` + the entity list/weights
(under 200 KB total). The 78 full transcripts are **not** needed on
the target machine.

**No fixed drop-in folder exists in the code** — the corpus loaders
(`slices/s03_graph/loaders.py`) accept the corpus "pointed at by
path, never hardcoded". Do not invent a folder for these files. When
they arrive, ask where the loader should be pointed, or leave them
out: the system runs without them (benchmarks then use the shipped
synthetic stand-ins).

## 13. Acceptance checklist — Blocker 6 (script READY, live run BLOCKED)

The acceptance script is `verification/acceptance_check.py`. It is
**prepared and proven to execute** (each check tested against a copy
of the live store), but the live acceptance run itself is **BLOCKED**
until the corpus files above arrive and the target machine is ready —
do not report acceptance as done from the test runs below.

It checks, in order: (1) morning queue >= 3; (2) at least one scored
lead carries a measured velocity above zero; (3) the spillover stage
ran and produced events; (4) cluster/lead IDs identical across 2
consecutive rebuilds (diff must be 0); (5) `weights.json` written by
the s10 learning stage in this run, with at least one weight off its
1.0 default. Each check prints PASS/FAIL with its measured value;
exit code is 0 only if all five pass.

**Live run (repo root, after a clean pipeline run):**

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --pipeline > pipeline_run.log 2>&1
.venv\Scripts\python.exe verification\acceptance_check.py --data %LOCALAPPDATA%\MittifiedMonitor --pipeline-log pipeline_run.log --weights-mtime-before %WM_BEFORE%
```

(`%WM_BEFORE%` is the `weights.json` mtime in epoch seconds recorded
*before* the pipeline run; without it, check 5 falls back to comparing
`updated_at` against `learning_state.json`, which is weaker evidence.
Record at least one new triage decision before the run — without new
learning signal the learning stage legitimately leaves `weights.json`
untouched and check 5 fails honestly.)

**Expected output for a passing run** (values will differ):

```
[1/5] queue >= 3 ... PASS  queue=3  [...]
[2/5] velocity > 0 ... PASS  max_ratio=4.00 z=3.00 (entity '...', lead lead-cluster-...)
[3/5] spillover active ... PASS  events=2 (correlated_stories.jsonl), stage-ran: yes
[4/5] deterministic IDs ... PASS  diff=0 (clusters=... leads=... identical across 2 rebuilds)
[5/5] weights.json by s10 ... PASS  features=... differing=... updated_at=... written_by_this_run=yes
ACCEPTANCE: 5/5 PASS
```

**Known blockers inside the script (marked `[AWAITING FEATURE]`):**
check 2 tiers (a)/(b) and check 3 cannot pass yet — no measured
velocity reaches the scorer (`__main__` passes no `early_by_lead`,
and the velocity bonus is not persisted on the Lead row), and no
spillover stage is wired into the pipeline, so no spillover artifact
exists on the store. Check 2 currently passes only via a recompute
from the store's own packets; check 3 fails until the spillover
wiring lands. Check 4 runs its double rebuild on a temp copy of the
store (never the live store) — do **not** substitute a literal double
`--pipeline` run: the second sweep ingests new packets, so IDs
legitimately change, and the pipeline's gates stage without
`rebuild` skips existing clusters and would pass vacuously.

---

## Verification notes (what was checked where)

Verified on this Linux machine (2026-12-06, project venv Python
3.12.3):

- `python -m mittified_monitor --help` prints `--sweep`,
  `--miss-audit`, `--pipeline` (exact flags used in this runbook).
- `load_config` on a fresh path writes `config.ini` from the shipped
  defaults; `validate_config` returns zero problems; the defaults
  carry all 8 surfaces (YouTube Mittified + Khabri 2.0 + Soomro Says,
  Instagram ×3, news ×6, X ×3, Facebook ×3, TikTok ×2, Reddit ×3,
  podcasts ×3).
- `python run_tests.py` → `10/10 slices green`.
- A real `--sweep` into a fresh data dir exits 0 with
  `packets=1000 blocked=0 failed_surfaces=none` and creates
  `config.ini`, `packets.jsonl`, `snapshots/`, `raw/`,
  `raw_backup_manifest.jsonl`, `attention.json`, `first_breaks.json`,
  `discovery_candidates.jsonl`.
- `data_dir()` default is `%LOCALAPPDATA%\MittifiedMonitor`
  (`MITTIFIED_DATA` overrides).
- Both XML files read in full: URIs, triggers, delays, repetition,
  principals, hidden flag, 30-minute cap, venv command, arguments,
  working directory — all quoted exactly above.
- Soomro Says channel ID `UCLQgDsN2g0xm2ZM1vUIEg2Q` verified live via
  its own RSS feed (title "Soomro Says", latest video 2026-11-30).

**Not verifiable from this machine (stated in the steps above):**
Windows Python/Git installer wizards and the `py` launcher; the
`.venv\Scripts\activate` step on Windows; every `schtasks` command;
every Task Scheduler GUI click (the GUI path is derived from the
`<URI>` in the XML, not from a clicked-through check); the tkinter UI
opening on Windows; the `pip install` download on the target machine;
per-surface results of the first sweep on the target machine's
network.
