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

for path in (SRC_DIR, SLICE_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)
