"""s10_learning tests: src/ + slices/ on sys.path; scratch data dir."""

import os
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "slices"))

# Never let tests touch the real data dir.
os.environ["MITTIFIED_DATA"] = tempfile.mkdtemp(prefix="mittified_s10_test_")
