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
3. Copy this whole `mittified_monitor` folder somewhere, e.g.
   `C:\Users\<you>\MittifiedMonitor`.

## 2. Install dependencies

From the project folder, in Command Prompt:

```
py -m pip install -r requirements.txt
py -m pip install pyinstaller
```

## 3. Build the app

From the project folder:

```
pyinstaller mittified_monitor.spec
```

Output: `dist\MittifiedMonitor\MittifiedMonitor.exe` plus its collected
files (one-folder build — keep the whole folder together). The spec
bundles every `slices/` package (including fixtures, excluding tests)
into the app, so the frozen exe finds the triage logic without the
project tree being present.

## 4. Install the exe

Copy the `dist\MittifiedMonitor` folder to:

```
C:\Program Files\MittifiedMonitor
```

(This needs an admin Command Prompt / Explorer prompt. If you would rather
not use Program Files, keep it anywhere and edit the `<Command>` path in
`MittifiedMonitor-Sweeps.xml` to match before step 6.)

## 5. Data folder + read-only browser session

- Data lives in `%LOCALAPPDATA%\MittifiedMonitor` by default
  (e.g. `C:\Users\<you>\AppData\Local\MittifiedMonitor`). Override with the
  `MITTIFIED_DATA` environment variable if you want it elsewhere. Never
  point it at `E:\Daily\Project-MzMongol` or any folder holding real
  personal data.
- If you use Playwright read-only sessions, place the session file at
  `%LOCALAPPDATA%\MittifiedMonitor\storage_state.json`. It must be a
  **separate throwaway session** — never your real logged-in browser
  profile, never Zubair's real YouTube / AdSense / Meta / Google logins.
  If a surface demands login, the app drops it and falls back to public
  mirrors or the manual bookmark queue.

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

What the schedule does: daily from 07:00, hourly repetition for 16 hours,
with a 30-minute random delay — the Windows-native equivalent of the
jittered 1–2h sweep cycle. Each run executes
`MittifiedMonitor.exe --sweep` (one bounded headless pass, then exits).
It runs as your interactive user with least privilege, and only when the
network is available. Execution is capped at 30 minutes per run.

### Weekly miss-audit (separate task)

The weekly miss-audit (task 97) is a second task. Create it with:

```
schtasks /create /tn "MittifiedMonitor\MissAudit" /tr "\"C:\Program Files\MittifiedMonitor\MittifiedMonitor.exe\" --miss-audit" /sc weekly /d SUN /st 09:00 /rl limited /f
```

## 7. Integration note (one line the parent entry point needs)

`src/mittified_monitor/__main__.py` is parent-owned. For the scheduled
runs above to work, it must accept:

- `--sweep` — run one bounded sweep headless (no UI) and exit.
- `--miss-audit` — run the weekly miss-audit headless and exit.

With no arguments the exe opens the tkinter triage UI as today. Until
those flags exist, run sweeps from the UI or from
`py -m mittified_monitor` in the source tree.

## 8. Verify the install

1. Run once by hand (no scheduler):
   ```
   "C:\Program Files\MittifiedMonitor\MittifiedMonitor.exe" --sweep
   ```
2. Check `%LOCALAPPDATA%\MittifiedMonitor` — you should see fresh
   `.jsonl` files (decisions, performance, miss-audit ledgers).
3. Launch the app with no arguments — the triage queue opens.

## 9. Uninstall

```
schtasks /delete /tn "MittifiedMonitor\Sweeps" /f
schtasks /delete /tn "MittifiedMonitor\MissAudit" /f
```

Then delete `C:\Program Files\MittifiedMonitor` and, if you want all
local data gone too, `%LOCALAPPDATA%\MittifiedMonitor`.

## 10. Troubleshooting

- **`py` is not recognized** — Python was installed without "Add to PATH".
  Re-run the installer with the box ticked.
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
