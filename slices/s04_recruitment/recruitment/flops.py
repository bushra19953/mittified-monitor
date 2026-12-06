"""Task 39 — cool down entities tied to past Mittified flops to weekly checks.

A flopped entity is checked once a week, not daily — unless a VERIFIED
multi-platform spike fires (spike on >=2 surfaces, verified by the
corroboration gate in s07). This slice consumes the `verified` flag; it does
not verify spikes itself.
"""

from __future__ import annotations

from datetime import datetime

from ._time import age_days, parse_ts
from .models import FlopRecord, MultiPlatformSpike

MIN_SPIKE_SURFACES = 2


def record_flop(
    node_id: str,
    flop_lead_id: str = "",
    flop_at: str = "",
    cooldown_days: int = 7,
) -> FlopRecord:
    """Open a flop cooldown for an entity. Weekly checks by default."""
    return FlopRecord(
        node_id=node_id,
        flop_lead_id=flop_lead_id,
        flop_at=flop_at,
        last_check_at="",
        cooldown_days=cooldown_days,
    )


def weekly_due(record: FlopRecord, now: datetime) -> bool:
    """True when the weekly check is due (never checked, or a full cooldown
    has passed since the last check)."""
    last = parse_ts(record.last_check_at)
    if last is None:
        return True
    age = age_days(last, now)
    return age is not None and age >= record.cooldown_days


def should_check_now(
    record: FlopRecord,
    spike: MultiPlatformSpike | None,
    now: datetime,
) -> tuple[bool, str]:
    """Should this flopped entity be checked right now?

    Returns (True, "verified_multi_platform_spike") when a verified spike on
    >=2 surfaces names this entity — the spike overrides the cooldown.
    Otherwise (True, "weekly_cadence") when the weekly check is due, else
    (False, "in_cooldown"). An unverified or single-surface spike never
    overrides the cooldown.
    """
    if spike is not None and spike.node_id == record.node_id:
        surfaces = {str(s).lower() for s in (spike.surfaces or [])}
        if spike.verified and len(surfaces) >= MIN_SPIKE_SURFACES:
            return True, "verified_multi_platform_spike"
    if weekly_due(record, now):
        return True, "weekly_cadence"
    return False, "in_cooldown"
