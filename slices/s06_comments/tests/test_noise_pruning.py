"""Tests for noise_pruning.py (task 55)."""

from conftest import make_comment
from s06_comments.noise_pruning import (
    KEPT_LABELS,
    classify_comment,
    is_bot_spam,
    is_generic_praise,
    prune_comments,
)

ENTITIES = ["alpha_creator", "beta_creator"]


def test_proof_demand_roman_urdu():
    assert classify_comment(make_comment("suboot dikhao bhai"), ENTITIES) == "proof"
    assert classify_comment(make_comment("saboot do, full clip kahan hai?"), ENTITIES) == "proof"


def test_rival_naming_by_handle():
    c = make_comment("@beta_creator ne jhoot bola", author="@fan_two")
    assert classify_comment(c, ENTITIES) == "rival"


def test_rival_naming_by_name():
    c = make_comment("beta_creator ka jawab aaya?", author="@fan_two")
    assert classify_comment(c, ENTITIES) == "rival"


def test_timestamp_citation():
    assert classify_comment(make_comment("2:34 pe dekho, sab clear hai"), ENTITIES) == "timestamp"
    assert classify_comment(make_comment("minute 5 par suno"), ENTITIES) == "timestamp"


def test_accusation_phrase():
    assert classify_comment(make_comment("yeh fake hai, views k liye drama"), ENTITIES) == "accusation"


def test_generic_praise_dropped():
    assert classify_comment(make_comment("nice video bhai"), ENTITIES) == "praise"
    assert classify_comment(make_comment("love it"), ENTITIES) == "praise"
    assert classify_comment(make_comment("mashallah bohat acha video"), ENTITIES) == "praise"


def test_praise_with_signal_kept():
    # Praise words present, but the comment also demands proof: signal wins.
    assert classify_comment(make_comment("nice try but suboot dikhao"), ENTITIES) == "proof"


def test_bot_spam_promo():
    assert classify_comment(make_comment("subscribe to my channel earn money fast"), ENTITIES) == "spam"
    assert is_bot_spam("check my channel for free followers") is True


def test_bot_spam_link_only():
    assert classify_comment(make_comment("https://example.com/win"), ENTITIES) == "spam"


def test_bot_spam_emoji_only():
    assert classify_comment(make_comment("🔥🔥🔥🔥"), ENTITIES) == "spam"


def test_bot_spam_repeated_chars():
    assert is_bot_spam("nooooooooooooooooo") is True


def test_long_comment_not_generic_praise():
    text = ("nice video but the second half repeats the same point three "
            "times and the ending feels rushed")
    assert is_generic_praise(text) is False


def test_other_label_for_plain_comment():
    assert classify_comment(make_comment("first time watching this"), ENTITIES) == "other"


def test_prune_keeps_signal_drops_noise():
    comments = [
        make_comment("suboot dikhao", comment_id="k1"),
        make_comment("@beta_creator jhoot bol raha", comment_id="k2"),
        make_comment("nice video", comment_id="d1"),
        make_comment("subscribe earn money", comment_id="d2"),
        make_comment("first time here", comment_id="d3"),
    ]
    kept, dropped = prune_comments(comments, ENTITIES)
    assert {c.comment_id for c, _ in kept} == {"k1", "k2"}
    assert {c.comment_id for c, _, _ in dropped} == {"d1", "d2", "d3"}
    assert all(label not in KEPT_LABELS for _, label, _ in dropped)
    assert all(reason for _, _, reason in dropped)  # every drop names a reason
