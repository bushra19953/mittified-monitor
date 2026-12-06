"""Regression test for defect 5 (task 83): the Cover/Watch/Kill buttons
must stay visible whenever a cached still renders inline.

Root cause was pack order: the decision bar was packed AFTER the
expanding main frame, so when a still inflated main's requested height
past the window, pack squeezed the bar to 1px (buttons h=1, mapped=0)
while keyboard C/W/K still worked. The bar is now packed BEFORE main,
from the bottom of the cavity, so it keeps its requested height and the
expanding detail_text absorbs any shortage instead.

These tests need a real mapped window, so they use a visible root (the
shared ``tk_root`` fixture withdraws it, which would leave everything
unmapped) and skip cleanly without a display — run under xvfb-run.
"""

from __future__ import annotations

import os
import struct
import tkinter as tk
import zlib

import pytest

from mittified_monitor.ui.shell import TriageApp


def _solid_png(width: int, height: int, rgb: tuple[int, int, int]) -> bytes:
    """A valid solid-colour PNG, stdlib only (no Pillow dependency)."""

    def _chunk(tag: bytes, data: bytes) -> bytes:
        block = tag + data
        return (
            struct.pack(">I", len(data))
            + block
            + struct.pack(">I", zlib.crc32(block) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )


def _display_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    try:
        root.destroy()
    except tk.TclError:
        pass
    return True


@pytest.fixture
def visible_root():
    if not _display_available():
        pytest.skip("no display for tkinter tests (run under xvfb-run)")
    root = tk.Tk()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def _add_cached_still(data_dir: str, lead_id: str = "lead-001") -> str:
    """Drop a 320x180 cached still where the preloader looks for it."""
    preview_dir = os.path.join(data_dir, "previews")
    os.makedirs(preview_dir, exist_ok=True)
    path = os.path.join(preview_dir, lead_id + ".png")
    with open(path, "wb") as f:
        f.write(_solid_png(320, 180, (30, 90, 160)))
    return path


def _assert_decision_bar_visible(app: TriageApp, root: tk.Tk) -> None:
    """The decision bar and all three buttons: real height, mapped,
    and fully inside the window.

    Buttons are located by their visible text (tree walk), not by
    attribute name, so this pins the user-visible behaviour.
    """

    def _find_button(text: str) -> tk.Button:
        found: list[tk.Button] = []

        def walk(widget) -> None:
            if widget.winfo_class() == "Button" and widget.cget("text") == text:
                found.append(widget)
            for child in widget.winfo_children():
                walk(child)

        walk(root)
        assert len(found) == 1, f"expected one button {text!r}, found {len(found)}"
        return found[0]

    cover = _find_button("✓ Cover  (C)")
    bar = cover.master
    assert bar.winfo_height() > 1, f"decision bar squeezed to {bar.winfo_height()}px"
    assert bar.winfo_ismapped() == 1, "decision bar not mapped"
    bottom_edge = root.winfo_rooty() + root.winfo_height()
    for label in ("✓ Cover  (C)", "◷ Watch  (W)", "✕ Kill  (K)"):
        button = _find_button(label)
        height = button.winfo_height()
        assert height > 1, f"{label} squeezed to {height}px (defect 5)"
        assert button.winfo_ismapped() == 1, f"{label} not mapped (defect 5)"
        assert button.winfo_rooty() + height <= bottom_edge, (
            f"{label} hangs below the window edge"
        )


def test_decision_buttons_stay_visible_with_cached_still(
    visible_root, data_dir, now
):
    _add_cached_still(data_dir)  # lead-001 is the flash lead, shown first
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        assert app.current_lead.lead_id == "lead-001"
        assert str(app.preview_label.cget("image")), "still did not render inline"
        _assert_decision_bar_visible(app, visible_root)
    finally:
        app.close()


def test_decision_buttons_visible_without_still(visible_root, data_dir, now):
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        assert not str(app.preview_label.cget("image"))
        _assert_decision_bar_visible(app, visible_root)
    finally:
        app.close()
