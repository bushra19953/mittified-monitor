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

Automatic silence detection (task 79, closed 2026-12-06): ffmpeg
``silencedetect`` finds the dead-silence ranges and :func:`auto_plan_trim`
feeds them into :func:`plan_trim`, so detection actually runs in the
handoff path instead of existing only as a helper. The detector is
pure ffmpeg — no librosa, no model, no paid service.

Remaining boundary (documented, not automated): CLUTTER labelling is
still a human/Gemini-Web input. The detector finds *silence*; it
cannot tell a platform end-card, a subscribe overlay, or a dead
intro from content. A caller that already has clutter labels passes
them as ``ClipSegment``s to :func:`plan_trim` directly; a caller with
no labels gets silence-only trimming via :func:`auto_plan_trim`.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

MERGE_GAP_SECONDS = 0.1

#: Default silence threshold for the detector (task 79). Digital
#: silence sits near -inf dB; -30 dB catches room-tone gaps while
#: leaving quiet speech/music alone. Tunable per call.
DEFAULT_SILENCE_NOISE_DB = -30.0

#: Minimum silence length worth stripping. Shorter gaps are breaths
#: and pauses, not dead air.
DEFAULT_MIN_SILENCE_S = 0.5

_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):([0-9.]+)")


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
    # Silence ranges the detector found, as (start_s, end_s) pairs.
    # Empty for a hand-labelled plan; populated by auto_plan_trim.
    silence_ranges: list = field(default_factory=list)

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
            "silence_ranges": [
                [float(a), float(b)] for a, b in self.silence_ranges
            ],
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


def _ffmpeg_duration_from_stderr(stderr: str) -> float | None:
    """Parse ffmpeg's own `Duration: HH:MM:SS.xx` line (fallback probe)."""
    match = _DURATION_RE.search(stderr or "")
    if not match:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _ffmpeg_probe_duration(path: str, ffmpeg_path: str = "ffmpeg") -> float | None:
    """Duration via ffmpeg's own stderr (when ffprobe is unavailable).

    ``ffmpeg -i <path>`` prints a Duration line before complaining
    about the missing output; the exit code is ignored, only the
    stderr text is read. Returns None when no Duration line appears.
    """
    ffmpeg = shutil.which(ffmpeg_path)
    if not ffmpeg:
        return None
    result = subprocess.run(
        [ffmpeg, "-i", path], capture_output=True, text=True,
    )
    return _ffmpeg_duration_from_stderr(result.stderr or "")


def probe_duration(path: str, ffprobe_path: str = "ffprobe") -> float | None:
    """Media duration in seconds via ffprobe, or None if unavailable.

    Never raises: a missing ffprobe or an unreadable file yields None
    and the caller decides what that means (detection keeps an
    unbound trailing silence rather than deleting content blindly).
    """
    ffprobe = shutil.which(ffprobe_path)
    if not ffprobe:
        return None
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return None
    try:
        return float(result.stdout.strip())
    except (TypeError, ValueError):
        return None


def detect_silence(
    path: str,
    noise_db: float = DEFAULT_SILENCE_NOISE_DB,
    min_duration: float = DEFAULT_MIN_SILENCE_S,
    duration: float | None = None,
    ffmpeg_path: str = "ffmpeg",
) -> list[tuple[float, float]]:
    """Find dead-silence ranges in a clip with ffmpeg silencedetect.

    Runs ``ffmpeg -i <path> -af silencedetect=noise=<noise_db>dB:d=
    <min_duration> -f null -`` and parses the ``silence_start`` /
    ``silence_end`` lines from stderr. Returns ``[(start_s, end_s),
    ...]`` time-ordered, each at least ``min_duration`` long.

    A silence that runs to the end of the file has no ``silence_end``
    line: it is closed at ``duration`` when given (ffprobe, or the
    Duration line in ffmpeg's own stderr). When the duration is
    unknown the trailing open silence is IGNORED — the tail is kept —
    so detection never deletes content it cannot bound.

    Raises RuntimeError when ffmpeg is missing or fails; never returns
    a fabricated range.
    """
    ffmpeg = shutil.which(ffmpeg_path)
    if not ffmpeg:
        raise RuntimeError(
            f"ffmpeg not found ({ffmpeg_path!r}): silence detection "
            "needs a real ffmpeg, refusing to guess ranges"
        )
    cmd = [
        ffmpeg, "-i", path,
        "-af", f"silencedetect=noise={noise_db}dB:d={min_duration}",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"ffmpeg silencedetect failed: {result.stderr.strip()[-500:]}"
        )
    stderr = result.stderr or ""
    if duration is None:
        duration = _ffmpeg_duration_from_stderr(stderr)
    ranges: list[tuple[float, float]] = []
    open_start: float | None = None
    for line in stderr.splitlines():
        start = _SILENCE_START_RE.search(line)
        if start:
            open_start = float(start.group(1))
            continue
        end = _SILENCE_END_RE.search(line)
        if end and open_start is not None:
            ranges.append((open_start, float(end.group(1))))
            open_start = None
    if open_start is not None and duration is not None:
        ranges.append((open_start, duration))
    return [(a, b) for a, b in ranges if b > a]


def segments_from_silence(
    path: str,
    duration: float | None = None,
    noise_db: float = DEFAULT_SILENCE_NOISE_DB,
    min_silence_s: float = DEFAULT_MIN_SILENCE_S,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
) -> list[ClipSegment]:
    """Build a labelled segment list from detected silence (task 79).

    Silence ranges become ``label="silence"`` segments; the gaps
    between them become ``label="keep"`` segments, bounded by
    ``[0, duration]``. The duration comes from ffprobe (falling back
    to ffmpeg's own Duration line); when it cannot be determined at
    all this raises instead of guessing a keep range.
    """
    if duration is None:
        duration = probe_duration(path, ffprobe_path)
    if duration is None:
        duration = _ffmpeg_probe_duration(path, ffmpeg_path)
    if duration is None:
        raise RuntimeError(
            "could not determine clip duration (no ffprobe, no "
            "Duration line from ffmpeg): pass duration explicitly"
        )
    silence = detect_silence(
        path, noise_db=noise_db, min_duration=min_silence_s,
        duration=duration, ffmpeg_path=ffmpeg_path,
    )
    segments: list[ClipSegment] = []
    cursor = 0.0
    for start, end in silence:
        start = max(0.0, start)
        end = min(end, duration)
        if end <= start:
            continue
        if start > cursor:
            segments.append(ClipSegment(cursor, start, "keep"))
        segments.append(ClipSegment(start, end, "silence"))
        cursor = end
    if cursor < duration:
        segments.append(ClipSegment(cursor, duration, "keep"))
    return segments


def auto_plan_trim(
    original_path: str,
    out_path: str,
    noise_db: float = DEFAULT_SILENCE_NOISE_DB,
    min_silence_s: float = DEFAULT_MIN_SILENCE_S,
    ffmpeg_path: str = "ffmpeg",
    ffprobe_path: str = "ffprobe",
) -> TrimPlan:
    """Handoff entry point: detect silence, then plan the trim (task 79).

    Runs :func:`segments_from_silence` (real ffmpeg silencedetect) and
    feeds the labelled segments into :func:`plan_trim`. The returned
    plan carries the detected ranges in ``plan.silence_ranges`` and is
    executed with :func:`apply_plan` like any hand-labelled plan. The
    original is never modified (see :func:`plan_trim`).

    Clutter is NOT detected here — only silence. A caller with clutter
    labels (human/Gemini Web) passes them to :func:`plan_trim`
    directly; this entry point is the silence-only handoff.
    """
    duration = probe_duration(original_path, ffprobe_path)
    segments = segments_from_silence(
        original_path, duration=duration, noise_db=noise_db,
        min_silence_s=min_silence_s, ffmpeg_path=ffmpeg_path,
        ffprobe_path=ffprobe_path,
    )
    silence = [
        (s.start_s, s.end_s) for s in segments if s.label == "silence"
    ]
    plan = plan_trim(original_path, segments, out_path, ffmpeg_path=ffmpeg_path)
    plan.silence_ranges = silence
    return plan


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
