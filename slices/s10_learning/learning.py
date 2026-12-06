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
        return {"applied_decision_ids": [], "applied_convergence_lead_ids": [],
                "runs": 0, "last_run_at": ""}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {"applied_decision_ids": [], "applied_convergence_lead_ids": [],
                "runs": 0, "last_run_at": ""}
    if not isinstance(payload, dict):
        return {"applied_decision_ids": [], "applied_convergence_lead_ids": [],
                "runs": 0, "last_run_at": ""}
    applied = payload.get("applied_decision_ids")
    conv = payload.get("applied_convergence_lead_ids")
    return {
        "applied_decision_ids": list(applied) if isinstance(applied, list) else [],
        "applied_convergence_lead_ids": list(conv) if isinstance(conv, list) else [],
        "runs": payload.get("runs", 0) if isinstance(payload.get("runs", 0), int) else 0,
        "last_run_at": str(payload.get("last_run_at", "")),
    }


def _write_learning_state(base: str, state: dict) -> None:
    os.makedirs(base, exist_ok=True)
    with open(_learning_state_path(base), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)


def mark_decision_applied(base: str, decision_id: str) -> None:
    """Ledger one decision id as already folded into the weights.

    Used by the live decision path (``s09_triage.decide`` applies the
    decision immediately, task 93), so a later ``run_learning_stage``
    pass over the same ``decisions.jsonl`` ledger never compounds the
    same click twice. Idempotent; corrupt/missing state reads as empty.
    """
    if not decision_id:
        return
    state = _read_learning_state(base)
    applied = set(state.get("applied_decision_ids", []))
    if decision_id in applied:
        return
    applied.add(decision_id)
    state["applied_decision_ids"] = sorted(applied)
    _write_learning_state(base, state)


def is_decision_applied(base: str, decision_id: str) -> bool:
    """True when ``decision_id`` is already folded into the weights."""
    if not decision_id:
        return False
    return decision_id in set(
        _read_learning_state(base).get("applied_decision_ids", []))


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


def _khabri_video_ids(base: str) -> set[str]:
    """YouTube video ids of the recorded Khabri 2.0 clips (task 96).

    Parsed from each Khabri clip packet's ``source_url`` (``v=<id>``);
    the packet's own ``packet_id`` is a store id, not the video id.
    """
    import re

    ids: set[str] = set()
    for row in JsonlStore("packets", base=base).read_all():
        if not isinstance(row, dict):
            continue
        metrics = row.get("metrics") or {}
        feed_url = str(metrics.get("feed_url", ""))
        handle = str(row.get("creator_handle", "")).strip().lower()
        if KHABRI_CHANNEL_ID not in feed_url and handle != "khabri 2.0":
            continue
        match = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})",
                          str(row.get("source_url", "")))
        if match:
            ids.add(match.group(1))
    return ids


def _khabri_comments(base: str) -> list[dict]:
    """Recorded comments on Khabri 2.0 videos (task 96).

    YouTube comment packets carry the parent video in
    ``metrics.video_id`` (written by the youtube_comments collector);
    only comments whose video is a recorded Khabri clip count — a
    comment on another creator's video is not Khabri demand.
    """
    video_ids = _khabri_video_ids(base)
    comments = []
    for row in JsonlStore("packets", base=base).read_all():
        if not isinstance(row, dict):
            continue
        if row.get("platform") != "youtube" or row.get("kind") != "comment":
            continue
        metrics = row.get("metrics") or {}
        if str(metrics.get("video_id", "")) not in video_ids:
            continue
        comments.append({
            "video_id": str(metrics.get("video_id", "")),
            "comment": str(row.get("text", "")),
            "author": str(row.get("creator_handle", "")),
            "published_at": str(metrics.get("published", "")),
            "like_count": _to_int(metrics.get("like_count", 0)),
        })
    return comments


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


def run_learning_stage(base: str | None = None,
                       fetch_views: bool = False,
                       fetch_fn=None) -> dict:
    """Run the stage-6 learning loop over the stores in ``base``.

    1. Fold every not-yet-applied triage decision (``decisions.jsonl``)
       into the weights via ``lead_features``; decisions whose lead is
       missing from ``leads.jsonl`` are skipped, never invented.
    2. Mine upload gaps over the recorded Khabri 2.0 packets
       (``gap_mining.upload_gaps``) and record new candidates.
    3. Run the miss-audit inputs check over ``peer_items.jsonl``; with
       no peer data the audit honestly reports nothing to audit.
    4. Race tracking (task 95): win/loss from recorded upload
       timestamps; a win promotes the first surface.
    5. HEADLESS objective learning (Blocker 1): with
       ``fetch_views=True`` the view-tracking stage first re-checks
       tracked videos' view counts (yt-dlp, bounded, paced) into
       ``view_series.jsonl``; then ``apply_objective_learning`` folds
       stored breakouts, race-breakout wins and cross-surface
       convergence into the weights — with ZERO human clicks and no
       triage decision required. ``fetch_views`` defaults to False so
       a plain stage run never touches the network; the scheduler (or
       a ``--view-tracking`` pass) enables it at the stage boundary.
    6. Fold any already-recorded 7d video outcomes into the weights
       and recalibrate the velocity threshold from them.

    Safe to re-run: applied decisions are ledgered in
    ``learning_state.json`` and gap candidates are deduped by video_id.
    Returns a dict with decisions_seen, weights_updated, gaps_found and
    a miss_audit summary.
    """
    # Lazy imports: miss_audit imports Weights from this module, so a
    # top-level import here would be circular.
    from .gap_mining import upload_gaps
    from .miss_audit import (PeerItem, apply_miss_report, audit_misses,
                             write_peer_items)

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
    # Orphaned demand (task 96): mine the RECORDED comments on Khabri
    # 2.0 videos for unanswered part-2 / coverage / song-name asks.
    # Nothing is fetched here — the comments already sit in
    # packets.jsonl (youtube_comments collector). Hits are deduped by
    # (video_id, comment) into orphaned_demand.jsonl.
    from .gap_mining import orphaned_demand

    khabri_comments = _khabri_comments(base)
    orphaned_comments_checked = len(khabri_comments)
    demand_hits = orphaned_demand([c["comment"] for c in khabri_comments])
    demand_store = JsonlStore("orphaned_demand", base=base)
    known_demand = {
        (str(r.get("video_id", "")), str(r.get("comment", "")))
        for r in demand_store.read_all() if isinstance(r, dict)
    }
    orphaned_demand_recorded = 0
    # Re-join each hit to its comment row (phrase match is on text).
    hit_texts = {h["comment"] for h in demand_hits}
    for comment in khabri_comments:
        if comment["comment"] not in hit_texts:
            continue
        key = (comment["video_id"], comment["comment"])
        if key in known_demand:
            continue
        phrase = next(
            (h["phrase"] for h in demand_hits
             if h["comment"] == comment["comment"]), "")
        demand_store.append({
            "video_id": comment["video_id"],
            "comment": comment["comment"],
            "phrase": phrase,
            "author": comment["author"],
            "published_at": comment["published_at"],
            "like_count": comment["like_count"],
            "found_at": run_at,
            "source": "learning-stage",
        })
        known_demand.add(key)
        orphaned_demand_recorded += 1

    # --- 3. Miss audit (task 97) ------------------------------------------
    # Peer items are PRODUCED from the store first (task 97): peer
    # clips/posts by Khabri 2.0, Soomro Says, Ducky and Rajab in
    # packets.jsonl become peer_items.jsonl, so the audit always has
    # data when the store has peer coverage. With no peer packets at
    # all, the audit honestly reports nothing to audit.
    peer_production = write_peer_items(base)
    peer_rows = JsonlStore("peer_items", base=base).read_all()
    if not peer_rows:
        miss_audit = {
            "summary": "no peer data, nothing to audit",
            "checked_peers": 0,
            "missed_items": 0,
            "missed_creators": 0,
            "missed_slang": 0,
            "missed_clusters": 0,
            "peer_items_built": peer_production["built"],
            "peer_items_recorded": peer_production["recorded"],
        }
    else:
        our_entities = set()
        for lead in leads.values():
            our_entities.update(str(e).strip().lower() for e in lead.entities or [])
        # "Known" for the audit is what WE have already covered or
        # recruited — NOT every name in the entity graph. Peer entities
        # are grounded in graph names (write_peer_items), so passing
        # the whole graph as "known" would report zero missed creators
        # by construction: a peer covering Rajab Butt IS a miss when
        # none of our leads covers him, however well the graph knows
        # the name. The ours-overlap above is the coverage test.
        known_entities: set[str] = set()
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
            "peer_items_built": peer_production["built"],
            "peer_items_recorded": peer_production["recorded"],
            "applied": {
                k: v for k, v in applied_summary.items()
                if k != "weight_changes"
            },
        }

    # --- 4. Race tracking (task 95) ---------------------------------------
    # Build RaceRecords from the recorded packets (Mittified uploads vs
    # Khabri 2.0 / Soomro Says uploads on the same story), compute
    # win/loss from their real upload timestamps, and promote the
    # first surface on a win. Records are deduped by story_id into
    # races.jsonl; a re-run recomputes from the same packets and adds
    # nothing new.
    from .race import (build_race_records, lead_minutes,
                       promote_first_surface, win_loss)

    race_records = build_race_records(
        JsonlStore("packets", base=base).read_all())
    race_store = JsonlStore("races", base=base)
    known_races = {
        (str(r.get("story_id", "")), str(r.get("competitor", "")))
        for r in race_store.read_all() if isinstance(r, dict)
    }
    races_recorded = 0
    races_won = races_lost = races_promoted = 0
    for rec in race_records:
        outcome = win_loss(rec)
        if outcome == "win":
            races_won += 1
        elif outcome == "loss":
            races_lost += 1
        key = (rec.story_id, rec.competitor)
        if key in known_races:
            continue
        if outcome == "win" and promote_first_surface(weights, rec):
            races_promoted += 1
        race_store.append({
            "story_id": rec.story_id,
            "competitor": rec.competitor,
            "competitor_upload_ts": rec.competitor_upload_ts,
            "mittified_upload_ts": rec.mittified_upload_ts,
            "lead_minutes": lead_minutes(rec),
            "win_loss": outcome,
            "first_surface": rec.first_surface,
            "match_tokens": list(rec.match_tokens or []),
            "recorded_at": run_at,
            "source": "learning-stage",
        })
        known_races.add(key)
        races_recorded += 1

    # --- 4b. Headless objective learning (Blocker 1) ----------------------
    # Zero human clicks: with fetch_views the view-tracking stage
    # re-checks tracked videos (bounded, paced, OUTSIDE sweep.py) and
    # stores the time series; the pure step then folds stored
    # breakouts / race-breakout wins / cross-surface convergence into
    # the weights. Decisions are NOT read here — they are one more
    # optional signal in step 1, never a requirement for learning.
    from .view_tracking import (apply_objective_learning,
                                run_view_tracking_stage)

    view_tracking = None
    if fetch_views:
        view_tracking = run_view_tracking_stage(base, fetch_fn=fetch_fn)
    objective_learning = apply_objective_learning(base, weights)

    # --- 5. Recorded performance (tasks 94 + 98) ------------------------
    # Fold any already-recorded 7d video outcomes into the weights and
    # recalibrate the velocity threshold from them. No network here —
    # fetching lives in run_performance_stage; this step only applies
    # what is already on disk, so the pipeline's learning stage moves
    # weights + thresholds on every run that has performance data.
    from .performance import apply_recorded_performance

    performance = apply_recorded_performance(base)

    # --- Ledger (idempotency) ----------------------------------------------
    # weights_updated is about the WEIGHTS, not the clicks: objective
    # outcomes move them with zero decisions on file.
    weights_updated = bool(
        weights_updated
        or objective_learning["breakouts_applied"]
        or objective_learning["race_breakouts_applied"]
        or objective_learning["convergence_applied"]
        or performance["applied"])
    # Re-read: apply_objective_learning may have ledgered convergence
    # ids into learning_state.json after this run's first read; writing
    # the stale copy back would silently drop them.
    state = _read_learning_state(base)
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
        "orphaned_demand_found": len(demand_hits),
        "orphaned_demand_recorded": orphaned_demand_recorded,
        "races_built": len(race_records),
        "races_recorded": races_recorded,
        "races_won": races_won,
        "races_lost": races_lost,
        "races_promoted": races_promoted,
        "view_tracking": view_tracking,
        "objective_learning": objective_learning,
        "performance": performance,
        "miss_audit": miss_audit,
    }
