"""Slice s05_spillover tests: fixtures use fictional handles only.

No real handles, phones, or personal data. No network calls to real
platforms — every test runs on in-memory packets or JSON fixtures.
"""

import sys
from pathlib import Path

SLICE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SLICE_DIR.parent.parent
SLICES_DIR = PROJECT_ROOT / "slices"
SRC_DIR = PROJECT_ROOT / "src"

for p in (str(SLICES_DIR), str(SRC_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)
