"""Triage decisions — SOP tasks 83, 84.

One instant action per lead (Cover / Watch / Kill), zero mandatory forms,
tags, or typing. Every click auto-saves: the decision is appended to the
audit log (``decisions.jsonl``) AND the fast state snapshot
(``triage_state.json``) is rewritten atomically, so an interruption
mid-review never loses progress.

State is the single source of truth for "already decided". Lead records in
``leads.jsonl`` are NOT rewritten here: the pipeline (s07/s08) owns lead
status, and a later re-score appending a fresh Lead copy must never
resurrect a decided lead. The queue builder excludes by triage state,
never by lead status alone.
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid

from mittified_monitor.core.models import TriageDecision, data_dir, utcnow
from mittified_monitor.core.store import JsonlStore

ACTIONS = ("cover", "watch", "kill")

#: Where the per-lead decision snapshot lives (inside the data dir).
STATE_FILENAME = "triage_state.json"


def _state_path(base: str | None = None) -> str:
    return os.path.join(base or data_dir(), STATE_FILENAME)


def read_triage_state(base: str | None = None) -> dict:
    """Return ``{lead_id: {"action": ..., "decided_at": ...}}``.

    Missing or corrupt state reads as empty — a lost snapshot must never
    block triage; the append-only decisions log remains the audit trail.
    """
    path = _state_path(base)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    out = {}
    for lead_id, entry in payload.items():
        if isinstance(entry, dict) and entry.get("action") in ACTIONS:
            out[str(lead_id)] = {
                "action": entry["action"],
                "decided_at": str(entry.get("decided_at", "")),
            }
    return out


def _atomic_write_json(path: str, payload: dict) -> None:
    """Write JSON atomically: temp file in the same dir + os.replace.

    os.replace is atomic on Windows (and POSIX), so a crash mid-write
    leaves either the old state or the new state, never a torn file.
    """
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".triage_state_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def decide(
    base: str | None,
    lead_id: str,
    action: str,
    actor: str = "zubair",
    now: str | None = None,
) -> TriageDecision:
    """Record one Cover / Watch / Kill click and auto-save it.

    Appends the decision to ``decisions.jsonl`` (audit + s10 learning
    input) and rewrites ``triage_state.json`` atomically. Raises
    ValueError on an unknown action or an empty lead id — a bad click
    must fail loudly, never silently record the wrong thing.
    """
    if action not in ACTIONS:
        raise ValueError(f"unknown triage action: {action!r} (want one of {ACTIONS})")
    lead_id = (lead_id or "").strip()
    if not lead_id:
        raise ValueError("lead_id must not be empty")

    decision = TriageDecision(
        decision_id=f"dec-{uuid.uuid4().hex[:12]}",
        lead_id=lead_id,
        action=action,
        decided_at=now or utcnow(),
        actor=actor,
    )
    JsonlStore("decisions", base=base).append(
        {
            "decision_id": decision.decision_id,
            "lead_id": decision.lead_id,
            "action": decision.action,
            "decided_at": decision.decided_at,
            "actor": decision.actor,
        }
    )
    state = read_triage_state(base)
    state[lead_id] = {"action": action, "decided_at": decision.decided_at}
    _atomic_write_json(_state_path(base), state)

    # Task 93 — the filter adapts on the click itself, not on a later
    # batch: fold this decision into the scoring weights now (Cover
    # lifts the lead's platform/entity/temperature weights, Kill drops
    # them) and ledger the decision id so run_learning_stage never
    # applies the same click twice. A missing lead record (decision
    # without a lead on file) or any learning failure must never fail
    # the click itself — the decision above is already saved, and the
    # learning stage will pick the row up on its next pass.
    _apply_decision_to_weights(base, lead_id, decision)
    return decision


def _apply_decision_to_weights(base: str | None, lead_id: str,
                               decision: TriageDecision) -> dict:
    """Fold one recorded decision into ``weights.json`` (task 93).

    Returns the per-feature {feature: (old, new)} changes, or {} when
    the lead is not on file / learning is unavailable. Never raises.
    """
    try:
        from s10_learning.learning import (
            Weights,
            is_decision_applied,
            mark_decision_applied,
        )
        from mittified_monitor.core.models import Lead, from_dict
    except Exception:
        return {}
    try:
        if is_decision_applied(base or data_dir(), decision.decision_id):
            return {}
        lead = None
        for record in JsonlStore("leads", base=base).read_all():
            if not isinstance(record, dict):
                continue
            try:
                candidate = from_dict(Lead, record)
            except TypeError:
                continue
            if candidate.lead_id == lead_id:
                lead = candidate  # last record wins (append-only store)
        if lead is None:
            return {}
        weights = Weights(path=os.path.join(base or data_dir(), "weights.json"))
        changes = weights.apply_decision(lead, decision)
        mark_decision_applied(base or data_dir(), decision.decision_id)
        return changes
    except Exception:
        return {}


def decided_action(base: str | None, lead_id: str) -> str | None:
    """Return the recorded action for a lead, or None if undecided."""
    entry = read_triage_state(base).get(lead_id)
    return entry["action"] if entry else None
