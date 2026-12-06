"""Task 12 tests — mirror fallback + manual bookmark queue."""

from fallback import BookmarkQueue, FallbackResolver

URL = "https://www.example.com/watch?v=alpha001"


def test_rate_cap_uses_configured_mirror():
    resolver = FallbackResolver(
        {"youtube": ["https://www.example.com/rss/alpha"]})
    action = resolver.resolve("youtube", "rate_cap", URL)
    assert action.kind == "mirror"
    assert action.target == "https://www.example.com/rss/alpha"


def test_rate_cap_without_mirror_queues_bookmark():
    resolver = FallbackResolver({})
    action = resolver.resolve("x", "rate_cap", URL)
    assert action.kind == "bookmark"
    assert action.target == URL


def test_login_wall_never_uses_mirror():
    resolver = FallbackResolver(
        {"instagram": ["https://www.example.com/mirror/ig"]})
    action = resolver.resolve("instagram", "login_wall", URL)
    assert action.kind == "bookmark"
    assert "login wall" in action.reason
    assert action.target == URL  # human checks it, no bypass


def test_captcha_and_blank_fall_back_like_rate_cap():
    resolver = FallbackResolver({"tiktok": ["https://www.example.com/rss/tt"]})
    for signal in ("captcha", "blank_response", "layout_break"):
        assert resolver.resolve("tiktok", signal, URL).kind == "mirror"


def test_unknown_signal_drops_without_retry():
    action = FallbackResolver({}).resolve("news", "weird_signal", URL)
    assert action.kind == "drop"


def test_bookmark_queue_round_trip(tmp_path):
    queue = BookmarkQueue(base=str(tmp_path))
    item = queue.enqueue(URL, "creator_alpha", "youtube",
                         "rate cap, no mirror", now="2026-12-01T08:00:00+00:00")
    assert item["status"] == "open"
    assert len(queue.open_items()) == 1
    queue.resolve(item["item_id"], note="checked by hand",
                  now="2026-12-01T09:00:00+00:00")
    assert queue.open_items() == []


def test_bookmark_queue_keeps_unresolved_items(tmp_path):
    queue = BookmarkQueue(base=str(tmp_path))
    first = queue.enqueue(URL, "creator_alpha", "youtube", "r1")
    queue.enqueue(URL + "2", "creator_beta", "x", "r2")
    queue.resolve(first["item_id"])
    remaining = queue.open_items()
    assert len(remaining) == 1
    assert remaining[0]["handle"] == "creator_beta"
