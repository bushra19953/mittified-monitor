"""Shared time helpers for s04_recruitment. ISO-8601 UTC strings only."""

from __future__ import annotations

from datetime import datetime, timezone


def parse_ts(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp; return None for empty/unparseable input."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def age_days(then: datetime | None, now: datetime) -> float | None:
    """Age in fractional days, or None when `then` is unknown."""
    if then is None:
        return None
    return (now - then).total_seconds() / 86400.0
