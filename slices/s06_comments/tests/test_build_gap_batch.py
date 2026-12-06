"""Tests for build_gap_batch.py (CLI that writes comment-gap batches).

Loads the script by path (it is a script, not a package module).
Fixtures only: a tiny packets file with fictional ids, tmp out-dirs.
No network, no real data.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

SLICE_DIR = Path(__file__).resolve().parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "build_gap_batch", SLICE_DIR / "build_gap_batch.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _packets_file(tmp_path: Path) -> Path:
    rows = [
        {"platform": "youtube", "creator_handle": "KHABRI 2.0",
         "source_url": "https://www.youtube.com/shorts/FAKE0001AAA",
         "text": "title one"},
        {"platform": "youtube", "creator_handle": "KHABRI 2.0",
         "source_url": "https://www.youtube.com/watch?v=FAKE0002BBB",
         "text": "title two"},
        {"platform": "youtube", "creator_handle": "Mitti Fied",
         "source_url": "https://www.youtube.com/shorts/FAKE0003CCC",
         "text": "title three"},
        {"platform": "news", "creator_handle": "Dawn",
         "source_url": "https://example.com/news/1", "text": "news one"},
    ]
    path = tmp_path / "packets.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return path


def test_cli_builds_one_batch_from_khabri_packets(tmp_path):
    mod = _load_script()
    out_dir = tmp_path / "batches"
    rc = mod.main([
        "--from-packets", str(_packets_file(tmp_path)),
        "--creator", "KHABRI 2.0",
        "--out-dir", str(out_dir),
    ])
    assert rc == 0
    md_files = sorted(out_dir.glob("*.md"))
    json_files = sorted(out_dir.glob("*.json"))
    assert len(md_files) == 1 and len(json_files) == 1
    batch = json.loads(json_files[0].read_text(encoding="utf-8"))
    assert batch["kind"] == "comment_gap"
    assert [i["video_id"] for i in batch["items"]] == [
        "FAKE0001AAA", "FAKE0002BBB"]
    # Only Khabri's own videos are covered; the Mitti Fied video and
    # the news row never appear in a gap batch.
    assert all(i["khabri_covered"] for i in batch["items"])
    assert "FAKE0003CCC" not in md_files[0].read_text(encoding="utf-8")
    assert "WHAT TO CHECK IN THE FIRST 50 COMMENTS" in \
        md_files[0].read_text(encoding="utf-8")


def test_cli_chunks_into_fives(tmp_path):
    mod = _load_script()
    ids = [f"V{i:010d}" for i in range(12)]
    assert all(len(v) == 11 for v in ids)
    out_dir = tmp_path / "batches"
    rc = mod.main(["--video-ids", *ids, "--khabri-covered", *ids,
                   "--out-dir", str(out_dir)])
    assert rc == 0
    assert len(sorted(out_dir.glob("*.md"))) == 3  # 5 + 5 + 2
    first = json.loads(
        (out_dir / "gemini-comment_gap-001.json").read_text(encoding="utf-8"))
    assert len(first["items"]) == 5


def test_cli_rejects_bad_video_id(tmp_path):
    mod = _load_script()
    import pytest
    with pytest.raises(SystemExit):
        mod.main(["--video-ids", "not-an-id",
                  "--out-dir", str(tmp_path / "batches")])
