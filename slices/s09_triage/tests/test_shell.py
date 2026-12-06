"""Tests for the tkinter triage shell (tasks 81-90, UI surface).

Widget tests need a display. They run under ``xvfb-run`` on Linux
(headless X) and skip cleanly when no display exists — never fail the
suite on a headless machine. Logic is tested in the other modules;
these tests pin the wiring: queue renders, one click decides +
auto-saves + advances, keyboard shortcuts exist, empty queue is safe.
"""

from __future__ import annotations

import tkinter as tk

import pytest

from mittified_monitor.core.store import JsonlStore
from mittified_monitor.ui.shell import TriageApp, run
from s09_triage import decisions as dec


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
def tk_root():
    if not _display_available():
        pytest.skip("no display for tkinter tests (run under xvfb-run)")
    root = tk.Tk()
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def app(tk_root, data_dir, now):
    application = TriageApp(tk_root, base=data_dir, now=now)
    yield application
    application.close()


def test_queue_renders_flash_first_then_shortlist(app):
    items = list(app.queue_list.get(0, "end"))
    assert len(items) == 4
    assert items[0].startswith("⚡ FLASH")
    assert "Fixture Creator A" in items[0]
    assert app.current_lead.lead_id == "lead-001"
    assert "Breakout Flash" in app.flash_label.cget("text")
    assert all(line for line in (lab.cget("text") for lab in app.line_labels))
    assert "ESCALATION" in app.verdict_label.cget("text")
    assert "Reviewed 0/4" in app.progress_label.cget("text")


def test_one_click_cover_saves_and_advances(app, data_dir):
    app.do_decision("cover")
    assert dec.decided_action(data_dir, "lead-001") == "cover"
    assert len(JsonlStore("decisions", base=data_dir).read_all()) == 1
    assert app.reviewed == 1
    assert app.current_lead.lead_id == "lead-003"  # next undecided
    assert len(list(app.queue_list.get(0, "end"))) == 3
    assert "Reviewed 1/3" in app.progress_label.cget("text")


def test_watch_and_kill_buttons_advance_the_same_way(app, data_dir):
    app.do_decision("watch")  # lead-001
    app.do_decision("kill")  # lead-003
    assert dec.decided_action(data_dir, "lead-001") == "watch"
    assert dec.decided_action(data_dir, "lead-003") == "kill"
    assert app.current_lead.lead_id == "lead-002"
    assert app.reviewed == 2


def test_deciding_every_lead_clears_the_queue(app, data_dir):
    for _ in range(4):
        app.do_decision("cover")
    assert app.current_lead is None
    assert "Queue clear" in app.title_label.cget("text")
    assert dec.decided_action(data_dir, "lead-007") == "cover"
    # Deciding with an empty queue is a silent no-op, never a crash.
    app.do_decision("cover")


def test_keyboard_shortcuts_are_bound(app, tk_root):
    for key in ("c", "C", "w", "W", "k", "K", "<Right>", "<Left>"):
        assert tk_root.bind(key), f"missing binding for {key}"


def test_prev_next_navigation(app):
    assert app.current_lead.lead_id == "lead-001"
    app._next()
    assert app.current_lead.lead_id == "lead-003"
    app._prev()
    assert app.current_lead.lead_id == "lead-001"
    app._prev()  # already at the start: stays put
    assert app.current_lead.lead_id == "lead-001"


def test_run_smoke_closes_cleanly(data_dir, now):
    if not _display_available():
        pytest.skip("no display for tkinter tests (run under xvfb-run)")
    assert run(base=data_dir, now=now, auto_close_ms=300) == 0


def test_empty_data_dir_shows_clear_state(tk_root, tmp_path):
    application = TriageApp(tk_root, base=str(tmp_path))
    try:
        assert application.current_lead is None
        assert "Queue clear" in application.title_label.cget("text")
        application.do_decision("cover")  # no-op, no crash
    finally:
        application.close()
