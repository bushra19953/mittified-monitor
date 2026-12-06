"""Slice s08_scoring tests: sys.path setup + fictional fixtures only.

No network, no real handles, no real personal data.
"""

import os
import sys

_HERE = os.path.dirname(__file__)
_SLICE = os.path.dirname(_HERE)
_SLICES = os.path.dirname(_SLICE)
_SRC = os.path.join(_SLICES, "..", "src")

for _p in (_SRC, _SLICES, _SLICE):
    _p = os.path.normpath(_p)
    if _p not in sys.path:
        sys.path.insert(0, _p)
