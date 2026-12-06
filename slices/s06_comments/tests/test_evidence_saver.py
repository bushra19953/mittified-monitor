"""Tests for evidence_saver.py (task 52)."""

import json
import os

import pytest

from conftest import make_comment, make_thread
from s06_comments.evidence_saver import heat_score, is_heated, save_evidence, save_story_mention
from s06_comments.privacy import PrivacyViolation


def _hot_thread():
    comments = [
        make_comment("yeh fake hai", comment_id=f"c{i}", likes=5, reply_count=2)
        for i in range(8)
    ]
    comments.append(make_comment("suboot dikhao", comment_id="c9", is_pinned=True,
                                 likes=20, reply_count=5))
    return make_thread(comments)


def test_heat_score_components():
    heat = heat_score(_hot_thread())
    assert heat["comment_count"] == 9
    assert heat["pinned_count"] == 1
    assert heat["accusation_count"] == 8
    assert heat["score"] > 0


def test_heated_thread_saved(tmp_store):
    packet = save_evidence(_hot_thread(), tmp_store)
    assert packet is not None
    assert packet.kind == "comment_thread"
    assert packet.source_url == "https://www.youtube.com/watch?v=FAKE0001"
    assert packet.creator_handle == "@alpha_creator"
    assert packet.metrics["comment_count"] == 9
    assert os.path.exists(packet.raw_path)
    raw = json.load(open(packet.raw_path, encoding="utf-8"))
    assert len(raw["comments"]) == 9
    assert tmp_store.read_all()[0]["packet_id"] == packet.packet_id


def test_cold_thread_not_saved(tmp_store):
    thread = make_thread([
        make_comment("nice video", comment_id="c1", likes=2),
        make_comment("good one", comment_id="c2", likes=1),
    ])
    assert save_evidence(thread, tmp_store) is None
    assert tmp_store.read_all() == []


def test_accusation_ratio_alone_heats(tmp_store):
    comments = [make_comment("yeh fake hai", comment_id=f"c{i}") for i in range(5)]
    thread = make_thread(comments)
    assert is_heated(thread) is True  # 5/5 accusation ratio >= 0.30
    assert save_evidence(thread, tmp_store) is not None


def test_private_thread_refused_and_nothing_stored(tmp_store):
    thread = make_thread([make_comment("suboot dikhao", comment_id="c1")])
    thread.comments[0].source = "whatsapp_chat"
    with pytest.raises(PrivacyViolation):
        save_evidence(thread, tmp_store)
    assert tmp_store.read_all() == []


def test_story_mention_saved_unconditionally(tmp_store):
    packet = save_story_mention(
        platform="instagram",
        source_url="https://www.instagram.com/stories/fakeuser/123",
        creator_handle="@alpha_creator", mention_of="@beta_creator",
        text="story mein beta ka zikr", store=tmp_store,
    )
    assert packet.kind == "caption"
    assert packet.metrics["mention_of"] == "@beta_creator"
    assert len(tmp_store.read_all()) == 1


def test_story_mention_private_url_refused(tmp_store):
    with pytest.raises(PrivacyViolation):
        save_story_mention(
            platform="instagram", source_url="https://wa.me/921234567890",
            creator_handle="@alpha_creator", mention_of="@beta_creator",
            text="x", store=tmp_store,
        )
