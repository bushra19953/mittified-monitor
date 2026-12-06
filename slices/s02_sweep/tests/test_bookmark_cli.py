"""Tests: human-side bookmark CLI (tasks 4, 12, 99).

Fixture-only: fictional URLs/handles in a tmp data dir. No network,
no logins, no real handles.
"""

import pytest

from bookmark_cli import (
    SURFACES,
    WALLED_SURFACES,
    enqueue_bookmark,
    list_open,
    main,
    resolve_bookmark,
    validate_bookmark,
)
from fallback import BookmarkQueue

URL = "https://www.example.com/reel/alpha001"


def test_validate_accepts_walled_surfaces():
    for surface in WALLED_SURFACES:
        validate_bookmark(URL, "creator_alpha", surface, "login wall")


def test_validate_rejects_bad_url_handle_surface_reason():
    with pytest.raises(ValueError):
        validate_bookmark("not-a-url", "creator_alpha", "x", "login wall")
    with pytest.raises(ValueError):
        validate_bookmark("ftp://example.com/x", "creator_alpha", "x",
                          "login wall")
    with pytest.raises(ValueError):
        validate_bookmark(URL, "", "x", "login wall")
    with pytest.raises(ValueError):
        validate_bookmark(URL, "creator_alpha", "myspace", "login wall")
    with pytest.raises(ValueError):
        validate_bookmark(URL, "creator_alpha", "x", "")


def test_enqueue_then_list_round_trip(tmp_path):
    base = str(tmp_path)
    item = enqueue_bookmark(base, URL, "creator_alpha", "instagram",
                            "login wall")
    assert item["status"] == "open"
    assert item["surface"] == "instagram"
    items = list_open(base)
    assert len(items) == 1
    assert items[0]["url"] == URL
    assert items[0]["handle"] == "creator_alpha"
    # The queue file is the same store the pipeline reads.
    assert len(BookmarkQueue(base=base).open_items()) == 1


def test_surface_is_lowercased(tmp_path):
    item = enqueue_bookmark(str(tmp_path), URL, "creator_alpha",
                            "Instagram", "login wall")
    assert item["surface"] == "instagram"


def test_resolve_removes_from_open_list(tmp_path):
    base = str(tmp_path)
    item = enqueue_bookmark(base, URL, "creator_alpha", "x", "login wall")
    resolve_bookmark(base, item["item_id"], note="checked by hand")
    assert list_open(base) == []


def test_main_enqueue_list_resolve(capsys, tmp_path):
    base = str(tmp_path)
    assert main(["--base", base, "enqueue", "--url", URL,
                 "--handle", "creator_alpha", "--surface", "facebook",
                 "--reason", "login wall"]) == 0
    assert main(["--base", base, "list"]) == 0
    out = capsys.readouterr().out
    assert URL in out and "facebook" in out
    item_id = list_open(base)[0]["item_id"]
    assert main(["--base", base, "resolve", "--item-id", item_id,
                 "--note", "read"]) == 0
    assert list_open(base) == []


def test_main_enqueue_rejects_bad_url(tmp_path):
    assert main(["--base", str(tmp_path), "enqueue", "--url", "notaurl",
                 "--handle", "creator_alpha", "--surface", "x",
                 "--reason", "login wall"]) == 2


def test_main_record_unknown_item_is_error(tmp_path):
    # 'record' needs s08; an unknown item id must fail before any write.
    assert main(["--base", str(tmp_path), "record", "--item-id",
                 "bm-00000000", "--verdict", "confirmed",
                 "--summary", "something", "--submitted-by", "zubair"]) == 2


def test_walled_surfaces_are_the_expected_three():
    assert set(WALLED_SURFACES) == {"instagram", "x", "facebook"}
    assert set(WALLED_SURFACES) <= set(SURFACES)
