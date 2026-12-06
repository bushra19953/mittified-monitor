"""Tests for textutil: normalization, similarity, timestamps."""

import pytest

from s05_spillover.textutil import (
    contains_phrase,
    hours_between,
    jaccard,
    normalize_text,
    parse_ts,
    to_iso,
    tokenize,
)


def test_normalize_strips_punctuation_and_case():
    assert normalize_text("Views K Liye!  FAKE?") == "views k liye fake"


def test_normalize_collapses_whitespace():
    assert normalize_text("  suboot   or\tnothing ") == "suboot or nothing"


def test_normalize_empty():
    assert normalize_text("") == ""


def test_tokenize():
    assert tokenize("Creator Alpha vs Rival Gamma") == [
        "creator", "alpha", "vs", "rival", "gamma",
    ]


def test_jaccard_identical():
    assert jaccard("alpha beta", "beta alpha") == 1.0


def test_jaccard_disjoint():
    assert jaccard("alpha", "gamma") == 0.0


def test_jaccard_partial():
    assert jaccard("alpha beta gamma", "alpha beta") == pytest.approx(2 / 3)


def test_jaccard_empty_both():
    assert jaccard("", "") == 0.0


def test_contains_phrase_case_and_punctuation_insensitive():
    assert contains_phrase("All Views k liye drama!", "views k liye")
    assert not contains_phrase("great video", "views k liye")


def test_contains_phrase_empty_phrase_is_false():
    assert not contains_phrase("some text", "")


def test_parse_and_format_roundtrip():
    assert to_iso(parse_ts("2026-12-05T08:00:00+00:00")) == "2026-12-05T08:00:00+00:00"


def test_parse_z_suffix():
    assert parse_ts("2026-12-05T08:00:00Z").hour == 8


def test_hours_between():
    assert hours_between("2026-12-05T08:00:00+00:00", "2026-12-05T10:30:00+00:00") == 2.5
    assert hours_between("2026-12-05T10:00:00+00:00", "2026-12-05T08:00:00+00:00") == -2.0
