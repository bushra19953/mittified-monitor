# Mittified Monitor — Windows Install Guide

Target: Windows 10/11, Python 3.11+. $0 forever — no paid service, no paid
API key, no cloud database. Public data only; the app never bypasses a
login wall, never uses anti-detect/proxies/fake accounts, and never touches
private DMs, WhatsApp chats, or closed groups.

## 1. Prerequisites

1. Install **Python 3.11 or newer** from https://www.python.org/downloads/
   — on the installer, tick **"Add python.exe to PATH"**.
2. Check it in Command Prompt:
   ```
   py --version
   ```
   It must print `Python 3.11` or newer. If `py` is not found, re-run the
   installer with the PATH box ticked.
3. Install **Git** from https://git-scm.com/download/win (needed for step
   2 — the project is distributed from GitHub, never as a copied folder).

## 2. Get the project (clone — never copy a venv)

In Command Prompt, from wherever you keep projects (e.g. `C:\Users\<you>`):

```
git clone https://github.com/bushra19953/mittified-monitor
cd mittified-monitor
```

This is the distribution step: clone the repo. **Never copy the
`.venv` folder from another machine** — it is Linux-only / machine-local
(221M, full of absolute paths) and will not work on Windows. The venv is
rebuilt from scratch in step 3 on this machine.

## 3. Create the venv and install dependencies (from the project root)

All commands below run **from the project root** (the folder holding
`requirements.txt`).

```
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
```

**There is no build step and no exe.** The app runs from the source
tree through the project venv (see step 4). Windows .exe packaging is
skipped while stages 1A–1D are still evolving — do not build or run a
frozen exe; the PyInstaller spec (`mittified_monitor.spec`) and
`launcher.py` stay in the repo unused until packaging is revisited.
Re-running the three commands above on a fresh clone rebuilds the venv
from scratch.

## 4. Run method: the project venv's python

The app is a Python package that lives in `src/`, so `python -m
mittified_monitor` only finds it when `src` is on `sys.path`. There
are two equivalent ways to run it — pick one and use it consistently:

**A. From the project root, with PYTHONPATH** (the
`HUMAN_WORKFLOW.md` convention):

```
set PYTHONPATH=src;slices
.venv\Scripts\python.exe -m mittified_monitor --sweep
```

**B. From `src/`** (the README convention — `python -m` puts the
current directory on `sys.path`, so no PYTHONPATH is needed):

```
cd src
..\.venv\Scripts\python.exe -m mittified_monitor --sweep
```

Flags (`src/mittified_monitor/__main__.py`):

- `--sweep` — one bounded headless sweep pass, then exit. This is
  what the scheduled sweeps task runs (step 6).
- `--miss-audit` — the weekly miss-audit (task 97), then exit. This is
  what the scheduled miss-audit task runs (step 6).
- `--pipeline` — the whole end-to-end chain in order (sweep → graph →
  gates → scoring → morning queue → learning), then exit.
- No arguments — opens the tkinter triage UI.

## 5. Data folder (no browser session needed)

- Data lives in `%LOCALAPPDATA%\MittifiedMonitor` by default
  (e.g. `C:\Users\<you>\AppData\Local\MittifiedMonitor`). Override with the
  `MITTIFIED_DATA` environment variable if you want it elsewhere. Never
  point it at `E:\Daily\Project-MzMongol` or any folder holding real
  personal data.
- The app uses **no browser session at all**: every collector reads public
  feeds / public APIs with no login, no cookies, no session. There is no
  `storage_state.json` step — do not create one, and never point the app
  at a real browser profile. (The read-only cookie jar in the code only
  *reads* a Playwright-format file if an operator supplies one; nothing
  in the app creates or requires one, and Playwright is not installed.)
  If a surface demands login, the app drops it and falls back to public
  mirrors or the manual bookmark queue.
- The shipped defaults already carry the real 8-surface feed list
  (YouTube RSS for Mittified + Khabri 2.0, Instagram, Google News + Dawn,
  X handles, Facebook pages, TikTok handles, Reddit, podcasts — all
  verified live 2026-12-06), so a first sweep collects real packets
  immediately. Edit `config.ini` in the data folder to change feeds.

## 6. Schedule the sweeps (Task Scheduler)

In an **admin** Command Prompt, from the project folder:

```
schtasks /create /tn "MittifiedMonitor\Sweeps" /xml "MittifiedMonitor-Sweeps.xml" /f
```

The task name must match the `<URI>` inside the XML
(`\MittifiedMonitor\Sweeps`) or the import fails. Verify it:

```
schtasks /query /tn "MittifiedMonitor\Sweeps" /v
```

Run one sweep on demand:

```
schtasks /run /tn "MittifiedMonitor\Sweeps"
```

What the schedule does: a **one-time trigger on 2026-12-07 at 07:00**
(`TimeTrigger` — not a daily trigger), with a **1-hour random delay on
that first run** (`RandomDelay PT1H`, so the first sweep lands
07:00–08:00), then **hourly repetition indefinitely** (`Interval PT1H`,
no `Duration` — no daily recurrence, no 24h window, so sweeps run
around the clock, overnight included). Task Scheduler jitters only
the trigger start, not each repetition, so gaps after the first run
are a fixed 1h; the per-handle 1–2h jitter is the sweep's own
`CycleScheduler` (task 18, 60–120 min per handle). The task
is **hidden** (no console window flash on every run). Each run executes
the venv python (see step 4, method B — working directory `src/`):

```
%USERPROFILE%\mittified-monitor\.venv\Scripts\python.exe -m mittified_monitor --sweep
```

(one bounded headless pass, then exits). It runs as your interactive
user with least privilege, and only when the network is available.
Execution is capped at 30 minutes per run. If you cloned the repo
somewhere other than `%USERPROFILE%\mittified-monitor`, edit the
`<Command>` and `<WorkingDirectory>` paths in
`MittifiedMonitor-Sweeps.xml` to match before importing.

### Weekly miss-audit (separate task, task 97)

The weekly miss-audit is a second scheduled task (Sunday 09:00). Import
its own XML the same way:

```
schtasks /create /tn "MittifiedMonitor\MissAudit" /xml "MittifiedMonitor-MissAudit.xml" /f
```

It runs the same venv python once a week:

```
%USERPROFILE%\mittified-monitor\.venv\Scripts\python.exe -m mittified_monitor --miss-audit
```

against the peer items the learning stage builds from the
store (`peer_items.jsonl`); with no peer data yet it honestly reports
nothing to audit. (The older documented `schtasks /create ... /sc weekly`
command does the same thing — the XML is the preferred route because it
is versioned with the project.)

## 7. Entry-point flags (already live)

`src/mittified_monitor/__main__.py` accepts the flags the scheduled
runs need:

- `--sweep` — run one bounded sweep headless (no UI) and exit.
- `--miss-audit` — run the weekly miss-audit headless and exit.
- `--pipeline` — run the whole chain (sweep → graph → gates →
  scoring → morning queue → learning) and exit.

With no arguments it opens the tkinter triage UI. The flags are
implemented in the source tree, so the scheduled tasks work as soon
as steps 2–3 are done — there is no separate install step.

## 8. Verify the install

1. Run once by hand (no scheduler), from the project root:
   ```
   set PYTHONPATH=src;slices
   .venv\Scripts\python.exe -m mittified_monitor --sweep
   ```
2. Check `%LOCALAPPDATA%\MittifiedMonitor` — you should see a fresh
   `config.ini` (created from the shipped real-feed defaults on first
   run) and a fresh `packets.jsonl` with real collected packets
   (YouTube clips, news posts, …) plus `snapshots/`. If `packets.jsonl`
   is missing or empty, the sweep collected nothing — check the
   `blocked_reason` entries and the per-surface lines the sweep prints.
   (Older versions of this guide said to look for decisions/performance/
   miss-audit ledgers here — those files only appear after triage
   decisions and learning runs, not after a first sweep.)
3. Launch the app with no arguments — the triage queue opens:
   ```
   cd src
   ..\.venv\Scripts\python.exe -m mittified_monitor
   ```

## 9. Uninstall

```
schtasks /delete /tn "MittifiedMonitor\Sweeps" /f
schtasks /delete /tn "MittifiedMonitor\MissAudit" /f
```

Then delete the project folder (`%USERPROFILE%\mittified-monitor`,
including its `.venv`) and, if you want all local data gone too,
`%LOCALAPPDATA%\MittifiedMonitor`.

## 10. Troubleshooting

- **`py` is not recognized** — Python was installed without "Add to PATH".
  Re-run the installer with the box ticked.
- **`git` is not recognized** — install Git for Windows (step 1.3) and
  re-open Command Prompt.
- **`No module named mittified_monitor`** — the package lives in `src/`
  and `python -m` only finds it when `src` is on `sys.path`. Either run
  from `src/` (step 4, method B) or set `PYTHONPATH=src;slices` first
  (step 4, method A). Do not move the package out of `src/` to fix this.
- **`.venv\Scripts\python.exe` is not recognized** — the venv was never
  created, or the Command Prompt is not in the project root. Re-run
  step 3 from the project root.
- **XML import error 0x80041319 / "task name" mismatch** — the `/tn` in
  the schtasks command must equal the `<URI>` in the XML.
- **Sweep runs but nothing is collected** — check the network requirement:
  the task only starts with network available, and each platform falls
  back to public mirrors when a session expires. Check the JSONL logs in
  the data folder for `blocked_reason` entries.
- **Task runs as admin / asks for elevation** — it should not. The XML
  uses `LeastPrivilege` + `InteractiveToken`. If you imported it from an
  elevated prompt with different principals, delete and re-import it.
