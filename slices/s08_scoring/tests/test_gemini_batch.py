"""Tests: Gemini Web batch exporter (task 78)."""

import json

import pytest

from s08_scoring.gemini_batch import (
    MAX_BATCH_ITEMS,
    batch_to_markdown,
    bookmark_item,
    build_batches,
    chunk_items,
    comment_gap_item,
    transcript_item,
    write_batch,
)


def _bookmark(item_id="bm-00000001", surface="instagram"):
    return {
        "item_id": item_id,
        "url": "https://www.example.com/reel/alpha001",
        "handle": "creator_alpha",
        "surface": surface,
        "reason": "login wall",
        "enqueued_at": "2026-12-01T08:00:00+00:00",
        "status": "open",
    }


def _items(n, kind="transcript"):
    return [
        transcript_item(f"item-{i}", text=f"transcript text {i}",
                        source_url=f"https://example.invalid/{i}")
        for i in range(n)
    ]


def test_chunk_items_caps_at_five():
    chunks = chunk_items(_items(12))
    assert [len(c) for c in chunks] == [5, 5, 2]
    assert chunk_items([]) == []


def test_chunk_size_above_five_refused():
    with pytest.raises(ValueError):
        chunk_items(_items(3), size=6)


def test_build_batches_numbers_and_kinds():
    batches = build_batches(_items(7), kind="transcription")
    assert len(batches) == 2
    assert batches[0].batch_id == "gemini-transcription-001"
    assert batches[1].batch_id == "gemini-transcription-002"
    assert len(batches[0].items) == 5
    assert len(batches[1].items) == 2
    assert all(b.kind == "transcription" for b in batches)


def test_unknown_batch_kind_refused():
    with pytest.raises(ValueError):
        build_batches(_items(1), kind="summary")


def test_empty_item_refused():
    with pytest.raises(ValueError):
        build_batches([{"item_id": "bad", "text": "", "source_url": ""}], kind="transcription")


def test_comment_gap_item_caps_at_fifty_comments():
    item = comment_gap_item("cg-1", comments=[f"comment {i}" for i in range(60)])
    assert len(item["comments"]) == 50
    batches = build_batches([item], kind="comment_gap")
    assert batches[0].kind == "comment_gap"


def test_batch_to_markdown_is_paste_ready():
    batch = build_batches(_items(2), kind="transcription")[0]
    md = batch_to_markdown(batch)
    assert "gemini-transcription-001" in md
    assert "transcript text 0" in md
    assert "https://example.invalid/1" in md


def test_write_batch_writes_json_and_markdown(tmp_path):
    batch = build_batches(_items(2), kind="transcription")[0]
    paths = write_batch(batch, tmp_path)
    data = json.loads((tmp_path / "gemini-transcription-001.json").read_text(encoding="utf-8"))
    assert data["batch_id"] == "gemini-transcription-001"
    assert len(data["items"]) == 2
    md = (tmp_path / "gemini-transcription-001.md").read_text(encoding="utf-8")
    assert "transcript text 1" in md
    assert paths["json"].endswith(".json") and paths["markdown"].endswith(".md")


def test_max_batch_items_is_five():
    assert MAX_BATCH_ITEMS == 5


def test_bookmark_item_carries_surface_url_and_checklist():
    item = bookmark_item(_bookmark())
    assert item["kind"] == "bookmark"
    assert item["item_id"] == "bm-00000001"
    assert item["source_url"] == "https://www.example.com/reel/alpha001"
    assert item["surface"] == "instagram"
    assert item["handle"] == "creator_alpha"
    assert "login wall" in item["text"]
    # Instagram checklist: caption, reel content, top comments.
    assert "caption" in item["text"]
    assert "reel" in item["text"]


def test_bookmark_item_checklist_varies_by_surface():
    assert "quote posts" in bookmark_item(_bookmark(surface="x"))["text"]
    assert "share count" in bookmark_item(_bookmark(surface="facebook"))["text"]
    generic = bookmark_item(_bookmark(surface="news"))["text"]
    assert "receipts inside it" in generic


def test_bookmark_item_is_a_reading_request_not_captured_content():
    item = bookmark_item(_bookmark())
    # No post text is claimed: the text says what to check, not what it says.
    assert "WHAT TO CHECK" in item["text"]
    assert "login-walled surface" in item["text"]


def test_bookmark_item_without_url_refused():
    with pytest.raises(ValueError):
        bookmark_item({"item_id": "bm-00000001", "url": ""})


def test_bookmark_batches_chunk_at_five():
    items = [bookmark_item(_bookmark(f"bm-{i:08d}")) for i in range(7)]
    batches = build_batches(items, kind="bookmark")
    assert len(batches) == 2
    assert batches[0].batch_id == "gemini-bookmark-001"
    assert [len(b.items) for b in batches] == [5, 2]
    assert all(b.kind == "bookmark" for b in batches)


def test_bookmark_batch_markdown_is_paste_ready(tmp_path):
    batch = build_batches([bookmark_item(_bookmark())], kind="bookmark")[0]
    md = batch_to_markdown(batch)
    assert "gemini-bookmark-001" in md
    assert "https://www.example.com/reel/alpha001" in md
    assert "WHAT TO CHECK" in md
    paths = write_batch(batch, tmp_path)
    data = json.loads((tmp_path / "gemini-bookmark-001.json").read_text(encoding="utf-8"))
    assert data["kind"] == "bookmark"
    assert data["items"][0]["surface"] == "instagram"
