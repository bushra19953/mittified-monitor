"""Slice s07_gates — Pillar 4 signal-to-noise + anti-prank gates (SOP 61–70).

Public API (lazily imported so the package imports without sys.path setup):
  normalize  — Roman-Urdu/Hindi/English variant normalization (62)
  clustering — entity+time clustering, duplicate collapse, receipt stamp (61/63/64)
  gates      — Khabri gap, corroboration, single-clip, quarantine gates (65/66/69/70)
  credibility — auto-learning staged-prank ledger (67)
  skepticism — comment-skepticism weighting vs view spikes (68)
"""

from __future__ import annotations

__all__ = ["normalize", "clustering", "gates", "credibility", "skepticism"]


def __getattr__(name: str):
    if name in __all__:
        import importlib

        return importlib.import_module(f".{name}", __name__)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
