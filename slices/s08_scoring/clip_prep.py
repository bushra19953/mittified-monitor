"""Clip prep for 1D handoff (SOP task 79).

Strips platform clutter and dead silence from evidence clips while the
untouched original is preserved for verification (cf. task 20 raw backup).

Rules enforced here:
  - The original file is NEVER modified or overwritten: the working copy
    always goes to a different path, and the original's sha256 is recorded
    before and after and must match.
  - Clutter/silence segments are removed from the keep-list; adjacent
    kept ranges are merged.
  - Trimming itself runs through ffmpeg when it is installed. When ffmpeg
    is absent (e.g. a fresh Windows machine), no fake output is produced:
    the plan plus the exact ffmpeg command are written to ``<out>.cmd.txt``
    for the operator to run. Status is always explicit: "done" or
    "planned".

No network. No re-encode quality claims beyond ``-c copy`` segment
extraction (fast, keyframe-aligned); exact frame-accurate cuts are a
later ffmpeg-filter pass, not silently pretended here.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

MERGE_GAP_SECONDS = 0.1


@dataclass
class ClipSegment:
    start_s: float
    end_s: float
    label: str = "keep"  # keep | clutter | silence

    def __post_init__(self) -> None:
        if not 0.0 <= self.start_s < self.end_s:
            raise ValueError(
                f"segment needs 0 <= start_s < end_s, got {self.start_s} / {self.end_s}"
            )
        if self.label not in ("keep", "clutter", "silence"):
            raise ValueError(f"unknown segment label: {self.label!r}")


@dataclass
class TrimPlan:
    original_path: str
    original_sha256: str | None  # None when the original file is absent
    keep_segments: list = field(default_factory=list)
    removed_segments: list = field(default_factory=list)
    out_path: str = ""
    ffmpeg_available: bool = False
    ffmpeg_cmd: str = ""

    def to_dict(self) -> dict:
        return {
            "original_path": self.original_path,
            "original_sha256": self.original_sha256,
            "keep_segments": [
                {"start_s": s.start_s, "end_s": s.end_s, "label": s.label}
                for s in self.keep_segments
            ],
            "removed_segments": [
                {"start_s": s.start_s, "end_s": s.end_s, "label": s.label}
                for s in self.removed_segments
            ],
            "out_path": self.out_path,
            "ffmpeg_available": self.ffmpeg_available,
            "ffmpeg_cmd": self.ffmpeg_cmd,
        }


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def strip_clutter(segments: list[ClipSegment]) -> tuple[list[ClipSegment], list[ClipSegment]]:
    """Drop clutter/silence, merge adjacent kept ranges.

    Returns (keep_segments, removed_segments), both time-ordered.
    """
    kept = sorted(
        (s for s in segments if s.label == "keep"), key=lambda s: s.start_s
    )
    removed = sorted(
        (s for s in segments if s.label != "keep"), key=lambda s: s.start_s
    )
    merged: list[ClipSegment] = []
    for segment in kept:
        if merged and segment.start_s - merged[-1].end_s <= MERGE_GAP_SECONDS:
            merged[-1] = ClipSegment(
                merged[-1].start_s, max(merged[-1].end_s, segment.end_s), "keep"
            )
        else:
            merged.append(ClipSegment(segment.start_s, segment.end_s, "keep"))
    return merged, removed


def _single_cmd(ffmpeg: str, src: str, start: float, end: float, out: str) -> list[str]:
    return [
        ffmpeg, "-y", "-ss", f"{start}", "-to", f"{end}",
        "-i", src, "-c", "copy", out,
    ]


def plan_trim(
    original_path: str,
    segments: list[ClipSegment],
    out_path: str,
    ffmpeg_path: str = "ffmpeg",
) -> TrimPlan:
    """Build a trim plan. Never touches the original file."""
    if os.path.abspath(out_path) == os.path.abspath(original_path):
        raise ValueError("out_path must differ from original_path (original is never overwritten)")
    keep, removed = strip_clutter(segments)
    if not keep:
        raise ValueError("nothing to keep: all segments are clutter/silence")
    sha = sha256_file(original_path) if os.path.exists(original_path) else None
    ffmpeg = shutil.which(ffmpeg_path) or ""
    if len(keep) == 1:
        seg = keep[0]
        cmd = " ".join(
            _single_cmd(ffmpeg or ffmpeg_path, original_path, seg.start_s, seg.end_s, out_path)
        )
    else:
        steps = []
        for i, seg in enumerate(keep):
            steps.append(
                " ".join(
                    _single_cmd(
                        ffmpeg or ffmpeg_path, original_path,
                        seg.start_s, seg.end_s, f"part{i}.mp4",
                    )
                )
            )
        steps.append(
            f"{ffmpeg or ffmpeg_path} -y -f concat -safe 0 -i concat_list.txt -c copy {out_path}"
        )
        cmd = "\n".join(steps)
    return TrimPlan(
        original_path=original_path,
        original_sha256=sha,
        keep_segments=keep,
        removed_segments=removed,
        out_path=out_path,
        ffmpeg_available=bool(ffmpeg),
        ffmpeg_cmd=cmd,
    )


def apply_plan(plan: TrimPlan) -> dict:
    """Execute a plan, or write its command file when ffmpeg is absent.

    Returns {"status": "done" | "planned", ...}. Verifies the original's
    sha256 is unchanged afterwards whenever it was known beforehand.
    """
    if plan.original_sha256 is not None and os.path.exists(plan.original_path):
        before = sha256_file(plan.original_path)
        if before != plan.original_sha256:
            raise ValueError("original file changed since planning; refusing to trim")
    if not plan.ffmpeg_available:
        cmd_path = f"{plan.out_path}.cmd.txt"
        with open(cmd_path, "w", encoding="utf-8") as f:
            f.write(plan.ffmpeg_cmd + "\n")
        return {
            "status": "planned",
            "reason": "ffmpeg not installed; command written for the operator",
            "cmd_path": cmd_path,
            "out_path": plan.out_path,
        }

    ffmpeg = shutil.which("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="mittified_trim_") as tmp:
        if len(plan.keep_segments) == 1:
            seg = plan.keep_segments[0]
            cmd = _single_cmd(
                ffmpeg, plan.original_path, seg.start_s, seg.end_s, plan.out_path
            )
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise RuntimeError(f"ffmpeg failed: {result.stderr.strip()[-500:]}")
        else:
            part_files = []
            for i, seg in enumerate(plan.keep_segments):
                part = os.path.join(tmp, f"part{i}.mp4")
                cmd = _single_cmd(
                    ffmpeg, plan.original_path, seg.start_s, seg.end_s, part
                )
                result = subprocess.run(cmd, capture_output=True, text=True)
                if result.returncode != 0:
                    raise RuntimeError(f"ffmpeg failed on segment {i}: {result.stderr.strip()[-500:]}")
                part_files.append(part)
            list_path = os.path.join(tmp, "concat_list.txt")
            with open(list_path, "w", encoding="utf-8") as f:
                for part in part_files:
                    f.write(f"file '{part}'\n")
            cmd = [
                ffmpeg, "-y", "-f", "concat", "-safe", "0",
                "-i", list_path, "-c", "copy", plan.out_path,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise RuntimeError(f"ffmpeg concat failed: {result.stderr.strip()[-500:]}")

    after = None
    if plan.original_sha256 is not None and os.path.exists(plan.original_path):
        after = sha256_file(plan.original_path)
        if after != plan.original_sha256:
            raise ValueError("original file changed during trim; working copy is suspect")
    return {
        "status": "done",
        "out_path": plan.out_path,
        "original_sha256_before": plan.original_sha256,
        "original_sha256_after": after,
        "exists": os.path.exists(plan.out_path),
    }
