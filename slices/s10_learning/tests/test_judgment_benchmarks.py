"""Tests: task 99 judgment-only UX contract + task 100 benchmarks."""

import os

import pytest

from s10_learning.benchmarks import evaluate, load_fixture, run_benchmark
from s10_learning.judgment import audit_lead_card, is_judgment_only

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _full_card():
    return {
        "who": "Fixture Alpha vs Fixture Beta",
        "receipt": "https://example.invalid/r @ 2026-12-01",
        "why": "rivalry heating up",
        "primary_clip": "<inline preview>",
        "top_comments": ["comment one"],
        "prior_mentions": ["covered 2026-11-20"],
        "actions": ["cover", "watch", "kill"],
    }


# --- task 99 ---

def test_full_card_is_judgment_only():
    assert is_judgment_only(_full_card())
    assert audit_lead_card(_full_card()) == []


def test_missing_inline_field_flagged():
    card = _full_card()
    del card["primary_clip"]
    violations = audit_lead_card(card)
    assert violations == ["missing inline field: primary_clip"]


def test_manual_effort_flags():
    card = _full_card()
    card["requires_external_tabs"] = True
    card["requires_copy_paste"] = True
    card["requires_manual_scroll"] = True
    violations = audit_lead_card(card)
    assert any("tab-hopping" in v for v in violations)
    assert any("copy-paste" in v for v in violations)
    assert any("scrolling" in v for v in violations)


def test_empty_card_lists_every_field():
    violations = audit_lead_card({})
    assert len(violations) == 7  # all seven required inline fields


# --- task 100 ---

def test_evaluate_perfect_and_empty():
    truth = {"a", "b", "c"}
    assert evaluate({"a", "b", "c"}, truth)["f1"] == pytest.approx(1.0)
    assert evaluate(set(), truth) == {
        "true_positives": 0, "false_positives": 0, "false_negatives": 3,
        "precision": 0.0, "recall": 0.0, "f1": 0.0,
    }


def test_evaluate_partial():
    out = evaluate({"a", "b", "x"}, {"a", "b", "c"})
    # evaluate() rounds to 4 decimals; compare against the rounded value.
    assert out["precision"] == pytest.approx(0.6667, abs=1e-4)
    assert out["recall"] == pytest.approx(0.6667, abs=1e-4)
    assert out["f1"] == pytest.approx(0.6667, abs=1e-4)


def test_fixture_loads_and_is_flagged_synthetic():
    fx = load_fixture("benchmark_top78.json")
    assert len(fx["ground_truth_ids"]) == 78
    assert "SYNTHETIC" in fx["note"]
    assert all(i.startswith("fixture_") for i in fx["ground_truth_ids"])


def test_missing_fixture_reports_unavailable_not_invented():
    with pytest.raises(FileNotFoundError, match="benchmark fixture missing"):
        load_fixture("no_such_fixture.json")


def test_run_benchmark_top78_with_oracle_scorer():
    fx = load_fixture("benchmark_top78.json")
    truth = set(fx["ground_truth_ids"])
    result = run_benchmark(lambda cid: 1.0 if cid in truth else 0.0,
                           fx, threshold=0.5)
    assert result["f1"] == pytest.approx(1.0)
    assert result["n_truth"] == 78


def test_run_benchmark_rising_with_weak_scorer():
    fx = load_fixture("rising_2023_2025.json")
    result = run_benchmark(lambda cid: 0.0, fx, threshold=0.5)
    assert result["recall"] == 0.0 and result["f1"] == 0.0
