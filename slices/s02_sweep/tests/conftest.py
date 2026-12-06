"""conftest: slice dir + src/ on sys.path so slice modules and core import."""

import os
import sys

SLICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# SLICE_DIR = .../mittified_monitor/slices/s02_sweep
# dirname(SLICE_DIR) = .../mittified_monitor/slices -> one ".." up = project root
SRC_DIR = os.path.normpath(
    os.path.join(os.path.dirname(SLICE_DIR), "..", "src")
)

for _p in (SLICE_DIR, SRC_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
