"""Tests: Pillar 5 UI wiring — task 91 badge, task 88 filmstrip,
task 99 live-card audit, all proven in the real TriageApp window.

Needs a display (run under xvfb-run); skips cleanly without one.
Fixtures only, no network.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tkinter as tk

import pytest

from mittified_monitor.ui.shell import TriageApp
from s09_triage.tests.test_shell_buttons_visible import (
    _add_cached_still,
    _display_available,
    visible_root,
)

__all__ = ["visible_root"]


def _make_clip(path: str, seconds: int = 6) -> str:
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH (filmstrip needs it)")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x180:rate=10",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
        check=True, timeout=60)
    return path


def _detail_text(app: TriageApp) -> str:
    return app.detail_text.get("1.0", "end")


def test_priority_badge_renders_on_multi_surface_card(
        visible_root, data_dir, now):
    """Task 91: lead-001 breaks on youtube + instagram, so its card
    must show the PRIORITY badge (the function existed; the UI never
    rendered it)."""
    _add_cached_still(data_dir)  # lead-001 is shown first
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        assert app.current_lead.lead_id == "lead-001"
        assert app._current_badge == "PRIORITY"
        assert "PRIORITY" in str(app.badge_label.cget("text"))
    finally:
        app.close()


def test_single_surface_lead_shows_no_badge(visible_root, data_dir, now):
    """Task 91: lead-002 is x-only — no badge, and the label is empty."""
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        # display order: flash lead-001, then 003, 002, 007.
        app._next()
        app._next()
        visible_root.update()
        assert app.current_lead.lead_id == "lead-002"
        assert app._current_badge == ""
        assert str(app.badge_label.cget("text")) == ""
    finally:
        app.close()


def test_filmstrip_renders_inline_for_cached_clip(
        visible_root, data_dir, now):
    """Task 88: a cached clip plays INSIDE the app as a filmstrip —
    frames + prev/next + timestamps, no OS player, no browser tab."""
    preview_dir = os.path.join(data_dir, "previews")
    os.makedirs(preview_dir, exist_ok=True)
    _make_clip(os.path.join(preview_dir, "lead-001.mp4"))
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        assert app.current_lead.lead_id == "lead-001"
        assert app._current_preview.kind == "clip"
        assert len(app._filmstrip_frames) == 6
        assert str(app.filmstrip_image.cget("image")), "no frame rendered"
        assert str(app.filmstrip_stamp.cget("text")).startswith("Frame 1/6")
        app._filmstrip_step(1)
        visible_root.update()
        assert str(app.filmstrip_stamp.cget("text")).startswith("Frame 2/6")
        assert "filmstrip inline" in str(app.preview_label.cget("text"))
    finally:
        app.close()


def test_live_card_audit_passes_for_complete_card(
        visible_root, data_dir, now):
    """Task 99: the live card is audited when rendered; a complete card
    (who/receipt/why + still + comments + prior mentions + actions)
    passes and the verdict is surfaced on the card."""
    _add_cached_still(data_dir)
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        assert app._card_violations == []
        assert "PASS — all 7 judgment fields inline." in _detail_text(app)
    finally:
        app.close()


def test_live_card_audit_names_violations_for_thin_card(
        visible_root, data_dir, now):
    """Task 99: a thin card (lead-002: no clip, no comments, no prior
    mentions) is audited too — and its missing fields are named, not
    hidden."""
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        app._next()
        app._next()
        visible_root.update()
        assert app.current_lead.lead_id == "lead-002"
        assert "missing inline field: primary_clip" in app._card_violations
        assert "missing inline field: top_comments" in app._card_violations
        assert "NEEDS WORK" in _detail_text(app)
    finally:
        app.close()
