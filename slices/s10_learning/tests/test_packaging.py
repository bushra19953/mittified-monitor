"""Tests: Windows packaging files (spec, Task Scheduler XML, INSTALL.md)."""

import os
import xml.etree.ElementTree as ET

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_spec_bundles_slices_without_tests():
    """The spec's slice helpers must ship slice code + fixtures, not tests."""
    import ast

    path = os.path.join(ROOT, "mittified_monitor.spec")
    tree = ast.parse(open(path, encoding="utf-8").read())
    fns = {n.name: n for n in tree.body
           if isinstance(n, ast.FunctionDef)}
    namespace = {"os": os}
    for fname in ("_slice_modules", "_slice_datas"):
        exec(compile(ast.Module(body=[fns[fname]], type_ignores=[]),
                     path, "exec"), namespace)
    modules = namespace["_slice_modules"](ROOT)
    assert "s09_triage" in modules
    assert "s09_triage.queue" in modules
    assert "s10_learning" in modules
    assert "s10_learning.badges" in modules
    assert not any(".tests" in m or m.endswith(".tests") for m in modules)
    assert not any(".venv" in m or "venv" in m for m in modules)
    datas = namespace["_slice_datas"](ROOT)
    dests = {d for _, d in datas}
    assert "s10_learning/fixtures" in dests
    assert not any("tests" in d for d in dests)
    assert all(not s.endswith(".py") for s, _ in datas)  # fixtures only


def test_spec_is_valid_python_one_folder():
    path = os.path.join(ROOT, "mittified_monitor.spec")
    src = open(path, encoding="utf-8").read()
    compile(src, path, "exec")
    assert "['launcher.py']" in src
    assert "src/mittified_monitor/__main__.py" not in src
    assert "name='MittifiedMonitor'" in src
    assert "exclude_binaries=True" in src  # one-folder, not one-file
    assert "COLLECT(" in src
    assert "pathex=['src', '.', os.path.join(BASE, 'slices')]" in src


def test_scheduler_xml_parses_and_has_jittered_sweep():
    path = os.path.join(ROOT, "MittifiedMonitor-Sweeps.xml")
    tree = ET.parse(path)
    root = tree.getroot()
    assert root.tag.endswith("Task")
    assert root.find("t:RegistrationInfo/t:URI", NS).text == r"\MittifiedMonitor\Sweeps"
    trigger = root.find("t:Triggers/t:CalendarTrigger", NS)
    assert trigger is not None
    assert trigger.find("t:RandomDelay", NS).text == "PT30M"
    rep = trigger.find("t:Repetition", NS)
    assert rep.find("t:Interval", NS).text == "PT1H"
    assert rep.find("t:Duration", NS).text == "PT16H"
    principal = root.find("t:Principals/t:Principal", NS)
    assert principal.find("t:LogonType", NS).text == "InteractiveToken"
    assert principal.find("t:RunLevel", NS).text == "LeastPrivilege"
    action = root.find("t:Actions/t:Exec", NS)
    assert action.find("t:Command", NS).text.endswith("MittifiedMonitor.exe")
    assert "--sweep" in action.find("t:Arguments", NS).text
    assert root.find("t:Settings/t:ExecutionTimeLimit", NS).text == "PT30M"


def test_install_md_covers_exact_steps():
    path = os.path.join(ROOT, "INSTALL.md")
    text = open(path, encoding="utf-8").read()
    for needle in (
        "pyinstaller mittified_monitor.spec",
        'schtasks /create /tn "MittifiedMonitor\\Sweeps"',
        "--sweep",
        "--miss-audit",
        "%LOCALAPPDATA%\\MittifiedMonitor",
        "storage_state.json",
        "schtasks /delete",
        "SmartScreen",
    ):
        assert needle in text, f"INSTALL.md missing: {needle}"
