"""Pytest config for s04_recruitment.

Adds the project src/ (for core imports) and this slice dir (for the
`recruitment` package) to sys.path. Tests use fixtures only — no real
handles, phones, or network calls.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
