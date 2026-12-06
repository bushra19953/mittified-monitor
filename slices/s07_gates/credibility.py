"""Auto-learning credibility ledger (SOP task 67).

Down-ranks repeat staged-prank offenders: creators whose past "emergencies"
ended in a thumbnail reveal, music drop, or promo get their leads
down-weighted automatically. Genuine outcomes slowly restore credibility,
so one old offence does not brand a creator forever.

Storage: append-only JSONL via core.store (flat files, $0). One record per
observed outcome; the score is derived from the counts, never hand-edited.
"""

from __future__ import annotations

from dataclasses import dataclass

from mittified_monitor.core.store import JsonlStore

from .normalize import normalize_entity

# How an "emergency" that turned out staged is recognised downstream.
STAGED_ENDINGS = {"thumbnail_reveal", "music_drop", "promo"}
GENUINE_ENDINGS = {"verified_event", "third_party_confirmed", "apology_genuine"}

STORE_NAME = "credibility_ledger"


@dataclass
class LedgerRecord:
    entity: str  # canonical entity key (normalize_entity)
    outcome: str  # "staged_prank" | "genuine"
    ended_in: str = ""  # e.g. thumbnail_reveal / music_drop / promo
    recorded_at: str = ""


class CredibilityLedger:
    """Append-only ledger of per-entity staged-prank vs genuine outcomes."""

    def __init__(self, base: str | None = None):
        self._store = JsonlStore(STORE_NAME, base=base)

    def record_outcome(
        self, entity: str, outcome: str, ended_in: str = "", recorded_at: str = ""
    ) -> LedgerRecord:
        """Append one outcome. `outcome` must be 'staged_prank' or 'genuine'."""
        if outcome not in ("staged_prank", "genuine"):
            raise ValueError(f"unknown outcome: {outcome!r}")
        rec = LedgerRecord(
            entity=normalize_entity(entity),
            outcome=outcome,
            ended_in=ended_in,
            recorded_at=recorded_at,
        )
        self._store.append(
            {
                "entity": rec.entity,
                "outcome": rec.outcome,
                "ended_in": rec.ended_in,
                "recorded_at": rec.recorded_at,
            }
        )
        return rec

    def counts(self, entity: str) -> tuple[int, int]:
        """(staged_prank_count, genuine_count) for one entity."""
        key = normalize_entity(entity)
        staged = genuine = 0
        for row in self._store.read_all():
            if row.get("entity") != key:
                continue
            if row.get("outcome") == "staged_prank":
                staged += 1
            elif row.get("outcome") == "genuine":
                genuine += 1
        return staged, genuine

    def downrank_factor(self, entity: str) -> float:
        """Score multiplier for an entity: 0.5 per net staged offence.

        Each staged prank halves the factor; each genuine outcome buys back
        one halving. Floor 0.10 so a repeat offender is down-ranked, never
        silently zeroed out of the feed (zeroing would hide a real story).
        """
        staged, genuine = self.counts(entity)
        net = max(0, staged - genuine)
        return max(0.10, 0.5 ** net)

    def is_repeat_offender(self, entity: str, threshold: int = 2) -> bool:
        staged, genuine = self.counts(entity)
        return (staged - genuine) >= threshold

    def apply_to_score(self, entities: list[str], score: float) -> tuple[float, dict]:
        """Down-weight a lead score by its worst-offending entity.

        Returns (adjusted_score, detail) where detail maps entity ->
        factor for every entity that was down-ranked.
        """
        factor = 1.0
        detail: dict[str, float] = {}
        for entity in entities:
            f = self.downrank_factor(entity)
            if f < 1.0:
                detail[normalize_entity(entity)] = f
            factor = min(factor, f)
        return score * factor, detail
