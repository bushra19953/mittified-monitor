# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller ONE-FOLDER build for Mittified Monitor (Windows 10/11).

Build on the Windows machine (not in this Linux workspace):
    py -m pip install pyinstaller
    pyinstaller mittified_monitor.spec
Output: dist\\MittifiedMonitor\\MittifiedMonitor.exe (+ collected files).

One-folder (not one-file) on purpose: faster start, and the collected
folder can be inspected/repaired without a rebuild. console=True so
scheduled --sweep runs keep visible logs; Task Scheduler runs it hidden.
"""

import os

# PyInstaller does not define __file__ for spec files: run pyinstaller from
# the project root (see INSTALL.md) and resolve paths from the cwd.
BASE = os.getcwd()


def _slice_modules(base):
    """Dotted module names of every slice .py (no tests, no venvs).

    Slice code must be ANALYZED, not just copied as data: PyInstaller
    never scans data files for imports, so a slice copied as data would
    fail at runtime on its own imports (e.g. mittified_monitor.core).
    Listing the modules as hiddenimports makes Analysis collect them
    and everything they import.
    """
    modules = []
    slices_dir = os.path.join(base, "slices")
    if not os.path.isdir(slices_dir):
        return modules
    for name in sorted(os.listdir(slices_dir)):
        sdir = os.path.join(slices_dir, name)
        if not os.path.isdir(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            # Never bundle tests, caches, or virtualenvs (a slice venv
            # would drag pip's whole vendored tree into the app).
            dirs[:] = [d for d in dirs
                       if d not in ("tests", "__pycache__", ".venv", "venv")
                       and not d.startswith(".")]
            for f in files:
                if not f.endswith(".py"):
                    continue
                path = os.path.join(root, f)
                rel = os.path.relpath(path, slices_dir)[:-3]  # strip .py
                parts = rel.split(os.sep)
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                if parts:
                    modules.append(".".join(parts))
    return modules


def _slice_datas(base):
    """Fixture files only (code travels via hiddenimports, see above)."""
    datas = []
    slices_dir = os.path.join(base, "slices")
    if not os.path.isdir(slices_dir):
        return datas
    for name in sorted(os.listdir(slices_dir)):
        sdir = os.path.join(slices_dir, name)
        if not os.path.isdir(sdir):
            continue
        for root, dirs, files in os.walk(sdir):
            dirs[:] = [d for d in dirs
                       if d not in ("tests", "__pycache__", ".venv", "venv")
                       and not d.startswith(".")]
            if "fixtures" not in root.split(os.sep):
                continue
            for f in files:
                src = os.path.join(root, f)
                rel = os.path.relpath(root, slices_dir)
                datas.append((src, rel))
    return datas


block_cipher = None

a = Analysis(
    # Entry is launcher.py, NOT the package __main__ directly: a script
    # run as __main__ has no parent package, so the relative import inside
    # it (``from .ui.shell import run``) always fails frozen. The launcher
    # imports the package properly and calls main().
    ['launcher.py'],
    pathex=['src', '.', os.path.join(BASE, 'slices')],
    binaries=[],
    datas=_slice_datas(BASE),
    hiddenimports=_slice_modules(BASE),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='MittifiedMonitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='MittifiedMonitor',
)
