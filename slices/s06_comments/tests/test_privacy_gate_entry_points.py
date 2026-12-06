"""Regression tests for defect 2 (SOP task 59): the privacy gate must be
enforced at all four automated entry points, not just inside privacy.py.

A WhatsApp DM / private / closed-group input must be REFUSED with a named
blocked_reason (PrivacyViolation) at:
  - verify_two_way_friction (friction.py)
  - group_proof_requests (proof_requests.py)
  - tag_temperature (temperature.py)
  - classify_topic / is_public_controversy (broad_discovery.py)

Public inputs must still work, and the human manual-tip path
(submit_manual_tip) must be untouched by this gate.
"""

import pytest

from s06_comments.broad_discovery import classify_topic, is_public_controversy
from s06_comments.friction import verify_two_way_friction
from s06_comments.privacy import PrivacyViolation, submit_manual_tip
from s06_comments.proof_requests import group_proof_requests
from s06_comments.temperature import tag_temperature
from conftest import make_comment, make_thread


def _wa_beef_sides():
    a = [make_comment("@creator_b you are finished, suboot dikhao",
                      comment_id=f"a{i}", platform="whatsapp",
                      post_url="https://wa.me/dm123", post_id="dm123",
                      source="whatsapp_chat") for i in range(3)]
    b = [make_comment("@creator_a liar, show proof",
                      comment_id=f"b{i}", platform="whatsapp",
                      post_url="https://wa.me/dm456", post_id="dm456",
                      source="whatsapp_chat") for i in range(3)]
    return a, b


def _public_beef_sides():
    a = [make_comment("@creator_b you are finished, suboot dikhao",
                      comment_id=f"a{i}") for i in range(3)]
    b = [make_comment("@creator_a liar, show proof",
                      comment_id=f"b{i}") for i in range(3)]
    return a, b


# --- 1. verify_two_way_friction -------------------------------------------

def test_friction_whatsapp_dm_beef_refused():
    a, b = _wa_beef_sides()
    with pytest.raises(PrivacyViolation) as exc:
        verify_two_way_friction(a, b, "creator_a", "creator_b")
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_friction_closed_group_side_refused():
    a, _b = _public_beef_sides()
    b = [make_comment("@creator_a liar, show proof", comment_id=f"b{i}",
                      source="closed_group") for i in range(3)]
    with pytest.raises(PrivacyViolation) as exc:
        verify_two_way_friction(a, b, "creator_a", "creator_b")
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_friction_private_url_comment_refused():
    a, b = _public_beef_sides()
    a[0] = make_comment("@creator_b you are finished, suboot dikhao",
                        comment_id="a0",
                        post_url="https://www.instagram.com/direct/inbox/")
    with pytest.raises(PrivacyViolation) as exc:
        verify_two_way_friction(a, b, "creator_a", "creator_b")
    assert exc.value.blocked_reason == "PRIVATE_URL"


def test_friction_public_beef_still_verifies():
    a, b = _public_beef_sides()
    verdict = verify_two_way_friction(a, b, "creator_a", "creator_b")
    assert verdict.verdict == "verified"
    assert verdict.blocked_reason == ""


# --- 2. group_proof_requests ----------------------------------------------

def test_proof_requests_whatsapp_thread_refused():
    thread = make_thread(
        [make_comment("suboot dikhao full clip", comment_id="c1",
                      platform="whatsapp", post_url="https://wa.me/dm123",
                      post_id="dm123", source="whatsapp_chat"),
         make_comment("suboot dikhao full clip", comment_id="c2",
                      platform="whatsapp", post_url="https://wa.me/dm123",
                      post_id="dm123", source="whatsapp_chat")],
        thread_id="t-wa", platform="whatsapp",
        post_url="https://wa.me/dm123", post_id="dm123")
    with pytest.raises(PrivacyViolation):
        group_proof_requests([thread])


def test_proof_requests_one_private_comment_in_public_thread_refused():
    thread = make_thread([
        make_comment("suboot dikhao full clip", comment_id="c1"),
        make_comment("suboot dikhao full clip", comment_id="c2",
                     source="closed_group"),
    ])
    with pytest.raises(PrivacyViolation):
        group_proof_requests([thread])


def test_proof_requests_public_threads_still_group():
    threads = [
        make_thread([make_comment("suboot dikhao full clip",
                                  comment_id="c1")], thread_id="t1"),
        make_thread([make_comment("suboot dikhao full clip",
                                  comment_id="c2")], thread_id="t2",
                    platform="x",
                    post_url="https://x.com/alpha/status/FAKE0002",
                    post_id="FAKE0002"),
    ]
    groups = group_proof_requests(threads)
    assert len(groups) == 1
    assert groups[0].count == 2


# --- 3. tag_temperature ----------------------------------------------------

def test_temperature_whatsapp_comments_refused():
    kept = [(make_comment("fake! suboot dikhao @creator_b",
                          comment_id=f"k{i}", platform="whatsapp",
                          post_url="https://wa.me/dm123", post_id="dm123",
                          source="whatsapp_chat"), "accusation")
            for i in range(3)]
    with pytest.raises(PrivacyViolation) as exc:
        tag_temperature(kept, entities=["creator_b"])
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_temperature_few_private_comments_refused_not_defaulted():
    # Only 2 comments: the old code returned LOW_SIGNAL "curiosity"
    # without ever gating. The gate must run before that fallback.
    kept = [(make_comment("fake! suboot dikhao @creator_b",
                          comment_id=f"k{i}", platform="whatsapp",
                          post_url="https://wa.me/dm123", post_id="dm123",
                          source="dm"), "accusation") for i in range(2)]
    with pytest.raises(PrivacyViolation):
        tag_temperature(kept, entities=["creator_b"])


def test_temperature_public_comments_still_tag():
    kept = [(make_comment("fake! suboot dikhao @creator_b",
                          comment_id=f"k{i}"), "accusation")
            for i in range(3)]
    tag = tag_temperature(kept, entities=["creator_b"])
    assert tag.tag in ("outrage", "rivalry", "curiosity")


# --- 4. classify_topic / is_public_controversy ------------------------------

def test_classify_topic_whatsapp_source_kind_refused():
    with pytest.raises(PrivacyViolation) as exc:
        classify_topic("psl match fixing scandal exposed", engagement=60,
                       source_kind="whatsapp_chat")
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_classify_topic_whatsapp_url_refused():
    with pytest.raises(PrivacyViolation) as exc:
        classify_topic("psl match fixing scandal exposed", engagement=60,
                       source_url="https://wa.me/921234567890")
    assert exc.value.blocked_reason == "PRIVATE_URL"


def test_classify_topic_closed_group_refused():
    with pytest.raises(PrivacyViolation) as exc:
        classify_topic("fir registered, police investigation into the protest",
                       source_kind="closed_group")
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_is_public_controversy_private_source_raises_not_false():
    # A refusal must never be mistaken for "not a controversy".
    with pytest.raises(PrivacyViolation):
        is_public_controversy("fir registered, police investigation",
                              source_kind="dm")


def test_classify_topic_public_text_still_classifies():
    m = classify_topic("psl match fixing scandal, pcb investigation announced")
    assert m is not None and m.topic == "cricket_psl"


def test_classify_topic_whatsapp_platform_refused():
    with pytest.raises(PrivacyViolation) as exc:
        classify_topic("psl match fixing scandal exposed", engagement=60,
                       platform="whatsapp")
    assert exc.value.blocked_reason == "NOT_PUBLIC_PLATFORM"


def test_is_public_controversy_whatsapp_url_refused():
    with pytest.raises(PrivacyViolation) as exc:
        is_public_controversy("psl match fixing scandal exposed",
                              engagement=60,
                              source_url="https://wa.me/921234567890")
    assert exc.value.blocked_reason == "PRIVATE_URL"


def test_classify_topic_default_provenance_is_public():
    # Existing callers pass no provenance; defaults must keep working.
    m = classify_topic("fir registered, police investigation into the protest")
    assert m is not None and m.topic == "civic"


# --- Manual-tip path untouched ----------------------------------------------

def test_manual_tip_from_private_origin_still_recorded():
    tip = submit_manual_tip(
        tip_id="tip-gate", text="Screenshot from a chat.",
        source_url="https://wa.me/921234567890",
        submitted_by="zubair", origin_note="forwarded from a WhatsApp chat",
    )
    assert tip.origin_private is True
    assert tip.blocked_reason == "PRIVATE_ORIGIN_MANUAL_ONLY"
