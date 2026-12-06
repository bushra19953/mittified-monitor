"""Tests for loaders.py — task 21 corpus loading (fixtures stand in for
the absent 1,368-entity corpus; nothing here is real corpus data)."""

import os

import pytest
from s03_graph.loaders import (
    corpus_summary,
    load_entities_csv,
    load_entities_report,
    load_transcript_manifest,
)

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "fixtures")


def test_load_fixture_entities():
    nodes, report = load_entities_report(
        os.path.join(FIXTURES, "entities_sample.csv"), fixture=True)
    assert report == {"path": os.path.join(FIXTURES, "entities_sample.csv"),
                      "loaded": 5, "skipped": 0, "fixture": True}
    by_id = {n.node_id: n for n in nodes}
    alpha = by_id["fixture_creator_alpha_fixture"]
    assert alpha.canonical_name == "Creator Alpha"
    assert alpha.subscribers == 15_000
    assert alpha.baseline_median_views == 2000.0
    assert alpha.aliases == {"youtube": "@creator_alpha_fixture",
                             "instagram": "@creator_alpha_ig"}
    assert alpha.state == "cold"
    mega = by_id["fixture_mega_commentary_fixture"]
    assert mega.subscribers == 850_000


def test_load_entities_csv_convenience():
    nodes = load_entities_csv(os.path.join(FIXTURES, "entities_sample.csv"), fixture=True)
    assert len(nodes) == 5


def test_missing_corpus_file_raises_helpful_error():
    with pytest.raises(FileNotFoundError, match="not in this workspace"):
        load_entities_csv("/nonexistent/Table data.csv")


def test_missing_name_column_raises(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("handle,platform\n@x,youtube\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no entity-name column"):
        load_entities_csv(str(bad))


def test_rows_without_name_are_skipped(tmp_path):
    csv_path = tmp_path / "partial.csv"
    csv_path.write_text("entity,subscribers\nCreator One,1000\n,500\n", encoding="utf-8")
    _, report = load_entities_report(str(csv_path))
    assert report["loaded"] == 1
    assert report["skipped"] == 1


def test_load_transcript_manifest_fixture():
    recs = load_transcript_manifest(os.path.join(FIXTURES, "transcripts_sample.jsonl"))
    assert [r["transcript_id"] for r in recs] == ["trx_fixture_001", "trx_fixture_002"]
    assert recs[0]["platforms"] == ["youtube", "instagram"]


def test_transcript_manifest_json_list(tmp_path):
    manifest = tmp_path / "m.json"
    manifest.write_text('[{"transcript_id": "t1", "title": "x"}]', encoding="utf-8")
    assert load_transcript_manifest(str(manifest))[0]["transcript_id"] == "t1"


def test_transcript_manifest_errors(tmp_path):
    with pytest.raises(FileNotFoundError, match="not in this workspace"):
        load_transcript_manifest("/nonexistent/manifest.jsonl")
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"transcript_id": "t1"}\n{not json}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_transcript_manifest(str(bad))
    no_id = tmp_path / "noid.jsonl"
    no_id.write_text('{"title": "no id"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="transcript_id"):
        load_transcript_manifest(str(no_id))


def test_corpus_summary():
    nodes = load_entities_csv(os.path.join(FIXTURES, "entities_sample.csv"), fixture=True)
    summary = corpus_summary(nodes)
    assert summary["entities"] == 5
    assert summary["with_subscribers"] == 5
    assert summary["with_aliases"] == 5  # every fixture row carries a platform handle
    assert summary["states"] == {"cold": 5}
