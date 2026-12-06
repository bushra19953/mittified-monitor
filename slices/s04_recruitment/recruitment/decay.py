"""Task 36 — quiet, low-yield creators decay out of active daily scanning.

No VIP protection: a creator earns its active slot through recent yield. When
a creator goes quiet, it steps down active -> demoted -> cold on its own, so
the active roster stays fast and cheap. Pure function — it returns the
transitions; the caller persists them. Nodes with no activity evidence at all
are left untouched (fail-safe: never demote on missing data).
"""

from __future__ import annotations

from datetime import datetime

from ._time import age_days, parse_ts

QUIET_DAYS = 7
DEMOTE_AFTER_DAYS = 14


def last_activity_at(node, activity: dict) -> datetime | None:
    """Last yield-bearing activity for a node: explicit record first, then
    the node's own last_seen_at."""
    stamp = activity.get(node.node_id) or node.last_seen_at
    return parse_ts(stamp)


def is_quiet(
    node, activity: dict, now: datetime, quiet_days: int = QUIET_DAYS
) -> bool:
    """True when the node has no yield-bearing activity in `quiet_days`."""
    last = last_activity_at(node, activity)
    if last is None:
        return False  # no evidence either way: do not judge
    age = age_days(last, now)
    return age is not None and age > quiet_days


def decay_quiet_creators(
    nodes,
    activity: dict,
    now: datetime,
    quiet_days: int = QUIET_DAYS,
    demote_after_days: int = DEMOTE_AFTER_DAYS,
) -> list[tuple[str, str, str]]:
    """Step quiet creators down. Returns [(node_id, old_state, new_state)].

    active + quiet > quiet_days        -> demoted
    demoted + quiet > demote_after_days -> cold
    Anything else (incl. probation/cold, or no activity evidence) is untouched.
    """
    out: list[tuple[str, str, str]] = []
    for node in nodes:
        last = last_activity_at(node, activity)
        if last is None:
            continue
        age = age_days(last, now)
        if age is None:
            continue
        if node.state == "active" and age > quiet_days:
            out.append((node.node_id, "active", "demoted"))
        elif node.state == "demoted" and age > demote_after_days:
            out.append((node.node_id, "demoted", "cold"))
    return out
