"""Tests for ban_risk.py — task 4 (hard ban-risk ceiling)."""

import pytest
from ban_risk import (
    BanRiskCeiling,
    BookmarkQueue,
    classify_demand,
    mirror_candidates,
)


def test_classify_ok():
    assert classify_demand() == "ok"


def test_classify_login_wall():
    assert classify_demand(requires_login=True) == "login_wall"
    assert classify_demand(response_class="login_wall") == "login_wall"


def test_classify_paid_proxy_and_tool():
    assert classify_demand(requires_paid_proxy=True) == "paid_proxy"
    assert classify_demand(requires_paid_tool=True) == "paid_tool"
    assert classify_demand(requires_api_key=True) == "paid_tool"


def test_classify_captcha():
    assert classify_demand(captcha=True) == "captcha"
    assert classify_demand(response_class="captcha") == "captcha"


def test_ok_surface_allowed():
    ceiling = BanRiskCeiling()
    decision = ceiling.evaluate("youtube", "ok")
    assert decision.allowed is True
    assert decision.blocked_reason == ""


def test_login_wall_dropped_with_reason_and_bookmark_fallback():
    ceiling = BanRiskCeiling()
    decision = ceiling.evaluate("instagram", "login_wall")
    assert decision.allowed is False
    assert "login_wall" in decision.blocked_reason
    assert decision.fallback == "manual_bookmark_queue"


def test_paid_proxy_dropped():
    decision = BanRiskCeiling().evaluate("x", "paid_proxy")
    assert decision.allowed is False
    assert "paid_proxy" in decision.blocked_reason


def test_captcha_dropped_to_mirror():
    decision = BanRiskCeiling().evaluate("tiktok", "captcha")
    assert decision.allowed is False
    assert decision.fallback == "cross_platform_mirror"


def test_drop_surface_queues_bookmark():
    queue = BookmarkQueue()
    ceiling = BanRiskCeiling(bookmarks=queue)
    decision = ceiling.drop_surface("instagram", "login_wall",
                                    source_url="https://example.invalid/p/1")
    assert decision.allowed is False
    pending = queue.pending()
    assert len(pending) == 1
    assert pending[0]["url"] == "https://example.invalid/p/1"
    assert pending[0]["platform"] == "instagram"


def test_bookmark_queue_add_pending_resolve():
    queue = BookmarkQueue()
    queue.add("https://example.invalid/a", "news", "login wall")
    queue.add("https://example.invalid/b", "x", "paid proxy")
    assert len(queue.pending()) == 2
    queue.resolve("https://example.invalid/a", note="checked by hand")
    pending = queue.pending()
    assert len(pending) == 1
    assert pending[0]["url"] == "https://example.invalid/b"


def test_bookmark_queue_rejects_non_http_url():
    with pytest.raises(ValueError):
        BookmarkQueue().add("ftp://example.invalid/x", "news", "reason")


def test_mirror_candidates_are_cross_platform():
    assert "youtube_shorts_reposts" in mirror_candidates("tiktok")
    assert mirror_candidates("news")
