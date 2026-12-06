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

## 3. Install dependencies (from the project root)

All commands below run **from the project root** (the folder holding
`mittified_monitor.spec` and `requirements.txt`) — the build resolves
paths from the current directory, so running it from anywhere else
silently builds the wrong thing.

```
py -m venv .venv
.venv\Scripts\activate
py -m pip install -r requirements.txt
py -m pip install pyinstaller
```

## 4. Build the app (from the project root)

```
pyinstaller mittified_monitor.spec
```

Output: `dist\MittifiedMonitor\MittifiedMonitor.exe` plus its collected
files (one-folder build — keep the whole folder together). The spec
bundles every `slices/` package (including fixtures, excluding tests)
into the app, so the frozen exe finds the triage logic without the
project tree being present.

## 5. Install the exe

Copy the `dist\MittifiedMonitor` folder to:

```
C:\Program Files\MittifiedMonitor
```

(This needs an admin Command Prompt / Explorer prompt. If you would rather
not use Program Files, keep it anywhere and edit the `<Command>` path in
`MittifiedMonitor-Sweeps.xml` to match before step 7.)

## 6. Data folder (no browser session needed)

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

## 7. Schedule the sweeps (Task Scheduler)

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

What the schedule does: daily from 07:00, hourly repetition **around the
clock (24h duration — overnight coverage)**, with a 1-hour random delay —
the Windows-native equivalent of the jittered 1–2h sweep cycle. The task
is **hidden** (no console window flash on every run). Each run executes
`MittifiedMonitor.exe --sweep` (one bounded headless pass, then exits).
It runs as your interactive user with least privilege, and only when the
network is available. Execution is capped at 30 minutes per run.

### Weekly miss-audit (separate task, task 97)

The weekly miss-audit is a second scheduled task (Sunday 09:00). Import
its own XML the same way:

```
schtasks /create /tn "MittifiedMonitor\MissAudit" /xml "MittifiedMonitor-MissAudit.xml" /f
```

It runs `MittifiedMonitor.exe --miss-audit` once a week against the
peer items the learning stage builds from the store
(`peer_items.jsonl`); with no peer data yet it honestly reports
nothing to audit. (The older documented `schtasks /create ... /sc weekly`
command does the same thing — the XML is the preferred route because it
is versioned with the project.)

## 8. Integration note (one line the parent entry point needs)

`src/mittified_monitor/__main__.py` is parent-owned. For the scheduled
runs above to work, it must accept:

- `--sweep` — run one bounded sweep headless (no UI) and exit.
- `--miss-audit` — run the weekly miss-audit headless and exit.

With no arguments the exe opens the tkinter triage UI as today. Until
those flags exist, run sweeps from the UI or from
`py -m mittified_monitor` in the source tree.

## 9. Verify the install

1. Run once by hand (no scheduler):
   ```
   "C:\Program Files\MittifiedMonitor\MittifiedMonitor.exe" --sweep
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
3. Launch the app with no arguments — the triage queue opens.

## 10. Uninstall

```
schtasks /delete /tn "MittifiedMonitor\Sweeps" /f
schtasks /delete /tn "MittifiedMonitor\MissAudit" /f
```

Then delete `C:\Program Files\MittifiedMonitor` and, if you want all
local data gone too, `%LOCALAPPDATA%\MittifiedMonitor`.

## 11. Troubleshooting

- **`py` is not recognized** — Python was installed without "Add to PATH".
  Re-run the installer with the box ticked.
- **`git` is not recognized** — install Git for Windows (step 1.3) and
  re-open Command Prompt.
- **SmartScreen "Windows protected your PC"** — this is an unsigned local
  build. Click "More info" → "Run anyway". (Signing is a paid cert; $0
  build stays unsigned.)
- **XML import error 0x80041319 / "task name" mismatch** — the `/tn` in
  the schtasks command must equal the `<URI>` in the XML.
- **Sweep runs but nothing is collected** — check the network requirement:
  the task only starts with network available, and each platform falls
  back to public mirrors when a session expires. Check the JSONL logs in
  the data folder for `blocked_reason` entries.
- **Task runs as admin / asks for elevation** — it should not. The XML
  uses `LeastPrivilege` + `InteractiveToken`. If you imported it from an
  elevated prompt with different principals, delete and re-import it.
