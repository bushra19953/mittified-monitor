"""Tests: s08-side bookmark queue reader (tasks 12, 78).

Fixture-only: fictional bookmarks in a tmp data dir. No network.
"""

from s02_sweep.fallback import BookmarkQueue
from s08_scoring.bookmarks import _open_from_store, open_bookmarks, resolve_bookmark

URL = "https://www.example.com/reel/alpha001"


def _enqueue(base, url=URL, handle="creator_alpha", surface="instagram",
             reason="login wall"):
    return BookmarkQueue(base=base).enqueue(url, handle, surface, reason)


def test_open_bookmarks_returns_open_only(tmp_path):
    base = str(tmp_path)
    first = _enqueue(base)
    _enqueue(base, URL + "2", "creator_beta", "x", "login wall")
    resolve_bookmark(base, first["item_id"], note="checked")
    remaining = open_bookmarks(base)
    assert len(remaining) == 1
    assert remaining[0]["handle"] == "creator_beta"
    assert remaining[0]["surface"] == "x"


def test_open_bookmarks_empty_dir(tmp_path):
    assert open_bookmarks(str(tmp_path)) == []


def test_direct_store_fallback_matches_queue(tmp_path):
    base = str(tmp_path)
    item = _enqueue(base)
    resolve_bookmark(base, item["item_id"])
    _enqueue(base, URL + "2", "creator_beta", "facebook", "login wall")
    # Same semantics without importing s02.
    assert [b["handle"] for b in _open_from_store(base)] == ["creator_beta"]


def test_resolve_bookmark_fallback_path_writes_resolution(tmp_path, monkeypatch):
    base = str(tmp_path)
    item = _enqueue(base)
    # Force the direct-store path (s02 not importable).
    import s08_scoring.bookmarks as bookmarks_mod

    monkeypatch.setattr(bookmarks_mod, "_queue_via_s02", lambda base: None)
    resolve_bookmark(base, item["item_id"], note="checked by hand")
    assert open_bookmarks(base) == []
