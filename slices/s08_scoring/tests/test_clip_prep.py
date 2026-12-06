"""Tests: clip prep (task 79). Real ffmpeg path runs when ffmpeg exists."""

import hashlib
import shutil
import subprocess

import pytest

from s08_scoring.clip_prep import (
    ClipSegment,
    apply_plan,
    auto_plan_trim,
    detect_silence,
    plan_trim,
    probe_duration,
    segments_from_silence,
    sha256_file,
    strip_clutter,
)

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def _make_tone_clip(tmp_path, name="tone.mp4",
                    parts=(("tone", 3, 440), ("silence", 3, 0), ("tone", 4, 880))):
    """Real clip with tone/silence blocks: (kind, seconds, freq) per part.

    Default is 3s 440Hz tone, 3s digital silence, 4s 880Hz tone — the
    silence the detector must find is exactly the middle 3–6s.
    """
    src = tmp_path / name
    total = sum(d for _, d, _ in parts)
    inputs = []
    audio_inputs = []
    for i, (kind, dur, freq) in enumerate(parts):
        if kind == "tone":
            inputs += ["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}"]
        else:
            inputs += ["-f", "lavfi", "-i", f"aevalsrc=0:duration={dur}"]
        audio_inputs.append(f"[{i}:a]")
    cmd = [FFMPEG, "-y", "-v", "error"] + inputs + [
        "-f", "lavfi", "-i",
        f"testsrc=duration={total}:size=128x128:rate=10",
        "-filter_complex",
        "".join(audio_inputs) + f"concat=n={len(parts)}:v=0:a=1[a]",
        "-map", f"{len(parts)}:v", "-map", "[a]",
        "-t", str(total), "-c:v", "mpeg4", "-c:a", "aac", str(src),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"could not generate fixture video: {result.stderr[-200:]}")
    return str(src)


def _make_source(tmp_path, name="src.mp4", duration=3):
    src = tmp_path / name
    cmd = [
        FFMPEG, "-y", "-f", "lavfi", "-i",
        f"testsrc=duration={duration}:size=128x128:rate=10",
        "-c:v", "mpeg4", "-pix_fmt", "yuv420p", str(src),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        pytest.skip(f"could not generate fixture video: {result.stderr[-200:]}")
    return str(src)


def test_segment_validation():
    with pytest.raises(ValueError):
        ClipSegment(2.0, 1.0)
    with pytest.raises(ValueError):
        ClipSegment(0.0, 1.0, label="weird")


def test_strip_clutter_merges_adjacent_keeps():
    segments = [
        ClipSegment(0.0, 1.0, "keep"),
        ClipSegment(1.05, 2.0, "keep"),   # 0.05s gap -> merges
        ClipSegment(2.0, 3.0, "silence"),
        ClipSegment(3.0, 4.0, "keep"),
        ClipSegment(4.0, 4.5, "clutter"),
    ]
    keep, removed = strip_clutter(segments)
    assert [(s.start_s, s.end_s) for s in keep] == [(0.0, 2.0), (3.0, 4.0)]
    assert [(s.start_s, s.end_s) for s in removed] == [(2.0, 3.0), (4.0, 4.5)]


def test_plan_refuses_to_overwrite_original(tmp_path):
    src = str(tmp_path / "src.mp4")
    with pytest.raises(ValueError):
        plan_trim(src, [ClipSegment(0.0, 1.0)], out_path=src)


def test_plan_refuses_all_clutter(tmp_path):
    with pytest.raises(ValueError):
        plan_trim(str(tmp_path / "src.mp4"),
                  [ClipSegment(0.0, 1.0, "silence")],
                  out_path=str(tmp_path / "out.mp4"))


def test_plan_records_original_sha(tmp_path):
    src = tmp_path / "orig.bin"
    src.write_bytes(b"fake-original-bytes")
    plan = plan_trim(str(src), [ClipSegment(0.0, 1.0)],
                     out_path=str(tmp_path / "out.mp4"))
    assert plan.original_sha256 == hashlib.sha256(b"fake-original-bytes").hexdigest()
    assert plan.keep_segments[0].start_s == 0.0


def test_plan_without_existing_original_has_no_sha(tmp_path):
    plan = plan_trim(str(tmp_path / "missing.mp4"), [ClipSegment(0.0, 1.0)],
                     out_path=str(tmp_path / "out.mp4"))
    assert plan.original_sha256 is None
    assert "ffmpeg" in plan.ffmpeg_cmd


def test_apply_without_ffmpeg_writes_command_file(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    src = tmp_path / "orig.bin"
    src.write_bytes(b"fake-original-bytes")
    plan = plan_trim(str(src), [ClipSegment(0.0, 1.0)],
                     out_path=str(tmp_path / "out.mp4"))
    assert plan.ffmpeg_available is False
    result = apply_plan(plan)
    assert result["status"] == "planned"
    cmd_text = (tmp_path / "out.mp4.cmd.txt").read_text(encoding="utf-8")
    assert "ffmpeg" in cmd_text and "out.mp4" in cmd_text
    assert not (tmp_path / "out.mp4").exists()  # never fakes an output file


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_apply_with_ffmpeg_trims_and_preserves_original(tmp_path):
    src = _make_source(tmp_path)
    sha_before = sha256_file(src)
    plan = plan_trim(
        src,
        [ClipSegment(0.5, 1.5, "keep"),
         ClipSegment(1.5, 2.0, "silence"),
         ClipSegment(2.0, 2.5, "keep")],
        out_path=str(tmp_path / "out.mp4"),
    )
    assert plan.ffmpeg_available is True
    assert len(plan.keep_segments) == 2
    result = apply_plan(plan)
    assert result["status"] == "done"
    assert result["exists"] is True
    assert result["original_sha256_after"] == sha_before
    assert sha256_file(src) == sha_before  # original untouched


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_apply_single_segment_trim(tmp_path):
    src = _make_source(tmp_path)
    sha_before = sha256_file(src)
    plan = plan_trim(src, [ClipSegment(0.2, 1.2, "keep")],
                     out_path=str(tmp_path / "out.mp4"))
    result = apply_plan(plan)
    assert result["status"] == "done"
    assert (tmp_path / "out.mp4").exists()
    assert sha256_file(src) == sha_before


# --- Task 79: automatic silence detection (real ffmpeg) -----------------


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_detect_silence_finds_generated_gap(tmp_path):
    src = _make_tone_clip(tmp_path)  # tone 0-3s, silence 3-6s, tone 6-10s
    assert probe_duration(src) == pytest.approx(10.0, abs=0.05)
    ranges = detect_silence(src, noise_db=-30.0, min_duration=0.5)
    assert len(ranges) == 1
    start, end = ranges[0]
    assert start == pytest.approx(3.0, abs=0.15)
    assert end == pytest.approx(6.0, abs=0.15)


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_segments_from_silence_keeps_sound_only(tmp_path):
    src = _make_tone_clip(tmp_path)
    segments = segments_from_silence(src)
    assert [(s.start_s, s.end_s, s.label) for s in segments] == [
        (pytest.approx(0.0, abs=0.15), pytest.approx(3.0, abs=0.15), "keep"),
        (pytest.approx(3.0, abs=0.15), pytest.approx(6.0, abs=0.15), "silence"),
        (pytest.approx(6.0, abs=0.15), pytest.approx(10.0, abs=0.15), "keep"),
    ]


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_auto_plan_trim_trims_silence_and_preserves_original(tmp_path):
    src = _make_tone_clip(tmp_path)
    sha_before = sha256_file(src)
    plan = auto_plan_trim(src, str(tmp_path / "out.mp4"))
    assert plan.silence_ranges and len(plan.silence_ranges) == 1
    assert [round(s.start_s, 1) for s in plan.keep_segments] == [0.0, 6.0]
    result = apply_plan(plan)
    assert result["status"] == "done"
    assert result["exists"] is True
    assert sha256_file(src) == sha_before
    assert result["original_sha256_after"] == sha_before
    out_dur = probe_duration(str(tmp_path / "out.mp4"))
    assert out_dur == pytest.approx(7.0, abs=0.5)  # 3s + 4s kept


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_detect_silence_trailing_gap_closed_at_duration(tmp_path):
    src = _make_tone_clip(
        tmp_path, parts=(("tone", 3, 440), ("silence", 3, 0)))
    ranges = detect_silence(src, duration=6.0)
    assert len(ranges) == 1
    assert ranges[0][0] == pytest.approx(3.0, abs=0.15)
    assert ranges[0][1] == pytest.approx(6.0, abs=0.15)


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_detect_silence_all_tone_finds_nothing(tmp_path):
    src = _make_tone_clip(
        tmp_path, parts=(("tone", 3, 440), ("tone", 3, 880)))
    assert detect_silence(src) == []
    segments = segments_from_silence(src)
    assert len(segments) == 1 and segments[0].label == "keep"
    assert segments[0].start_s == 0.0
    assert segments[0].end_s == pytest.approx(6.0, abs=0.15)


@pytest.mark.skipif(FFMPEG is None, reason="ffmpeg not installed")
def test_detect_silence_without_ffmpeg_raises(tmp_path):
    src = _make_source(tmp_path)  # real file, so duration probes succeed
    with pytest.raises(RuntimeError, match="ffmpeg not found"):
        detect_silence(src, ffmpeg_path="definitely-not-ffmpeg")
    with pytest.raises(RuntimeError, match="ffmpeg not found"):
        auto_plan_trim(src, str(tmp_path / "out.mp4"),
                       ffmpeg_path="definitely-not-ffmpeg")
