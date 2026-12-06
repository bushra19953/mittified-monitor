"""Pytest bootstrap for slice s07_gates.

Adds the project src/ tree to sys.path so slice modules can import the
shared core models (mittified_monitor.core.models) without installing
the package. Fixtures only — no network, no real handles, no real data.
"""

import os
import sys

SLICE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(SLICE_DIR, "..", ".."))
SRC_DIR = os.path.join(PROJECT_ROOT, "src")
SLICES_DIR = os.path.join(PROJECT_ROOT, "slices")

# SLICES_DIR: gates.py imports the s06 comment-parent linker (fix 3),
# and __main__.py puts slices/ on sys.path the same way.
for path in (SRC_DIR, SLICE_DIR, SLICES_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)
