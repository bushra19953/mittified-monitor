"""Tests: task 100 benchmark gate wired into run_tests.py.

The gate runs run_benchmark over both shipped fixtures (oracle scorer
must hit F1 = 1.0 — harness + fixture integrity) and reports the
real-corpus half as STILL BLOCKED, since the corpus is absent.
"""

import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)

import run_tests  # noqa: E402


def test_benchmark_gate_runs_and_reports_real_corpus_blocked():
    ok, report = run_tests.run_benchmark_gate()
    assert ok is True
    assert "benchmark_top78.json: P=1.0 R=1.0 F1=1.0 (n_truth=78)" in report
    assert "rising_2023_2025.json: P=1.0 R=1.0 F1=1.0" in report
    assert "STILL BLOCKED" in report
    assert "synthetic fixtures only" in report
