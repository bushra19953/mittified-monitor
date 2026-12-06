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


def run_benchmark_gate() -> tuple[bool, str]:
    """Task 100 — benchmark gate: every change is verified against the
    harness before the run counts as green.

    Runs ``run_benchmark`` over both shipped fixtures with an oracle
    scorer (a scorer that predicts exactly the ground truth). The
    oracle must score F1 = 1.0 on both: anything less means the
    harness or a fixture is broken, and the gate fails. This proves
    the harness + fixtures are intact on every run — it does NOT prove
    the live system scores well, because the fixtures are synthetic
    stand-ins (labelled SYNTHETIC in the files themselves).

    The real-corpus half stays STILL BLOCKED: the Top-78 / rising
    2023–2025 corpus (451 videos, 1,368 entities, 78 transcripts on
    ``E:/Daily/Project-MzMongol/``) is not in this workspace, so no
    real benchmark number can be produced here. The gate reports that
    explicitly instead of passing silently on fixtures alone.
    """
    for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "slices")):
        if _p not in sys.path:
            sys.path.insert(0, _p)
    try:
        from s10_learning.benchmarks import load_fixture, run_benchmark
    except Exception as exc:  # noqa: BLE001 — gate failure, reported
        return False, f"benchmark harness import failed: {exc}"
    lines = []
    try:
        for fixture_name in ("benchmark_top78.json", "rising_2023_2025.json"):
            fixture = load_fixture(fixture_name)
            truth = set(fixture.get("ground_truth_ids", []))
            result = run_benchmark(
                lambda cid, _t=truth: 1.0 if cid in _t else 0.0,
                fixture, threshold=0.5)
            lines.append(
                f"{fixture_name}: P={result['precision']} "
                f"R={result['recall']} F1={result['f1']} "
                f"(n_truth={result['n_truth']})")
            if result["f1"] != 1.0:
                return False, ("benchmark gate FAILED — oracle F1 != 1.0: "
                               + "; ".join(lines))
    except FileNotFoundError as exc:
        return False, f"benchmark unavailable (fixture missing): {exc}"
    corpus = os.environ.get("MITTIFIED_CORPUS", "")
    corpus_present = bool(corpus and os.path.isdir(corpus))
    if corpus_present:
        lines.append(f"real corpus present at {corpus} — "
                     "run the corpus benchmark separately (not wired here)")
    else:
        lines.append("real-corpus benchmark: STILL BLOCKED — Top-78 / "
                     "rising 2023-2025 corpus (451 videos, 1,368 entities, "
                     "78 transcripts) not in this workspace; synthetic "
                     "fixtures only")
    return True, "; ".join(lines)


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
    # Task 100 benchmark gate (harness + fixtures; real corpus blocked).
    gate_ok, gate_report = run_benchmark_gate()
    print(f"benchmarks: {gate_report}")
    if not gate_ok:
        failed.append("benchmarks")
    slice_failed = [f for f in failed if f != "benchmarks"]
    print(f"\n{len(SLICES) - len(slice_failed)}/{len(SLICES)} slices green"
          + (f"; failing: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
