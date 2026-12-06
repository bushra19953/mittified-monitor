"""Shared text helpers for slice s05_spillover (tasks 41-50).

Light normalisation only: lower-casing, punctuation stripping, whitespace
collapsing. Full Roman-Urdu / Hindi / English spelling-variant normalisation
is task 62 (slice s07); this slice must not pretend to do it. Everything
here is pure, offline, and deterministic.
"""

from __future__ import annotations

import re
import string
from datetime import datetime, timezone

_PUNCT = str.maketrans("", "", string.punctuation)
_WS = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """Lower-case, strip punctuation, collapse whitespace."""
    if not text:
        return ""
    return _WS.sub(" ", text.lower().translate(_PUNCT)).strip()


def tokenize(text: str) -> list[str]:
    """Normalized word tokens."""
    return normalize_text(text).split() if normalize_text(text) else []


def token_set(text: str) -> set[str]:
    return set(tokenize(text))


def jaccard(a: str, b: str) -> float:
    """Token-set Jaccard similarity in [0, 1]. 0.0 when both are empty."""
    sa, sb = token_set(a), token_set(b)
    if not sa and not sb:
        return 0.0
    union = sa | sb
    return len(sa & sb) / len(union) if union else 0.0


def contains_phrase(text: str, phrase: str) -> bool:
    """True when the normalized phrase occurs in the normalized text."""
    n_text = normalize_text(text)
    n_phrase = normalize_text(phrase)
    return bool(n_phrase) and n_phrase in n_text


def parse_ts(value: str) -> datetime:
    """Parse an ISO-8601 UTC timestamp string (accepts trailing 'Z')."""
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def to_iso(dt: datetime) -> str:
    """Render a datetime as an ISO-8601 UTC string with seconds precision."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def hours_between(earlier: str, later: str) -> float:
    """Hours from ``earlier`` to ``later`` (negative when out of order)."""
    return (parse_ts(later) - parse_ts(earlier)).total_seconds() / 3600.0
