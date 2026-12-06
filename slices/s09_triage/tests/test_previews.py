"""Tests for inline previews + background preload (tasks 88, 89)."""

from __future__ import annotations

import os
import time

import pytest

from s09_triage import cards as cards_mod
from s09_triage import previews as prev_mod
from s09_triage import queue as queue_mod


def _package(data_dir, lead_id):
    lead = queue_mod.load_leads(data_dir)[lead_id]
    return lead, cards_mod.package_lead(lead, queue_mod.load_packets(data_dir))


def test_preview_from_cached_clip_file(data_dir, tmp_path):
    lead, package = _package(data_dir, "lead-001")
    preview_dir = os.path.join(data_dir, "previews")
    os.makedirs(preview_dir)
    clip_path = os.path.join(preview_dir, "lead-001.mp4")
    with open(clip_path, "wb") as f:
        f.write(b"fake clip bytes")
    preview = prev_mod.build_preview(lead, package.primary, base=data_dir)
    assert preview.kind == "clip"
    assert preview.ready is True
    assert preview.local_path == clip_path


def test_preview_from_text_excerpt_when_no_local_clip(data_dir):
    lead, package = _package(data_dir, "lead-001")
    preview = prev_mod.build_preview(lead, package.primary, base=data_dir)
    assert preview.kind == "post"  # primary packet is a youtube clip packet
    assert preview.ready is True
    assert "Fixture clip" in preview.text
    assert "no local clip cached yet" in preview.note
    assert preview.local_path == ""


def test_preview_news_kind_for_news_packet(data_dir):
    lead, package = _package(data_dir, "lead-002")
    preview = prev_mod.build_preview(lead, package.primary, base=data_dir)
    assert preview.kind == "post"
    assert preview.ready is True


def test_preview_missing_evidence_when_nothing_captured(data_dir):
    lead, package = _package(data_dir, "lead-006")
    preview = prev_mod.build_preview(lead, package.primary, base=data_dir)
    assert preview.kind == "none"
    assert preview.ready is False
    assert "[MISSING_EVIDENCE]" in preview.note


def test_open_preview_local_refuses_missing_file(tmp_path):
    assert prev_mod.open_preview_local(str(tmp_path / "nope.mp4")) is False
    assert prev_mod.open_preview_local("") is False


def test_preloader_prefetches_in_background(data_dir):
    lead, package = _package(data_dir, "lead-001")
    preloader = prev_mod.Preloader(base=data_dir)
    try:
        preloader.prefetch(lead, package.primary)
        deadline = time.time() + 5
        got = None
        while time.time() < deadline:
            got = preloader._cache.get(lead.lead_id)
            if got is not None:
                break
            time.sleep(0.05)
        assert got is not None
        assert got.ready is True
        assert got.lead_id == "lead-001"
        # get() returns the cached object without rebuilding.
        assert preloader.get(lead, package.primary) is got
    finally:
        preloader.stop()


def test_preloader_get_builds_synchronously_on_miss(data_dir):
    lead, package = _package(data_dir, "lead-002")
    preloader = prev_mod.Preloader(base=data_dir)
    try:
        preview = preloader.get(lead, package.primary)
        assert preview.ready is True
        assert preview.lead_id == "lead-002"
    finally:
        preloader.stop()


def test_preloader_never_blocks_on_slow_builds(data_dir):
    # Prefetching many leads must return immediately (daemon thread).
    preloader = prev_mod.Preloader(base=data_dir)
    try:
        started = time.monotonic()
        for lead_id in ("lead-001", "lead-002", "lead-003", "lead-007"):
            lead, package = _package(data_dir, lead_id)
            preloader.prefetch(lead, package.primary)
        assert time.monotonic() - started < 2.0
    finally:
        preloader.stop()


# --- Task 88 filmstrip (ffmpeg frame-strip, inline clip viewing) ---------

def _make_clip(tmp_path, name="clip.mp4", seconds=6):
    """A real 6s test-pattern clip, via the system ffmpeg."""
    import shutil
    import subprocess

    import pytest

    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH (filmstrip needs it)")
    out = str(tmp_path / name)
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x180:rate=10",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", out],
        check=True, timeout=60)
    return out


def test_clip_duration_seconds(tmp_path):
    clip = _make_clip(tmp_path)
    assert prev_mod.clip_duration_seconds(clip) == pytest.approx(6.0, abs=0.6)
    assert prev_mod.clip_duration_seconds(str(tmp_path / "nope.mp4")) is None


def test_filmstrip_extracts_frames_with_timestamps(tmp_path):
    clip = _make_clip(tmp_path)
    frames = prev_mod.extract_filmstrip(clip, out_dir=str(tmp_path / "strip"))
    assert len(frames) == prev_mod.FILMSTRIP_FRAMES == 6
    stamps = [f["timestamp_seconds"] for f in frames]
    assert stamps == sorted(stamps)
    assert stamps[0] > 0 and stamps[-1] < 6.0
    for i, frame in enumerate(frames):
        assert frame["index"] == i and frame["total"] == 6
        assert os.path.isfile(frame["frame_path"])
        assert os.path.getsize(frame["frame_path"]) > 0
        assert frame["frame_path"].endswith(".png")
    assert prev_mod.filmstrip_label(frames[0]).startswith("Frame 1/6 · 0:")
    # Second call reuses the cached frames (same paths, no re-decode).
    again = prev_mod.extract_filmstrip(clip, out_dir=str(tmp_path / "strip"))
    assert [f["frame_path"] for f in again] == [f["frame_path"] for f in frames]


def test_filmstrip_empty_when_clip_missing_or_ffmpeg_missing(tmp_path):
    assert prev_mod.extract_filmstrip(str(tmp_path / "nope.mp4")) == []
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"not a video")
    assert prev_mod.extract_filmstrip(str(fake)) == []
