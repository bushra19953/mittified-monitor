"""Task 92 — End-of-sweep ranked shortlist, capped to ready-to-cut stories.

A lead is ready-to-cut only when it is actionable without further hunting:
it has a primary receipt (earliest receipt URL), is not blocked or
quarantined, carries no *blocking* missing-evidence flags, has a positive
score, and its signal-to-noise ratio is >= 1 (more verified receipts than
rumor). Everything else is reported back with the reason it was excluded,
so the queue stays fast and ruthless instead of an endless stream of
chatter.

DECISION 1 (Bushra, 2026-12-06): a news report counts as evidence, so a
missing primary video does NOT block a lead that carries a news report
(see ``s08_scoring.evidence.blocking_missing_evidence``). A missing
screenshot still blocks — the decision waives primary_video only.
"""

from __future__ import annotations

from mittified_monitor.core.models import Lead
from s08_scoring.evidence import blocking_missing_evidence

from .badges import badge_level

DEFAULT_CAP = 10
MIN_SNR = 1.0


def not_ready_reason(lead: Lead) -> str:
    """Why a lead is NOT ready-to-cut, or "" when it is ready (task 92)."""
    if lead.blocked_reason:
        return f"blocked: {lead.blocked_reason}"
    if lead.status == "quarantined":
        return "quarantined: unverified rumor (task 70)"
    if lead.status in ("covered", "killed"):
        return f"already {lead.status}"
    if not lead.earliest_receipt_url:
        return "no primary receipt"
    blocking = blocking_missing_evidence(lead.missing_evidence)
    if blocking:
        return "missing evidence: " + ", ".join(blocking)
    if lead.score <= 0:
        return "score not positive"
    if lead.signal_to_noise < MIN_SNR:
        return f"signal-to-noise {lead.signal_to_noise:.2f} < {MIN_SNR}"
    return ""


def is_ready_to_cut(lead: Lead) -> bool:
    return not_ready_reason(lead) == ""


def _rank_key(lead: Lead):
    # Multi-surface stories first, then score, then signal-to-noise.
    return (badge_level(lead), lead.score, lead.signal_to_noise)


def build_shortlist(leads, cap: int = DEFAULT_CAP):
    """Return (shortlist, excluded) for one sweep.

    shortlist: ready-to-cut Leads, ranked, capped to ``cap``.
    excluded: list of (lead_id, reason) for every lead left out, including
    ready leads cut by the cap ("over cap").
    """
    ready = [l for l in leads if is_ready_to_cut(l)]
    ready.sort(key=_rank_key, reverse=True)
    shortlist = ready[:cap]
    excluded = [(l.lead_id, not_ready_reason(l)) for l in leads
                if not is_ready_to_cut(l)]
    excluded.extend(
        (l.lead_id, f"over cap ({cap})") for l in ready[cap:]
    )
    return shortlist, excluded
