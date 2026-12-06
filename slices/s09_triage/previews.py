"""Inline previews + background preload — SOP tasks 88 and 89.

Task 88: render playable previews, key comment threads, and readable
news excerpts INLINE, so Zubair never hops across external browser
tabs. tkinter's stdlib has no video player, so "playable" is honest
about its limits:

- Text excerpts and stills render inside the app from locally cached
  assets (captured clips/thumbnails live under ``data/previews/`` or a
  packet's ``raw_path`` — tasks 14/20's raw backups).
- A cached clip file "plays" through the OS default media player
  (``os.startfile`` on Windows) — a media player, NOT a browser tab.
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
