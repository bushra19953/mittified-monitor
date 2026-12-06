"""Tests for temperature.py (task 58)."""

from conftest import make_comment
from s06_comments.friction import FrictionVerdict
from s06_comments.noise_pruning import prune_comments
from s06_comments.temperature import tag_temperature

ENTS = ["alpha_creator", "beta_creator"]


def _kept(texts, entities=ENTS):
    comments = [make_comment(t, comment_id=f"c{i}") for i, t in enumerate(texts)]
    kept, _ = prune_comments(comments, entities)
    return kept


def test_outrage_from_accusation_and_proof_demands():
    kept = _kept([
        "yeh fake hai",
        "suboot dikhao",
        "scripted drama, views k liye",
        "proof do warna maan lo",
    ])
    tag = tag_temperature(kept, ENTS)
    assert tag.tag == "outrage"
    assert tag.outrage_score == 1.0
    assert tag.reason


def test_rivalry_when_friction_verified():
    kept = _kept([
        "@beta_creator fake hai",
        "@beta_creator suboot dikhao",
        "@beta_creator jhoot bol raha",
        "yeh fake hai",
    ])
    verdict = FrictionVerdict(verdict="verified", side_a_score=0.9,
                              side_b_score=0.9)
    tag = tag_temperature(kept, ENTS, friction_verdict=verdict)
    assert tag.tag == "rivalry"
    # 3/4 rival comments = 0.75, +0.15 verified-friction boost = 0.90.
    assert tag.rivalry_score == 0.9


def test_rivalry_without_verified_friction_stays_outrage():
    kept = _kept([
        "@beta_creator fake hai",
        "yeh fake hai",
        "suboot dikhao",
        "scripted hai",
    ])
    tag = tag_temperature(kept, ENTS)
    # 1 rivalry vs 3 outrage -> outrage wins without a verified fight.
    assert tag.tag == "outrage"


def test_curiosity_from_plain_questions():
    kept = _kept([
        "what happened? full story kya hai?",
        "kya hua bhai? context do",
        "yeh kya chal raha hai?",
        "what happened here?",
    ])
    tag = tag_temperature(kept, ENTS)
    assert tag.tag == "curiosity"
    assert tag.curiosity_score == 1.0


def test_low_signal_defaults_to_curiosity():
    kept = _kept(["suboot dikhao"])
    tag = tag_temperature(kept, ENTS)
    assert tag.tag == "curiosity"
    assert "LOW_SIGNAL" in tag.reason


def test_praise_and_spam_never_set_temperature():
    # prune_comments already drops these; an empty kept list is low signal.
    kept = _kept(["nice video", "subscribe earn money", "love it"])
    assert kept == []
    tag = tag_temperature(kept, ENTS)
    assert tag.tag == "curiosity"
