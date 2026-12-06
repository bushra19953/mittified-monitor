"""Tests for broad_discovery.py (task 60)."""

import json

from s06_comments.broad_discovery import classify_topic, is_public_controversy, load_lexicons


def test_cricket_psl_topic():
    m = classify_topic("PSL match fixing scandal, PCB investigation announced")
    assert m is not None
    assert m.topic == "cricket_psl"
    assert m.is_non_creator is True
    assert "psl" in m.matched_terms


def test_civic_topic():
    m = classify_topic("FIR registered, police investigation into the protest")
    assert m is not None
    assert m.topic == "civic"
    assert "fir" in m.matched_terms


def test_tech_scam_topic():
    m = classify_topic("new crypto ponzi scheme exposed, investors lost money")
    assert m is not None
    assert m.topic == "tech_scam"


def test_no_topic_for_plain_creator_text():
    assert classify_topic("my favourite creator posted a new vlog") is None


def test_fir_does_not_match_first():
    # Word-boundary matching: "first" must not trigger the "fir" term.
    assert classify_topic("first video of the year is out") is None


def test_strong_term_plus_engagement_matches():
    m = classify_topic("PSL", engagement=100)
    assert m is not None
    assert m.topic == "cricket_psl"


def test_strong_term_without_engagement_does_not_match():
    assert classify_topic("PSL", engagement=0) is None


def test_creator_dominated_text_is_not_non_creator():
    text = ("alpha_creator and beta_creator and gamma_creator fought "
            "about a cricket match and a psl game")
    m = classify_topic(text, entities=["alpha_creator", "beta_creator",
                                       "gamma_creator"])
    assert m is not None
    assert m.is_non_creator is False
    assert is_public_controversy(text, entities=["alpha_creator",
                                                 "beta_creator",
                                                 "gamma_creator"]) is False


def test_is_public_controversy_true():
    assert is_public_controversy(
        "FIR registered after the protest outside the court") is True


def test_lexicon_override_from_json(tmp_path):
    path = tmp_path / "lexicons.json"
    path.write_text(json.dumps({"space_launch": ["rocket launch", "nasa"]}),
                    encoding="utf-8")
    lex = load_lexicons(str(path))
    m = classify_topic("rocket launch and nasa confirm the mission",
                       lexicons=lex)
    assert m is not None
    assert m.topic == "space_launch"
