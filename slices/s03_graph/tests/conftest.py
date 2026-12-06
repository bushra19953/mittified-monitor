"""Slice test setup: put the slice dir and src/ on sys.path.

Slice modules are imported as the `s03_graph` package (they use relative
imports between themselves) and import shared models as `core.models`
(src/ on sys.path). No network, no real handles — fixtures only.
"""

import os
import sys

SLICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLICES_DIR = os.path.dirname(SLICE_DIR)
SRC_DIR = os.path.join(os.path.dirname(SLICES_DIR), "src")

for _p in (SLICES_DIR, SRC_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)
