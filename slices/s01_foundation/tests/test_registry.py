"""Tests for registry.py — task 6 (surface independence)."""

import json
import os

from registry import Surface, SurfaceRegistry


def _registry(tmp_path):
    return SurfaceRegistry(state_path=str(tmp_path / "surfaces.json"))


def test_one_failing_surface_does_not_stall_others(tmp_path):
    reg = _registry(tmp_path)
    reg.register(Surface("a", "youtube", lambda: ["item-a"]))
    reg.register(Surface("b", "x", lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
    reg.register(Surface("c", "news", lambda: ["item-c1", "item-c2"]))
    results = reg.run_all()
    by_name = {r.name: r for r in results}
    assert by_name["a"].ok is True and by_name["a"].items == ["item-a"]
    assert by_name["b"].ok is False and "boom" in by_name["b"].error
    assert by_name["c"].ok is True and len(by_name["c"].items) == 2


def test_paused_surface_is_skipped_not_run(tmp_path):
    calls = []
    reg = _registry(tmp_path)
    reg.register(Surface("a", "youtube", lambda: calls.append(1) or ["x"]))
    reg.pause("a", "operator pause")
    results = reg.run_all()
    assert results[0].skipped is True
    assert results[0].blocked_reason == "operator pause"
    assert calls == []


def test_drop_and_resume(tmp_path):
    reg = _registry(tmp_path)
    reg.register(Surface("a", "youtube", lambda: ["x"]))
    reg.drop("a", "login wall")
    assert reg.run_all()[0].skipped is True
    reg.resume("a")
    assert reg.run_all()[0].ok is True


def test_state_persists_across_registry_instances(tmp_path):
    reg = _registry(tmp_path)
    reg.register(Surface("a", "youtube", lambda: ["x"]))
    reg.drop("a", "login wall")
    reg2 = _registry(tmp_path)
    reg2.register(Surface("a", "youtube", lambda: ["x"]))
    assert reg2.surfaces["a"].state == "dropped"
    assert reg2.surfaces["a"].blocked_reason == "login wall"


def test_snapshot_file_is_plain_json(tmp_path):
    reg = _registry(tmp_path)
    reg.register(Surface("a", "youtube", lambda: ["x"]))
    with open(tmp_path / "surfaces.json", encoding="utf-8") as f:
        data = json.load(f)
    assert data["a"]["state"] == "enabled"
