"""Task 99 — Judgment-only UX checks.

Human effort must stay strictly on judgment (Cover / Watch / Kill +
fact-check), never on manual scrolling, tab-hopping, or copy-pasting
URLs. This module is the testable contract for the triage UI (s09):
a lead card is compliant only when everything needed for a judgment
is present inline.
"""

from __future__ import annotations

# Fields a lead card must carry inline for a one-glance judgment.
REQUIRED_INLINE = (
    "who",             # who is involved (entities)
    "receipt",         # primary receipt (URL + timestamp)
    "why",             # why viewers care today (hook / temperature)
    "primary_clip",    # playable preview inline
    "top_comments",    # heated comments inline
    "prior_mentions",  # prior mentions from entity history inline
    "actions",         # Cover / Watch / Kill, one click each
)


def audit_lead_card(card: dict) -> list[str]:
    """Violations of the judgment-only contract, [] when compliant.

    A violation is any missing inline field, or any flag showing the
    card forces manual effort (external tabs, copy-paste, scrolling
    through a raw list).
    """
    violations = []
    for field in REQUIRED_INLINE:
        value = (card or {}).get(field)
        if value in (None, "", [], {}):
            violations.append(f"missing inline field: {field}")
    if (card or {}).get("requires_external_tabs"):
        violations.append("forces tab-hopping: open the story in the card")
    if (card or {}).get("requires_copy_paste"):
        violations.append("forces copy-paste: URLs must be actionable inline")
    if (card or {}).get("requires_manual_scroll"):
        violations.append("forces manual scrolling: pre-sort and preload")
    return violations


def is_judgment_only(card: dict) -> bool:
    """True when a card needs nothing from the human but a judgment."""
    return audit_lead_card(card) == []
