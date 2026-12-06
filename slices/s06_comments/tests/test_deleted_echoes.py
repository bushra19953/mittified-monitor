"""Tests for deleted_echoes.py (task 53)."""

import pytest

from s06_comments.comment_models import DeletedEcho
from s06_comments.deleted_echoes import (
    classify_echo,
    detect_deleted_posts,
    echo_signals,
    orphan_echoes,
)
from s06_comments.privacy import PrivacyViolation

PRIOR = [
    {"post_id": "FAKE0001", "post_url": "https://www.youtube.com/watch?v=FAKE0001",
     "last_seen_at": "2026-12-01T08:00:00+00:00"},
    {"post_id": "FAKE0002", "post_url": "https://www.youtube.com/watch?v=FAKE0002",
     "last_seen_at": "2026-12-01T08:00:00+00:00"},
]


def _echo(echo_id, text, ref, *, platform="x", kind="mention"):
    return DeletedEcho(
        echo_id=echo_id, platform=platform,
        source_url="https://x.com/fakeuser/status/999",
        text=text, references_post_id=ref, kind=kind,
        captured_at="2026-12-01T12:00:00+00:00",
    )


def test_deleted_post_with_echoes():
    current = [PRIOR[1]]
    echoes = [
        _echo("e1", "video delete kar di, screenshot hai mere paas", "FAKE0001",
              kind="screenshot_repost"),
        _echo("e2", "wapis lao video, dobara upload karo", "FAKE0001",
              kind="comment_demand"),
    ]
    found = detect_deleted_posts(PRIOR, current, echoes)
    assert len(found) == 1
    d = found[0]
    assert d.post_id == "FAKE0001"
    assert d.echo_count == 2
    assert d.demand_count == 1
    assert d.backlash_score == 3.5  # 2 echoes + 1.0 demand + 0.5 screenshot


def test_still_visible_post_not_deleted():
    current = list(PRIOR)
    echoes = [_echo("e1", "video delete kar di", "FAKE0001")]
    assert detect_deleted_posts(PRIOR, current, echoes) == []


def test_vanished_without_echoes_is_not_a_deletion():
    # Silence alone is never claimed as a deletion.
    assert detect_deleted_posts(PRIOR, [], []) == []


def test_echo_classification():
    assert classify_echo(_echo("e1", "screenshot le liya tha", "FAKE0001",
                               kind="screenshot_repost")) == "screenshot_repost"
    assert classify_echo(_echo("e2", "wapis lao dobara upload karo", "FAKE0001",
                               kind="comment_demand")) == "comment_demand"
    assert classify_echo(_echo("e3", "video delete kar di", "FAKE0001")) == "mention"


def test_echo_signals_aggregate():
    echoes = [
        _echo("e1", "screenshot hai", "FAKE0001", kind="screenshot_repost"),
        _echo("e2", "wapis lao", "FAKE0001", kind="comment_demand"),
        _echo("e3", "kahan gaya video", "FAKE0001"),
    ]
    signals = echo_signals(echoes)
    assert signals["screenshot_repost"] == 1
    # e2 ("wapis lao") and e3 ("kahan gaya video") are both demands.
    assert signals["comment_demand"] == 2
    assert signals["total"] == 3


def test_orphan_echoes_listed_not_claimed():
    echoes = [_echo("e1", "video delete kar di", "FAKE9999")]
    orphans = orphan_echoes(PRIOR, echoes)
    assert len(orphans) == 1
    assert orphans[0].echo_id == "e1"
    # And it produces no deletion claim.
    assert detect_deleted_posts(PRIOR, [], echoes) == []


def test_private_echo_source_refused():
    bad = DeletedEcho(
        echo_id="e9", platform="x", source_url="https://wa.me/921234567890",
        text="video delete kar di", references_post_id="FAKE0001",
        captured_at="2026-12-01T12:00:00+00:00",
    )
    with pytest.raises(PrivacyViolation):
        detect_deleted_posts(PRIOR, [PRIOR[1]], [bad])
