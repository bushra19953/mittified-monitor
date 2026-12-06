"""Inline previews + background preload — SOP tasks 88 and 89.

Task 88: render playable previews, key comment threads, and readable
news excerpts INLINE, so Zubair never hops across external browser
tabs. tkinter's stdlib has no video player, so "playable" is honest
about its limits:

- Text excerpts and stills render inside the app from locally cached
  assets (captured clips/thumbnails live under ``data/previews/`` or a
  packet's ``raw_path`` — tasks 14/20's raw backups).
- A cached clip plays INLINE as an ffmpeg frame-strip filmstrip
  (``extract_filmstrip``): evenly spaced frames extracted with the
  system ffmpeg, shown inside the card with prev/next + timestamps.
  No browser tab, no leaving the app. When ffmpeg is missing (or
  extraction fails) the filmstrip is unavailable and the card falls
  back to the OS default media player (``os.startfile`` on Windows) —
  a media player, NOT a browser tab — and says so on the button.
- With no local asset, the preview is the captured text excerpt with a
  clear "no local clip cached yet" note. Nothing here fetches a live
  URL, ever — previews are built from the local store only.

Task 89: a daemon-thread :class:`Preloader` builds the NEXT lead's
preview while the current one is on screen, so moving across items
feels instant. It never blocks the UI thread and never touches the
network.
"""

from __future__ import annotations

import os
import queue as stdlib_queue
import subprocess
import sys
import threading
from dataclasses import dataclass

from mittified_monitor.core.models import AssetPacket, Lead

#: Extensions treated as playable local media / viewable stills.
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".avi"}
IMAGE_EXTS = {".png", ".gif", ".jpg", ".jpeg", ".bmp"}
PREVIEW_DIRNAME = "previews"
EXCERPT_CHARS = 500

#: Filmstrip (task 88): how many frames to pull from a cached clip and
#: the box each frame fits in. Six frames across a clip is enough to
#: judge it without leaving the app; frames are extracted at most
#: once per clip (cached beside the clip in ``previews/.filmstrip/``).
#: Frames fit inside a 320x240 box (aspect preserved) so a vertical
#: Short never blows the card out — an unboxed 320-wide vertical
#: frame is ~570 px tall and pushes the controls off-screen.
FILMSTRIP_FRAMES = 6
FILMSTRIP_WIDTH = 320
FILMSTRIP_HEIGHT = 240


def ffmpeg_available() -> bool:
    """True when a system ffmpeg binary is on PATH (task 88 filmstrip)."""
    import shutil

    return shutil.which("ffmpeg") is not None


def clip_duration_seconds(path: str) -> float | None:
    """Duration of a local clip via ffprobe, None when unknowable.

    Uses ffprobe (ships with ffmpeg); falls back to ffmpeg's stderr
    ``Duration:`` line when ffprobe is absent. Never raises.
    """
    import re
    import shutil

    if not path or not os.path.isfile(path):
        return None
    ffprobe = shutil.which("ffprobe")
    try:
        if ffprobe:
            out = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=noprint_wrappers=1:nokey=1", path],
                capture_output=True, text=True, timeout=30,
            )
            return float(out.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        out = subprocess.run(
            ["ffmpeg", "-i", path],
            capture_output=True, text=True, timeout=30,
        )
        match = re.search(r"Duration: (\d+):(\d+):([\d.]+)",
                          out.stderr or "")
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def extract_filmstrip(path: str, out_dir: str | None = None,
                      max_frames: int = FILMSTRIP_FRAMES,
                      width: int = FILMSTRIP_WIDTH,
                      height: int = FILMSTRIP_HEIGHT) -> list[dict]:
    """Extract an inline filmstrip from a cached clip (task 88).

    Returns ``[{frame_path, timestamp_seconds, index, total}]`` — one
    PNG per evenly spaced timestamp (first frame at ~5% in, last at
    ~95%, so black leader/trailer frames are skipped). Frames are
    cached in ``<clip-dir>/.filmstrip/<clip-stem>/`` and re-used on a
    later call, so a clip is only ever decoded once. Returns [] when
    ffmpeg is missing, the clip is unreadable, or no frame extracts —
    the caller falls back to the OS player and says so. Never raises,
    never touches the network, never writes outside the data dir.
    """
    if not path or not os.path.isfile(path) or not ffmpeg_available():
        return []
    duration = clip_duration_seconds(path)
    if duration is None or duration <= 0:
        duration = 60.0  # unknown length: sample across a nominal minute
    stem = os.path.splitext(os.path.basename(path))[0]
    cache_dir = os.path.join(
        out_dir or os.path.join(os.path.dirname(path), ".filmstrip"),
        f"{stem}_{width}x{height}")
    os.makedirs(cache_dir, exist_ok=True)
    frames: list[dict] = []
    n = max(1, int(max_frames))
    for i in range(n):
        # 5% .. 95% across the clip.
        ts = duration * (0.05 + 0.90 * (i / n if n > 1 else 0.5))
        frame_path = os.path.join(cache_dir, f"frame_{i:02d}.png")
        if not os.path.isfile(frame_path) or os.path.getsize(frame_path) == 0:
            try:
                proc = subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.2f}",
                     "-i", path, "-vframes", "1",
                     "-vf",
                     f"scale={width}:{height}:force_original_aspect_ratio=decrease",
                     frame_path],
                    capture_output=True, text=True, timeout=60,
                )
            except (OSError, subprocess.SubprocessError):
                return []
            if proc.returncode != 0 or not os.path.isfile(frame_path):
                return []
        frames.append({"frame_path": frame_path, "timestamp_seconds": round(ts, 2),
                       "index": i, "total": n})
    return frames


def filmstrip_label(frame: dict) -> str:
    """Human timestamp for one filmstrip frame (``Frame 3/6 · 0:12``)."""
    total = int(frame.get("timestamp_seconds", 0) or 0)
    return (f"Frame {int(frame.get('index', 0)) + 1}/{frame.get('total', 1)}"
            f" · {total // 60}:{total % 60:02d}")


@dataclass
class Preview:
    lead_id: str
    kind: str  # clip | image | post | news | none
    title: str = ""
    text: str = ""
    local_path: str = ""
    source_url: str = ""
    ready: bool = False
    note: str = ""


def _find_local_asset(base: str | None, lead: Lead, primary: AssetPacket | None) -> str:
    """First existing local file for this lead, or "".

    Checks the primary packet's raw backup path first, then
    ``<data>/previews/<lead_id>.*``.
    """
    candidates: list[str] = []
    if primary is not None and primary.raw_path:
        candidates.append(primary.raw_path)
    if base:
        preview_dir = os.path.join(base, PREVIEW_DIRNAME)
        for ext in sorted(VIDEO_EXTS | IMAGE_EXTS):
            candidates.append(os.path.join(preview_dir, lead.lead_id + ext))
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return ""


def build_preview(
    lead: Lead,
    primary: AssetPacket | None,
    base: str | None = None,
) -> Preview:
    """Build the inline preview for one lead from local data only."""
    local_path = _find_local_asset(base, lead, primary)
    if local_path:
        ext = os.path.splitext(local_path)[1].lower()
        kind = "clip" if ext in VIDEO_EXTS else "image"
        excerpt = (primary.text if primary is not None else "") or ""
        return Preview(
            lead_id=lead.lead_id,
            kind=kind,
            title=lead.title or "",
            text=" ".join(excerpt.split())[:EXCERPT_CHARS],
            local_path=local_path,
            source_url=(primary.source_url if primary is not None else "")
            or lead.earliest_receipt_url,
            ready=True,
        )
    if primary is not None and (primary.text or "").strip():
        kind = "news" if primary.platform == "news" else "post"
        return Preview(
            lead_id=lead.lead_id,
            kind=kind,
            title=lead.title or "",
            text=" ".join(primary.text.split())[:EXCERPT_CHARS],
            source_url=primary.source_url,
            ready=True,
            note="Text excerpt from the captured packet — no local clip cached yet.",
        )
    return Preview(
        lead_id=lead.lead_id,
        kind="none",
        title=lead.title or "",
        source_url=lead.earliest_receipt_url,
        ready=False,
        note="[MISSING_EVIDENCE] no captured preview for this lead.",
    )


def open_preview_local(path: str) -> bool:
    """Open a cached clip/still in the OS default media player.

    Never a browser: only local files, only the OS player. Returns
    False when the file is missing or the OS refuses.
    """
    if not path or not os.path.isfile(path):
        return False
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa: S606 — local file, OS player only
        elif sys.platform.startswith("darwin"):
            subprocess.run(["open", path], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.run(["xdg-open", path], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


class Preloader:
    """Daemon-thread preloader for the next lead's preview (task 89).

    ``prefetch(lead, primary, base)`` enqueues a build; ``get(lead_id)``
    returns the cached Preview (or builds synchronously on a miss).
    The worker never touches the network and never raises into the UI:
    a failed build caches a ``kind="none"`` preview instead.
    """

    def __init__(self, base: str | None = None):
        self._base = base
        self._cache: dict[str, Preview] = {}
        self._lock = threading.Lock()
        self._jobs: stdlib_queue.Queue = stdlib_queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._worker, name="triage-preloader", daemon=True
        )
        self._thread.start()

    def prefetch(self, lead: Lead, primary: AssetPacket | None) -> None:
        with self._lock:
            if lead.lead_id in self._cache:
                return
        self._jobs.put((lead, primary))

    def get(self, lead: Lead, primary: AssetPacket | None) -> Preview:
        with self._lock:
            cached = self._cache.get(lead.lead_id)
        if cached is not None:
            return cached
        preview = build_preview(lead, primary, self._base)
        with self._lock:
            self._cache[lead.lead_id] = preview
        return preview

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                lead, primary = self._jobs.get(timeout=0.2)
            except stdlib_queue.Empty:
                continue
            try:
                preview = build_preview(lead, primary, self._base)
            except Exception:
                preview = Preview(lead_id=lead.lead_id, kind="none", ready=False)
            with self._lock:
                self._cache.setdefault(lead.lead_id, preview)
            self._jobs.task_done()

    def stop(self) -> None:
        self._stop.set()
