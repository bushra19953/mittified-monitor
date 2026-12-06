# Mittified Monitor (Windows app)

Social monitoring for the Mittified channel (Zubair / MzMongol), built from
`~/workspace/user/files/02a_social_monitoring_sop.md` — 100 tasks, 5 pillars.

Windows 10/11 desktop app: Python 3.11+, tkinter UI, flat JSONL files, native
Windows Task Scheduler, Playwright `storage_state.json` for read-only sessions.
$0, public data only, no login-wall bypass, no private data.

## Status (2026-12-06)

All 10 slices built and green — **702 tests passed, 8 skipped** (UI tests skip
without a display; 51 passed under xvfb). One fleet pass = working core +
skeleton, not a production-complete system: live platform collectors, the
1,368-entity corpus, and the Windows run on Zubair's machine are still to
prove. See `CONTRACT.md` for the slice map and hard rules.

## Run the tests

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
python run_tests.py        # every slice in its own process, aggregated
```

Slices are isolated on purpose: each was built to run standalone, and a
single pytest run over all of them collides on shared helper names
(`tests.helpers`, `conftest`, `fixtures`). The runner keeps them apart.

## Run the app

```
cd src
python -m mittified_monitor                 # tkinter triage UI
python -m mittified_monitor --sweep         # one bounded headless sweep
python -m mittified_monitor --miss-audit    # weekly miss-audit (task 97)
```

`--sweep` polls the RSS mirrors in `config.ini` (`[mirrors]`); with none
configured it runs a fixture smoke pass. `--miss-audit` needs recorded peer
items in `data/peer_items.jsonl` and reports "nothing to audit" without them.
Data lives in `%LOCALAPPDATA%/MittifiedMonitor` (or `MITTIFIED_DATA`).

## Install on Windows

See `INSTALL.md` — venv run method (create `.venv`, `pip install -r
requirements.txt`, run `.venv\Scripts\python.exe -m mittified_monitor`)
+ Task Scheduler XML (`MittifiedMonitor-Sweeps.xml`) for the jittered
sweeps. No .exe build: .exe packaging is skipped while stages 1A–1D are
still evolving.
