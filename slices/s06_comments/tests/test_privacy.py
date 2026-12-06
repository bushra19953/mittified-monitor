"""Tests for privacy.py (task 59) — the strict privacy gate."""

import pytest

from s06_comments.comment_models import ManualTip
from s06_comments.privacy import (
    PrivacyViolation,
    check_comment_public,
    check_public_source,
    check_thread_public,
    submit_manual_tip,
)
from conftest import make_comment, make_thread


def test_public_youtube_passes():
    check_public_source(platform="youtube",
                        source_url="https://www.youtube.com/watch?v=FAKE0001")


def test_every_public_platform_passes():
    for platform in ("youtube", "instagram", "x", "facebook", "tiktok", "news"):
        check_public_source(platform=platform, source_url="https://example.com/p1")


def test_whatsapp_source_kind_refused():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="x", source_kind="whatsapp_chat")
    assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_dm_source_kind_refused():
    for kind in ("dm", "direct_message", "private_message", "closed_group",
                 "private_group", "secret_group"):
        with pytest.raises(PrivacyViolation) as exc:
            check_public_source(platform="instagram", source_kind=kind)
        assert exc.value.blocked_reason == "PRIVATE_SOURCE"


def test_whatsapp_url_refused():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="x", source_url="https://wa.me/921234567890")
    assert exc.value.blocked_reason == "PRIVATE_URL"


def test_instagram_direct_url_refused():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="instagram",
                            source_url="https://www.instagram.com/direct/inbox/")
    assert exc.value.blocked_reason == "PRIVATE_URL"


def test_unknown_platform_refused():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="signal", source_url="https://example.com")
    assert exc.value.blocked_reason == "NOT_PUBLIC_PLATFORM"


def test_unknown_source_kind_refused_not_guessed():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="youtube", source_kind="maybe_public")
    assert exc.value.blocked_reason == "UNKNOWN_SOURCE_KIND"


def test_private_origin_note_refused():
    with pytest.raises(PrivacyViolation) as exc:
        check_public_source(platform="x", origin_note="forwarded from a WhatsApp group")
    assert exc.value.blocked_reason == "PRIVATE_ORIGIN"


def test_comment_gate_uses_comment_source():
    bad = make_comment("suboot dikhao", source="whatsapp_chat")
    with pytest.raises(PrivacyViolation):
        check_comment_public(bad)
    good = make_comment("suboot dikhao")
    check_comment_public(good)  # no raise


def test_thread_gate_checks_every_comment():
    thread = make_thread([
        make_comment("nice video"),
        make_comment("suboot dikhao", source="closed_group"),
    ])
    with pytest.raises(PrivacyViolation):
        check_thread_public(thread)


def test_manual_tip_accepted_with_provenance():
    tip = submit_manual_tip(
        tip_id="tip-1", text="A fan says a clip was deleted.",
        source_url="https://www.youtube.com/watch?v=FAKE0002",
        submitted_by="zubair", origin_note="fan emailed the tip",
    )
    assert isinstance(tip, ManualTip)
    assert tip.origin_private is False
    assert tip.blocked_reason == ""


def test_manual_tip_from_private_origin_flagged_not_rejected():
    tip = submit_manual_tip(
        tip_id="tip-2", text="Screenshot from a chat.",
        source_url="https://wa.me/921234567890",
        submitted_by="zubair", origin_note="forwarded from a WhatsApp chat",
    )
    assert tip.origin_private is True
    assert tip.blocked_reason == "PRIVATE_ORIGIN_MANUAL_ONLY"


def test_manual_tip_without_submitter_refused():
    with pytest.raises(PrivacyViolation) as exc:
        submit_manual_tip(tip_id="tip-3", text="x", submitted_by="",
                          origin_note="fan emailed it")
    assert exc.value.blocked_reason == "MISSING_TIP_PROVENANCE"


def test_manual_tip_without_origin_note_refused():
    with pytest.raises(PrivacyViolation) as exc:
        submit_manual_tip(tip_id="tip-4", text="x", submitted_by="zubair",
                          origin_note="")
    assert exc.value.blocked_reason == "MISSING_TIP_PROVENANCE"
