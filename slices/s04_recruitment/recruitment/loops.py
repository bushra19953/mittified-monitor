"""Task 37 — downrank recycled loops between exhausted legacy creators.

A feud loop that keeps re-running with no new proof gets its rank multiplier
cut, so it stops hogging the queue. A fresh shock — FIR, leaked receipt,
rising challenger, legal notice, or a genuinely new receipt — mutates the
story and restores the loop to full rank. Pure functions; inputs are never
mutated (copies are returned).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from ._time import age_days, parse_ts
from .models import LoopRecord, Shock

SHOCK_KINDS = ("fir", "leaked_receipt", "rising_challenger", "legal_notice", "new_receipt")
SHOCK_WINDOW_DAYS = 30
DOWNRANK_FACTOR = 0.5
DOWNRANK_FLOOR = 0.1


def shock_mutates_loop(
    shock: Shock,
    loop: LoopRecord,
    now: datetime,
    window_days: int = SHOCK_WINDOW_DAYS,
) -> bool:
    """True when a shock is fresh, of a mutating kind, and touches the loop."""
    if shock.kind not in SHOCK_KINDS:
        return False
    if not (set(shock.entity_ids) & set(loop.pair)):
        return False
    detected = parse_ts(shock.detected_at)
    if detected is None:
        return False
    age = age_days(detected, now)
    return age is not None and 0 <= age <= window_days


def apply_loop_downrank(
    loops: list[LoopRecord],
    shocks: list[Shock],
    now: datetime,
    shock_window_days: int = SHOCK_WINDOW_DAYS,
    downrank_factor: float = DOWNRANK_FACTOR,
) -> list[LoopRecord]:
    """Re-rank every loop. Returns new records; inputs untouched.

    - Fresh shock touching the pair -> multiplier 1.0, status "mutated"
      (a fresh shock mutates the story whether or not the loop was
      previously downranked), last_shock_at stamped.
    - No fresh shock and loop_count >= 2 (recycled) -> multiplier cut by the
      factor (floor 0.1), status "downranked".
    - First-time loop with no shock -> unchanged.
    """
    out: list[LoopRecord] = []
    for loop in loops:
        fresh = [
            s
            for s in shocks
            if shock_mutates_loop(s, loop, now, window_days=shock_window_days)
        ]
        if fresh:
            latest = max(s.detected_at for s in fresh)
            out.append(
                replace(
                    loop,
                    rank_multiplier=1.0,
                    status="mutated",
                    last_shock_at=latest,
                )
            )
        elif loop.loop_count >= 2:
            out.append(
                replace(
                    loop,
                    rank_multiplier=max(
                        DOWNRANK_FLOOR, loop.rank_multiplier * downrank_factor
                    ),
                    status="downranked",
                )
            )
        else:
            out.append(loop)
    return out


def record_loop(
    loops: dict, pair, now: str, shock: Shock | None = None
) -> LoopRecord:
    """Bump (or create) the loop record for an entity pair.

    `loops` is a dict keyed by frozenset pair, as kept by the pipeline.
    Returns the updated record.
    """
    key = frozenset(pair)
    existing = loops.get(key)
    if existing is None:
        record = LoopRecord(pair=key, loop_count=1)
    else:
        record = replace(existing, loop_count=existing.loop_count + 1)
    if shock is not None:
        record = replace(record, last_shock_at=shock.detected_at)
    loops[key] = record
    return record
