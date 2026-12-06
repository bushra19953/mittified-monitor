#!/usr/bin/env python3
"""Run every slice suite in its own process and aggregate the results.

Each slice was built to run standalone with its own sys.path helpers, so a
single pytest invocation over all slices collides on shared helper names
(`tests.helpers`, `conftest`, `fixtures`). Separate processes give each
slice the isolation its authors verified. Exit code is non-zero if any
slice fails. s09's UI tests run under xvfb-run when it exists (51 passed);
without a display they skip cleanly (43 passed, 8 skipped).
"""

import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SLICES = [
    "s01_foundation", "s02_sweep", "s03_graph", "s04_recruitment",
    "s05_spillover", "s06_comments", "s07_gates", "s08_scoring",
    "s09_triage", "s10_learning",
]

VENV_PY = os.path.join(ROOT, ".venv", "bin", "python")
if os.name == "nt":
    VENV_PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
PY = VENV_PY if os.path.exists(VENV_PY) else sys.executable


def main() -> int:
    if PY == sys.executable and VENV_PY != sys.executable:
        print("No project venv found; using system Python. "
              "Create one: python -m venv .venv && .venv/bin/pip install "
              "-r requirements.txt")
    failed = []
    for name in SLICES:
        cmd = [PY, "-m", "pytest", f"slices/{name}", "-q"]
        if name == "s09_triage" and shutil.which("xvfb-run"):
            cmd = ["xvfb-run", "-a"] + cmd
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        tail = (proc.stdout.strip().splitlines() or ["no output"])[-1]
        print(f"{name}: {tail}")
        if proc.returncode != 0:
            failed.append(name)
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:])
    print(f"\n{len(SLICES) - len(failed)}/{len(SLICES)} slices green"
          + (f"; failing: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
