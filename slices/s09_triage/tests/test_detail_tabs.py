"""Smoke test: every tab of the triage app constructs under xvfb.

Follows test_shell_buttons_visible.py conventions: a real visible root
(the shared ``tk_root`` fixture withdraws it, which would leave the
Notebook tabs unmapped) and a clean skip without a display.
"""

from __future__ import annotations

import tkinter as tk

import pytest

from mittified_monitor.ui.shell import DETAIL_TABS, TriageApp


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


def test_every_tab_constructs_and_has_content(visible_root, data_dir, now):
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        tab_names = [app.notebook.tab(i, "text") for i in app.notebook.tabs()]
        assert tab_names == ["Morning Queue"] + list(DETAIL_TABS)
        # Queue behaviour is unchanged: flash lead still first.
        assert app.current_lead.lead_id == "lead-001"
        for name in DETAIL_TABS:
            assert name in app.detail_texts
            content = app.detail_texts[name].get("1.0", "end").strip()
            assert content, f"{name} tab rendered empty"
            assert name in content.splitlines()[0], f"{name} tab header wrong"
        # Spot-check real fixture content per tab.
        assert "youtube" in app.detail_texts["Surfaces"].get("1.0", "end")
        assert "lead-001" in app.detail_texts["Leads"].get("1.0", "end") or \
            "Fixture Creator A" in app.detail_texts["Leads"].get("1.0", "end")
        assert "fixture_creator_a" in app.detail_texts["Creators"].get("1.0", "end")
        assert "Suboot dikhao" in app.detail_texts["Comments"].get("1.0", "end")
        assert "0 learning runs" in app.detail_texts["Learning"].get("1.0", "end") or \
            "learning runs" in app.detail_texts["Learning"].get("1.0", "end")
    finally:
        app.close()


def test_switching_tabs_and_refreshing(visible_root, data_dir, now):
    app = TriageApp(visible_root, base=data_dir, now=now)
    try:
        visible_root.update_idletasks()
        visible_root.update()
        for name in DETAIL_TABS:
            app.notebook.select(app.tabs[name])
            visible_root.update_idletasks()
            visible_root.update()
            assert app.notebook.tab(app.notebook.select(), "text") == name
            before = app.detail_texts[name].get("1.0", "end")
            app.refresh_detail_tab(name)
            assert app.detail_texts[name].get("1.0", "end") == before
        # Back to the queue: decision buttons still there and working.
        app.notebook.select(app.tabs["Morning Queue"])
        visible_root.update_idletasks()
        app.do_decision("watch")
        assert app.current_lead.lead_id == "lead-003"
    finally:
        app.close()


def test_detail_tabs_on_empty_data_dir(visible_root, tmp_path):
    app = TriageApp(visible_root, base=str(tmp_path))
    try:
        visible_root.update_idletasks()
        visible_root.update()
        for name in DETAIL_TABS:
            content = app.detail_texts[name].get("1.0", "end").strip()
            assert content, f"{name} tab empty on empty data dir"
    finally:
        app.close()
