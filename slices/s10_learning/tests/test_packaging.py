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
    trigger = root.find("t:Triggers/t:TimeTrigger", NS)
    assert trigger is not None
    # Jittered 1-2h cycles: 1h repetition + 1h random delay.
    assert trigger.find("t:RandomDelay", NS).text == "PT1H"
    rep = trigger.find("t:Repetition", NS)
    assert rep.find("t:Interval", NS).text == "PT1H"
    # No Duration: repetition runs indefinitely (per Microsoft Learn),
    # not a bounded 24h window. True per-run 1-2h jitter lives
    # in-process in CycleScheduler (60-120 min per handle).
    assert rep.find("t:Duration", NS) is None
    principal = root.find("t:Principals/t:Principal", NS)
    assert principal.find("t:LogonType", NS).text == "InteractiveToken"
    assert principal.find("t:RunLevel", NS).text == "LeastPrivilege"
    action = root.find("t:Actions/t:Exec", NS)
    # Venv run method (2026-12-06, second-brain decision): the venv
    # python, not a frozen exe — .exe packaging is skipped while
    # stages 1A-1D evolve. WorkingDirectory is src/ so `python -m`
    # finds the package (README "cd src" convention).
    command = action.find("t:Command", NS).text
    assert command.endswith(r".venv\Scripts\python.exe"), command
    assert "MittifiedMonitor.exe" not in command
    assert action.find("t:Arguments", NS).text == (
        "-m mittified_monitor --sweep")
    assert action.find("t:WorkingDirectory", NS).text.endswith(
        r"mittified-monitor\src")
    assert root.find("t:Settings/t:ExecutionTimeLimit", NS).text == "PT30M"
    # Hidden window: no console flash on every run.
    assert root.find("t:Settings/t:Hidden", NS).text == "true"


def test_miss_audit_xml_is_weekly_sunday_hidden():
    """Task 97: the weekly miss-audit is its own scheduled task
    (Sunday 09:00, --miss-audit, hidden)."""
    path = os.path.join(ROOT, "MittifiedMonitor-MissAudit.xml")
    tree = ET.parse(path)
    root = tree.getroot()
    assert root.tag.endswith("Task")
    assert root.find("t:RegistrationInfo/t:URI", NS).text == (
        r"\MittifiedMonitor\MissAudit")
    trigger = root.find("t:Triggers/t:CalendarTrigger", NS)
    assert trigger is not None
    assert trigger.find("t:StartBoundary", NS).text.endswith("T09:00:00")
    week = trigger.find("t:ScheduleByWeek", NS)
    assert week is not None
    assert week.find("t:DaysOfWeek/t:Sunday", NS) is not None
    assert week.find("t:WeeksInterval", NS).text == "1"
    action = root.find("t:Actions/t:Exec", NS)
    # Venv run method, same as the sweeps task (see the test above).
    command = action.find("t:Command", NS).text
    assert command.endswith(r".venv\Scripts\python.exe"), command
    assert "MittifiedMonitor.exe" not in command
    assert action.find("t:Arguments", NS).text == (
        "-m mittified_monitor --miss-audit")
    assert action.find("t:WorkingDirectory", NS).text.endswith(
        r"mittified-monitor\src")
    assert root.find("t:Settings/t:Hidden", NS).text == "true"
    principal = root.find("t:Principals/t:Principal", NS)
    assert principal.find("t:RunLevel", NS).text == "LeastPrivilege"


def test_install_md_covers_exact_steps():
    path = os.path.join(ROOT, "INSTALL.md")
    text = open(path, encoding="utf-8").read()
    for needle in (
        # Venv run method: clone, venv, pip install, venv python -m.
        "py -m venv .venv",
        "py -m pip install -r requirements.txt",
        ".venv\\Scripts\\python.exe -m mittified_monitor --sweep",
        ".venv\\Scripts\\python.exe -m mittified_monitor --miss-audit",
        # .exe packaging is skipped while stages 1A-1D evolve.
        ".exe packaging is",
        "skipped while stages 1A",
        'schtasks /create /tn "MittifiedMonitor\\Sweeps"',
        "--sweep",
        "--miss-audit",
        "%LOCALAPPDATA%\\MittifiedMonitor",
        "schtasks /delete",
        # Distribution is a GitHub clone, never a copied venv.
        "git clone https://github.com/bushra19953/mittified-monitor",
        "Never copy the",
        # Verification expectations: a sweep writes these two files.
        "packets.jsonl",
        "config.ini",
        # The weekly audit has its own shipped XML.
        "MittifiedMonitor-MissAudit.xml",
    ):
        assert needle in text, f"INSTALL.md missing: {needle}"
    # The exe run method is gone: no build step, no frozen-exe path,
    # no SmartScreen step (there is no unsigned local build any more).
    assert "pyinstaller mittified_monitor.spec" not in text
    assert "MittifiedMonitor.exe" not in text
    assert "Program Files" not in text
    assert "SmartScreen" not in text
    # The dead Playwright storage_state step is gone: the guide must
    # not tell the operator to place a session file anywhere.
    assert "place the session file at" not in text
    assert "If you use Playwright read-only sessions" not in text


def test_requirements_has_no_playwright():
    """Packaging fix: playwright is gone from requirements — grep
    proves no Python file imports it, and no Playwright session is
    launched anywhere."""
    import re

    text = open(os.path.join(ROOT, "requirements.txt"),
                encoding="utf-8").read()
    assert "playwright" not in text.lower() or "REMOVED" in text
    assert not re.search(r"^playwright[>=<]", text, re.MULTILINE)
    for dirpath, _, files in os.walk(os.path.join(ROOT, "slices")):
        if "tests" in dirpath or "__pycache__" in dirpath:
            continue
        for fname in files:
            if not fname.endswith(".py"):
                continue
            src = open(os.path.join(dirpath, fname),
                       encoding="utf-8").read()
            assert "import playwright" not in src
            assert "from playwright" not in src
    src_main = open(os.path.join(ROOT, "src", "mittified_monitor",
                                 "__main__.py"), encoding="utf-8").read()
    assert "playwright" not in src_main.lower()


def test_shipped_defaults_are_the_real_feed_list():
    """Packaging fix: a fresh install sweeps the real 8-surface feed
    list, not an empty mirror list (fixture smoke pass)."""
    import sys

    sys.path.insert(0, os.path.join(ROOT, "slices", "s02_sweep"))
    from config import cfg_list, default_config

    cfg = default_config()
    # Order is Bushra's source priority (2026-12-09).
    assert cfg_list(cfg, "sweep", "surfaces") == [
        "youtube", "instagram", "tiktok", "x", "facebook", "news",
        "reddit", "podcasts",
    ]
    # 12 YouTube mirrors since the Awesamo Family / Raza Samo feed
    # (UCw5z1bEMXv7uVyQ0gZ5VVJg, verified live 2026-12-07) joined
    # Mittified + Khabri 2.0 + Soomro Says in config.py, and round 2
    # the same day added eight more, all RSS-verified live
    # (Shahveer Jafry, Zulqarnain Sikandar, Ukhano, Rahim Pardesi,
    # Maaz Safder World, Ali Gul Pir, Thugs of Pakistan, Ducky Bhai).
    assert len(cfg_list(cfg, "mirrors", "youtube")) == 12
    # 22 IG handles: the 17-handle second-brain starter roster
    # (seeded 2026-12-06) plus mittified, soomrosays, majidkhancbm,
    # jannatmirza_ (all verified live 2026-12-07) plus tabishhashmi
    # (round 2, verified live 2026-12-07).
    assert cfg_list(cfg, "mirrors", "instagram") == [
        "duckybhai", "shahmeershah", "irfanjunejo", "maazsafder",
        "maazsafderworld", "sistrology", "ikhlas.ahmed", "rajab.butt94",
        "nadia.hussain", "shehrmaindihat", "ukhano", "rahimpardesi",
        "badlaabrother", "ganjiswag", "syedfahad", "shahveerjafry",
        "zulqarnainsikandar", "mittified", "soomrosays", "majidkhancbm",
        "jannatmirza_", "tabishhashmi"]
    assert cfg_list(cfg, "mirrors", "reddit") == ["Pakistan", "PAK", "Karachi"]
    assert len(cfg_list(cfg, "mirrors", "podcasts")) == 3
    assert cfg_list(cfg, "mirrors", "news")[0].startswith(
        "https://news.google.com/rss/search?q=Ducky+Bhai")
    # 3 news feeds since the 2026-12-08 relevance fix (Bushra): the
    # broad "Pakistani YouTuber", "YouTuber FIR Pakistan" and "Indian
    # YouTuber arrested" queries were dropped; Ducky Bhai, Rajab Butt
    # and the Dawn home backstop remain.
    assert len(cfg_list(cfg, "mirrors", "news")) == 3
