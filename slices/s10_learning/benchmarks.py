"""Task 100 — Benchmark verification harness (F1 / recall).

Every change to 1A–1D is verified against historical missed-hit
benchmarks: F1 / recall on the Top-78 comeback transcripts and on
rising 2023–2025 creators.

The real corpus (451 videos, 1,368 entities, 78 transcripts on
E:/Daily/Project-MzMongol/) is NOT in this workspace. Fixtures in
``fixtures/`` are synthetic stand-ins with clearly fake IDs — they
exercise the harness, they are NOT real benchmark data. If a fixture
file is missing, the harness reports "benchmark unavailable" instead
of inventing data.
"""

from __future__ import annotations

import json
import os

FIXTURE_DIR = os.path.join(os.path.dirname(__file__), "fixtures")


def evaluate(predicted, truth: set) -> dict:
    """Precision / recall / F1 for a predicted id set vs ground truth."""
    predicted = set(predicted or [])
    truth = set(truth or [])
    tp = len(predicted & truth)
    fp = len(predicted - truth)
    fn = len(truth - predicted)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if (precision + recall) else 0.0)
    return {
        "true_positives": tp, "false_positives": fp, "false_negatives": fn,
        "precision": round(precision, 4), "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def load_fixture(name: str) -> dict:
    """Load a fixture by filename; raises FileNotFoundError if absent."""
    path = os.path.join(FIXTURE_DIR, name)
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"benchmark fixture missing: {path} — the real corpus is not "
            "in this workspace; add the fixture or the corpus loader, "
            "do not invent benchmark data."
        )
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run_benchmark(score_fn, fixture: dict, threshold: float) -> dict:
    """Score every candidate id, predict those >= threshold, evaluate.

    ``score_fn(candidate_id) -> float`` is the system under test.
    Fixture shape: {"ground_truth_ids": [...], "distractor_ids": [...]}.
    """
    truth = set(fixture.get("ground_truth_ids", []))
    candidates = truth | set(fixture.get("distractor_ids", []))
    predicted = {cid for cid in candidates if score_fn(cid) >= threshold}
    result = evaluate(predicted, truth)
    result.update({
        "fixture": fixture.get("name", "?"),
        "note": fixture.get("note", ""),
        "n_truth": len(truth),
        "n_predicted": len(predicted),
        "threshold": threshold,
    })
    return result
