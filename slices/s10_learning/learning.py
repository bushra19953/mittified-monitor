"""Task 93 — Decision learning loop.

Every human Cover / Watch / Kill decision feeds back into the scoring
weights automatically, so the filter adapts to Zubair's real taste at $0.
Weights live in a plain JSON file (task 16: inspectable, overridable,
resettable in under two minutes). Factors are multiplicative and clamped,
so no single decision can run a weight away.

Feature keys: ``platform:<name>``, ``entity:<name>`` (first 3 entities),
``temperature:<tag>``, ``surface_count:<n>``, ``creator:<handle>``.
"""

from __future__ import annotations

import json
import os

from mittified_monitor.core.models import (
    Lead,
    TriageDecision,
    data_dir,
    from_dict,
    utcnow,
)
from mittified_monitor.core.store import JsonlStore

# Multiplicative factor applied per decision action.
DECISION_FACTORS = {"cover": 1.10, "watch": 1.02, "kill": 0.90}
WEIGHT_MIN = 0.10
WEIGHT_MAX = 3.0
MAX_ENTITIES_PER_LEAD = 3

DEFAULT_WEIGHTS_PATH = os.path.join(data_dir(), "weights.json")


def _clamp(value: float) -> float:
    return max(WEIGHT_MIN, min(WEIGHT_MAX, value))


def lead_features(lead: Lead) -> list[str]:
    """Feature keys a lead contributes to the weight table."""
    features = []
    for p in lead.platforms or []:
        features.append(f"platform:{str(p).strip().lower()}")
    for e in (lead.entities or [])[:MAX_ENTITIES_PER_LEAD]:
        features.append(f"entity:{str(e).strip().lower()}")
    if lead.temperature:
        features.append(f"temperature:{lead.temperature.strip().lower()}")
    features.append(f"surface_count:{len(lead.platforms or [])}")
    return features


class Weights:
    """Plain-JSON scoring weights, loaded/saved on every decision."""

    def __init__(self, path: str | None = None):
        self.path = path or DEFAULT_WEIGHTS_PATH
        self.features: dict[str, float] = {}
        self.updated_at: str = ""
        self.load()

    def load(self) -> None:
        if not os.path.exists(self.path):
            self.features = {}
            self.updated_at = ""
            return
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.features = {k: float(v) for k, v in data.get("features", {}).items()}
        self.updated_at = data.get("updated_at", "")

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.updated_at = utcnow()
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(
                {"version": 1, "updated_at": self.updated_at,
                 "features": self.features},
                f, ensure_ascii=False, indent=2, sort_keys=True,
            )

    def get(self, feature: str) -> float:
        return self.features.get(feature, 1.0)

    def apply_decision(self, lead: Lead, decision: TriageDecision) -> dict:
        """Fold one decision into the weights and persist (task 93).

        Returns the per-feature {feature: (old, new)} changes applied.
        Raises ValueError on an unknown action — a bad decision must never
        silently move weights.
        """
        action = (decision.action or "").strip().lower()
        if action not in DECISION_FACTORS:
            raise ValueError(f"unknown triage action: {decision.action!r}")
        factor = DECISION_FACTORS[action]
        changes = {}
        for feature in lead_features(lead):
            old = self.get(feature)
            new = _clamp(old * factor)
            self.features[feature] = new
            changes[feature] = (old, new)
        self.save()
        return changes

    def adjusted_score(self, lead: Lead) -> float:
        """Base score re-weighted by learned features (all default to 1.0)."""
        multiplier = 1.0
        for feature in lead_features(lead):
            multiplier *= self.get(feature)
        # Keep the multiplier sane even when many features stack.
        multiplier = _clamp(multiplier)
        return lead.score * multiplier


def log_decision(store: JsonlStore, decision: TriageDecision) -> None:
    """Append a decision to the append-only decisions ledger."""
    from mittified_monitor.core.models import to_dict

    record = to_dict(decision)
    record.setdefault("decided_at", utcnow())
    store.append(record)


# --- Stage 6: end-to-end learning stage (tasks 93 + 96 + 97) ---------------

#: Khabri 2.0 channel id — gap mining (task 96) is Khabri-focused.
KHABRI_CHANNEL_ID = "UCud90kujwIuVfxWUhzegBrQ"

#: Ledger of decisions already folded into the weights, so a re-run never
#: compounds the same decision twice. Lives beside weights.json.
LEARNING_STATE_FILENAME = "learning_state.json"

#: Where newly found gap candidates are recorded (append-only, deduped by
#: video_id on every run).
GAP_CANDIDATES_STORE = "gap_candidates"


def _learning_state_path(base: str) -> str:
    return os.path.join(base, LEARNING_STATE_FILENAME)


def _read_learning_state(base: str) -> dict:
    """Ledger of applied decisions; corrupt/missing reads as empty."""
    path = _learning_state_path(base)
    if not os.path.exists(path):
        return {"applied_decision_ids": [], "runs": 0, "last_run_at": ""}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {"applied_decision_ids": [], "runs": 0, "last_run_at": ""}
    if not isinstance(payload, dict):
        return {"applied_decision_ids": [], "runs": 0, "last_run_at": ""}
    applied = payload.get("applied_decision_ids")
    return {
        "applied_decision_ids": list(applied) if isinstance(applied, list) else [],
        "runs": payload.get("runs", 0) if isinstance(payload.get("runs", 0), int) else 0,
        "last_run_at": str(payload.get("last_run_at", "")),
    }


def _write_learning_state(base: str, state: dict) -> None:
    os.makedirs(base, exist_ok=True)
    with open(_learning_state_path(base), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)


def _latest_leads(base: str) -> dict[str, Lead]:
    """Dedupe lead records by id, last record wins (append-only store)."""
    out: dict[str, Lead] = {}
    for record in JsonlStore("leads", base=base).read_all():
        if not isinstance(record, dict):
            continue
        try:
            lead = from_dict(Lead, record)
        except TypeError:
            continue
        if lead.lead_id:
            out[lead.lead_id] = lead
    return out


def _decision_key(row: dict) -> str:
    """Stable id for a decision row (decision_id, else lead+action+time)."""
    did = (row.get("decision_id") or "").strip()
    if did:
        return did
    return "|".join([
        str(row.get("lead_id", "")),
        str(row.get("action", "")),
        str(row.get("decided_at", "")),
    ])


def _to_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _khabri_gap_videos(base: str) -> list:
    """Recorded Khabri 2.0 packets as GapVideo inputs (task 96).

    Identified by the Khabri 2.0 channel id in the packet's feed URL (or
    the creator handle). ``has_follow_up`` is never guessed from RSS:
    it stays False, so a video is a gap only when it is old enough
    (upload_gaps' window) and no follow-up was ever recorded.
    """
    from .gap_mining import GapVideo

    videos = []
    for row in JsonlStore("packets", base=base).read_all():
        if not isinstance(row, dict):
            continue
        metrics = row.get("metrics") or {}
        feed_url = str(metrics.get("feed_url", ""))
        handle = str(row.get("creator_handle", "")).strip().lower()
        if KHABRI_CHANNEL_ID not in feed_url and handle != "khabri 2.0":
            continue
        uploaded_at = str(metrics.get("published", ""))
        videos.append(GapVideo(
            video_id=str(row.get("source_url") or row.get("packet_id") or ""),
            channel="Khabri 2.0",
            title=str(row.get("text", "")),
            uploaded_at=uploaded_at,
            views=_to_int(metrics.get("views", 0)),
            has_follow_up=False,
        ))
    return videos


def run_learning_stage(base: str | None = None) -> dict:
    """Run the stage-6 learning loop over the stores in ``base``.

    1. Fold every not-yet-applied triage decision (``decisions.jsonl``)
       into the weights via ``lead_features``; decisions whose lead is
       missing from ``leads.jsonl`` are skipped, never invented.
    2. Mine upload gaps over the recorded Khabri 2.0 packets
       (``gap_mining.upload_gaps``) and record new candidates.
    3. Run the miss-audit inputs check over ``peer_items.jsonl``; with
       no peer data the audit honestly reports nothing to audit.

    Safe to re-run: applied decisions are ledgered in
    ``learning_state.json`` and gap candidates are deduped by video_id.
    Returns a dict with decisions_seen, weights_updated, gaps_found and
    a miss_audit summary.
    """
    # Lazy imports: miss_audit imports Weights from this module, so a
    # top-level import here would be circular.
    from .gap_mining import upload_gaps
    from .miss_audit import PeerItem, apply_miss_report, audit_misses

    base = base or data_dir()
    run_at = utcnow()
    weights = Weights(path=os.path.join(base, "weights.json"))
    state = _read_learning_state(base)
    applied_ids = set(state.get("applied_decision_ids", []))

    # --- 1. Decision learning (task 93) -----------------------------------
    leads = _latest_leads(base)
    decision_rows = JsonlStore("decisions", base=base).read_all()
    decisions_seen = len(decision_rows)
    applied = 0
    skipped_missing_lead = 0
    skipped_unknown_action = 0
    skipped_already_applied = 0
    for row in decision_rows:
        if not isinstance(row, dict):
            continue
        key = _decision_key(row)
        if key in applied_ids:
            skipped_already_applied += 1
            continue
        lead = leads.get(str(row.get("lead_id", "")))
        if lead is None:
            skipped_missing_lead += 1
            continue
        try:
            decision = from_dict(TriageDecision, row)
            weights.apply_decision(lead, decision)
        except ValueError:
            skipped_unknown_action += 1
            continue
        applied += 1
        applied_ids.add(key)
    weights_updated = applied > 0

    # --- 2. Gap mining (task 96) ------------------------------------------
    gaps = upload_gaps(_khabri_gap_videos(base))
    gap_store = JsonlStore(GAP_CANDIDATES_STORE, base=base)
    known_gap_ids = {
        str(r.get("video_id", "")) for r in gap_store.read_all()
        if isinstance(r, dict)
    }
    gap_candidates_recorded = 0
    for gap in gaps:
        if not gap.video_id or gap.video_id in known_gap_ids:
            continue
        gap_store.append({
            "video_id": gap.video_id,
            "channel": gap.channel,
            "title": gap.title,
            "uploaded_at": gap.uploaded_at,
            "found_at": run_at,
            "source": "learning-stage",
        })
        known_gap_ids.add(gap.video_id)
        gap_candidates_recorded += 1
    # No recorded comments exist in the packet stores (RSS packets carry
    # titles only), so orphaned-demand mining has nothing honest to read.
    orphaned_comments_checked = 0

    # --- 3. Miss audit (task 97) ------------------------------------------
    peer_rows = JsonlStore("peer_items", base=base).read_all()
    if not peer_rows:
        miss_audit = {
            "summary": "no peer data, nothing to audit",
            "checked_peers": 0,
            "missed_items": 0,
            "missed_creators": 0,
            "missed_slang": 0,
            "missed_clusters": 0,
        }
    else:
        our_entities = set()
        for lead in leads.values():
            our_entities.update(str(e).strip().lower() for e in lead.entities or [])
        known_entities = set()
        for rec in JsonlStore("graph_state", base=base).read_all():
            if not isinstance(rec, dict):
                continue
            nodes = rec.get("nodes", [rec] if "canonical_name" in rec else [])
            for node in nodes:
                if isinstance(node, dict):
                    if node.get("canonical_name"):
                        known_entities.add(str(node["canonical_name"]).strip().lower())
                    for alias in (node.get("aliases") or {}).values():
                        known_entities.add(str(alias).strip().lower())
        peers = [
            PeerItem(peer=str(r.get("peer", "")), title=str(r.get("title", "")),
                     entities=list(r.get("entities", []) or []),
                     slang=list(r.get("slang", []) or []),
                     region=str(r.get("region", "")),
                     published_at=str(r.get("published_at", "")),
                     views=_to_int(r.get("views", 0)))
            for r in peer_rows if isinstance(r, dict)
        ]
        report = audit_misses(our_entities, peers, known_entities, [])
        applied_summary = apply_miss_report(
            weights, report,
            candidate_store=JsonlStore("candidates", base=base),
            audit_store=JsonlStore("miss_audits", base=base),
        )
        miss_audit = {
            "summary": (
                f"checked {report.checked_peers} peer items, "
                f"{report.missed_items} missed, "
                f"{len(report.missed_creators)} missed creators, "
                f"{len(report.missed_slang)} missed slang, "
                f"{len(report.missed_clusters)} missed clusters"
            ),
            "checked_peers": report.checked_peers,
            "missed_items": report.missed_items,
            "missed_creators": len(report.missed_creators),
            "missed_slang": len(report.missed_slang),
            "missed_clusters": len(report.missed_clusters),
            "applied": {
                k: v for k, v in applied_summary.items()
                if k != "weight_changes"
            },
        }

    # --- Ledger (idempotency) ----------------------------------------------
    state["applied_decision_ids"] = sorted(applied_ids)
    state["runs"] = int(state.get("runs", 0)) + 1
    state["last_run_at"] = run_at
    _write_learning_state(base, state)

    return {
        "run_at": run_at,
        "base": base,
        "decisions_seen": decisions_seen,
        "decisions_applied": applied,
        "decisions_skipped_already_applied": skipped_already_applied,
        "decisions_skipped_missing_lead": skipped_missing_lead,
        "decisions_skipped_unknown_action": skipped_unknown_action,
        "weights_updated": weights_updated,
        "weights_path": weights.path,
        "weights_features": len(weights.features),
        "gaps_found": len(gaps),
        "gap_candidates_recorded": gap_candidates_recorded,
        "orphaned_comments_checked": orphaned_comments_checked,
        "miss_audit": miss_audit,
    }
