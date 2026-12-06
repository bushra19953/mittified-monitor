"""Feud context + prior Mittified coverage — SOP task 87.

Surfaces past feud context and prior Mittified coverage beside a
breaking update, so Zubair knows instantly whether a lead is a new
escalation or recycled drama.

Sources (local flat files only, both optional — an absent corpus reads
as "no history", never as invented history):
- ``clusters.jsonl`` (core Cluster): past event clusters; a cluster
  counts as feud context when it shares entities with the lead.
- ``leads.jsonl`` (core Lead, status ``covered``): prior Mittified
  coverage of the same entities.

Verdict rules:
- ``escalation`` — a past feud cluster has advanced past the ``claim``
  phase, or prior coverage exists and the lead brings new entities.
- ``recycled`` — prior coverage exists whose entities fully cover the
  lead's entities and no feud has advanced.
- ``new`` — no prior feud and no prior coverage.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mittified_monitor.core.models import Cluster, Lead, from_dict
from mittified_monitor.core.store import JsonlStore

#: Narrative phase order (task 72's phase machine, reused read-only).
PHASE_ORDER = {"claim": 0, "response": 1, "counter-receipt": 2, "institutional": 3}

MAX_FEUDS = 5
MAX_COVERAGE = 5


@dataclass
class FeudContext:
    prior_feuds: list = field(default_factory=list)  # [{cluster_id, phase, first_seen_at, shared}]
    prior_coverage: list = field(default_factory=list)  # [{lead_id, title, created_at, shared}]
    verdict: str = "new"  # new | escalation | recycled


def _shared(a: list, b: list) -> list[str]:
    left = {str(x) for x in (a or [])}
    return sorted(left & {str(x) for x in (b or [])})


def _phase_rank(phase: str) -> int:
    return PHASE_ORDER.get((phase or "").lower(), 0)


def feud_context(
    lead: Lead, clusters: list[Cluster], covered_leads: list[Lead]
) -> FeudContext:
    """Compute feud context + coverage verdict for one lead (pure)."""
    entities = [str(e) for e in (lead.entities or [])]
    feuds = []
    for cluster in clusters:
        shared = _shared(cluster.entities, entities)
        if not shared:
            continue
        feuds.append(
            {
                "cluster_id": cluster.cluster_id,
                "phase": cluster.phase or "claim",
                "first_seen_at": cluster.first_seen_at or "",
                "shared": shared,
            }
        )
    feuds.sort(key=lambda f: f["first_seen_at"], reverse=True)
    feuds = feuds[:MAX_FEUDS]

    coverage = []
    for covered in covered_leads:
        if (covered.status or "").lower() != "covered":
            continue
        if covered.lead_id == lead.lead_id:
            continue
        shared = _shared(covered.entities, entities)
        if not shared:
            continue
        coverage.append(
            {
                "lead_id": covered.lead_id,
                "title": covered.title or "",
                "created_at": covered.created_at or "",
                "shared": shared,
            }
        )
    coverage.sort(key=lambda c: c["created_at"], reverse=True)
    coverage = coverage[:MAX_COVERAGE]

    lead_set = {str(e) for e in entities}
    verdict = "new"
    if any(_phase_rank(f["phase"]) > 0 for f in feuds):
        verdict = "escalation"
    elif coverage and any(set(c["shared"]) >= lead_set for c in coverage):
        verdict = "recycled"
    elif feuds or coverage:
        verdict = "escalation"
    return FeudContext(prior_feuds=feuds, prior_coverage=coverage, verdict=verdict)


def load_feud_context(base: str | None, lead: Lead) -> FeudContext:
    """Read clusters + covered leads from the data dir and compute context."""
    clusters: list[Cluster] = []
    for record in JsonlStore("clusters", base=base).read_all():
        if not isinstance(record, dict):
            continue
        try:
            clusters.append(from_dict(Cluster, record))
        except TypeError:
            continue
    covered: list[Lead] = []
    for record in JsonlStore("leads", base=base).read_all():
        if not isinstance(record, dict):
            continue
        try:
            candidate = from_dict(Lead, record)
        except TypeError:
            continue
        if (candidate.status or "").lower() == "covered":
            covered.append(candidate)
    return feud_context(lead, clusters, covered)
