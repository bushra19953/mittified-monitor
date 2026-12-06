"""Mittified Monitor — Blocker 6 acceptance checklist (PREPARED, NOT RUN).

Status: READY (script proven to execute against a COPY of the live store),
not DONE. The live acceptance run is BLOCKED on (a) the corpus files
(Table data.csv + entity list/weights, not yet received) and (b) the target
machine (Windows venv run). Do NOT run this against the live store as the
acceptance verdict until both arrive and the pipeline has had a clean run
(see "HOW TO RUN THE LIVE ACCEPTANCE" below).

What it checks (in order), against one store dir (``--data``):

  1. queue >= 3
       ``s09_triage.queue.build_morning_queue`` rebuilt on a TEMP COPY of
       the store (the real queue code path; the copy exists because the
       queue builder can write flash_state.json, and this script never
       writes to the store it checks). PASS iff len(shortlist) >= 3.
       Expected day-1 queue (venv_runbook 6d, after the Q1 evidence fix):
       FWICE (8.0), Ducky's Father GTA 6 (7.0), DHA maid apology (1.5).
  2. velocity > 0
       At least one SCORED lead carries a measured velocity above zero.
       Evidence tiers, first hit wins:
         (a) stored per-lead ``velocity_ratio`` / ``velocity_z`` fields on
             a leads.jsonl row (the s03 -> s08 wiring, when it lands);
         (b) ``velocity.jsonl`` readings with ratio > 0;
         (c) RECOMPUTED from the store with the owning slice's own
             function: ``s03_graph.mention_velocity.mention_series`` over
             packets.jsonl (published clock) + ``velocity_for_entity``
             per scored lead's entities (resolved to roster spellings on
             the normalised form — lead entities are stored normalised,
             the roster holds canonical spellings), ``now`` = newest
             published date in the corpus. PASS iff some scored lead has
             a MEASURED velocity_ratio > 0 (a real ratio, not None — a
             first sighting with no baseline is unmeasurable, not zero).
             The detail line also reports the stricter spike bar
             (ratio >= 2.0 and z >= 2.0, the ``_velocity_bonus`` gate):
             velocity below that bar is real but would not fire the
             scorer's velocity bonus. The series is built only over the
             roster names scored leads resolve to, so the pass stays in
             minutes.
       Tier (c) measures what the data says; it does NOT prove the
       pipeline's scorer saw the velocity (see AWAITING FEATURE below).
  3. spillover active
       The spillover stage ran in the pipeline AND produced events on the
       store. Contract: an event artifact exists with >= 1 event AND
       there is evidence the stage ran in this pipeline run. Artifact
       names accepted: ``correlated_stories.jsonl`` (the output of
       ``s05_spillover.correlation.run_correlation_stage``, the only s05
       stage entry point with a file contract) or ``spillover_events.jsonl``
       (``SpilloverEvent`` rows from ``s05_spillover.spillover``).
       Stage-ran evidence: a spillover/correlation line in the pipeline
       log (``--pipeline-log``), or the artifact mtime >= ``--run-started-at``.
  4. deterministic IDs identical across 2 consecutive rebuilds
       The gates stage (where cluster/lead IDs are minted:
       ``lead-<cluster-id>``, ``cluster-<sha256 of earliest primary URL>``
       via ``s07_gates.clustering.deterministic_cluster_id``) is run
       TWICE with ``rebuild=True`` on a TEMP COPY of the store, and the
       full sets of cluster_ids + lead_ids are compared. PASS iff the
       symmetric-difference count is 0. NOTE: this is deliberately NOT a
       literal double ``--pipeline`` run — a second live pipeline run
       sweeps NEW packets in (inputs change, so IDs legitimately change),
       and ``__main__`` calls the gates stage WITHOUT rebuild, so it
       skips existing clusters and would pass vacuously. The double
       rebuild on a frozen copy is the real determinism proof.
  5. weights.json written by s10
       ``weights.json`` exists, parses (``version == 1``), was written by
       the s10 learning stage during THIS run, and at least one weight
       differs from its default (default for any feature is 1.0;
       ``Weights.get`` returns 1.0 for an unseen feature). Written-by-
       this-run evidence, best first: ``--weights-mtime-before`` (epoch
       seconds recorded before the pipeline run; file mtime must be
       after it), else ``--run-started-at`` (``updated_at`` must be at/after
       it), else the fallback comparison against
       ``learning_state.json`` ``last_run_at`` (weights are saved during
       ``run_learning_stage``, the state is written at its end, so
       ``updated_at`` must be within 1h before ``last_run_at``).
       CAVEAT: ``run_learning_stage`` only rewrites weights.json when
       learning actually moves a weight (a new triage decision, a miss-
       audit hit, a race win, or a recorded 7d performance outcome). A
       run with no new learning signal legitimately leaves the file
       untouched, and check 5 then FAILS honestly — the acceptance run
       needs at least one new decision/outcome on the store first.

AWAITING FEATURE (checks written against the documented output contract,
currently unpassable on the live store — see each check's detail line):
  * Check 2, tiers (a)/(b): ``__main__._run_pipeline`` calls
    ``run_scoring_stage(base)`` with no ``early_by_lead`` argument, so no
    measured velocity ever reaches the scorer; ``derive_early_signals``
    never invents velocity, and the computed ``velocity_bonus`` is NOT
    persisted on the Lead row (``apply_to_lead`` writes only score + SNR).
    Until the s03 -> s08 wiring lands, only tier (c) (recompute) can pass.
  * Check 3: ``detect_spillover`` / ``run_correlation_stage`` have NO
    production caller and ``__main__`` has NO spillover stage; there is no
    ``correlated_stories.jsonl`` or ``spillover_events.jsonl`` in the live
    store (spillover wiring is in build by another coordinator). The
    check is implemented against the contract above and will FAIL until
    that wiring lands and a pipeline run produces events.

HOW TO RUN THE LIVE ACCEPTANCE (target machine, Windows venv, repo root):
  1. Record the pre-run weights marker (cmd):
       for /f %t in ('powershell -c "[int][double]::Parse((Get-Date -UFormat %s))"') do set WM_BEFORE=%t
     (or: ``.venv\\Scripts\\python.exe -c "import os,time; print(os.path.getmtime(r'%LOCALAPPDATA%\\MittifiedMonitor\\weights.json'))"``)
  2. Note the run start time (UTC, ISO-8601), then run the pipeline twice
     only if the store was reset between runs is NOT needed — ONE pipeline
     run is enough; check 4 does its own double rebuild on a copy:
       set PYTHONPATH=src;slices
       .venv\\Scripts\\python.exe -m mittified_monitor --pipeline > pipeline_run.log 2>&1
       echo exit=%ERRORLEVEL%   (must be 0; a non-zero pipeline fails acceptance outright)
  3. Run this script against the LIVE data dir:
       .venv\\Scripts\\python.exe verification\\acceptance_check.py --data %LOCALAPPDATA%\\MittifiedMonitor --pipeline-log pipeline_run.log --weights-mtime-before %WM_BEFORE%
     Linux equivalent (this VM, store copy):
       PYTHONPATH=src:slices .venv/bin/python verification/acceptance_check.py --data <store-copy> [--pipeline-log pipeline_run.log] [--weights-mtime-before <epoch>]
  4. All five lines must read PASS. Any FAIL (including AWAITING FEATURE)
     blocks acceptance; exit code is non-zero.

EXPECTED OUTPUT FOR A PASSING RUN (values will differ):
  [1/5] queue >= 3 ............ PASS  queue=3  (FWICE 8.0, Ducky's Father GTA 6 7.0, DHA maid apology 1.5)
  [2/5] velocity > 0 .......... PASS  max_ratio=4.00 z=3.00 (entity '...', lead lead-cluster-...)
  [3/5] spillover active ...... PASS  events=2 (correlated_stories.jsonl), stage-ran: pipeline log line '...'
  [4/5] deterministic IDs ..... PASS  diff=0 (clusters=..., leads=... identical across 2 rebuilds)
  [5/5] weights.json by s10 ... PASS  features=... differing=... updated_at=... (mtime after pre-run marker)
  ACCEPTANCE: 5/5 PASS

Per-check runs (testing only — a subset verdict is NOT acceptance):
  .venv\\Scripts\\python.exe verification\\acceptance_check.py --data <copy> --checks 1,4

This script NEVER writes to ``--data``: checks 1 and 4 work on temp
copies (tempfile.mkdtemp, removed afterwards); checks 2, 3, 5 are pure
reads. It never touches the network. Exit code 0 iff every selected
check passes, else 1 (2 = usage error).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# Repo root = parent of verification/ (this file lives in verification/).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_REPO_ROOT, "src"), os.path.join(_REPO_ROOT, "slices")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

QUEUE_MIN = 3
# Same thresholds the scorer gates the velocity bonus on (s08_scoring:
# VELOCITY_SPIKE_RATIO = 2.0, z >= 2.0) and s03 mention_velocity
# (SPIKE_RATIO = 2.0, SPIKE_Z = 2.0).
VELOCITY_MIN_RATIO = 2.0
VELOCITY_MIN_Z = 2.0
WEIGHT_DEFAULT = 1.0
# Artifact names accepted as "the spillover stage produced events".
SPILLOVER_ARTIFACTS = ("correlated_stories.jsonl", "spillover_events.jsonl")


@dataclass
class CheckResult:
    number: int
    name: str
    passed: bool
    value: str
    detail: str = ""
    awaiting_feature: bool = False

    def line(self) -> str:
        verdict = "PASS" if self.passed else "FAIL"
        suffix = "  [AWAITING FEATURE]" if self.awaiting_feature else ""
        return f"[{self.number}/5] {self.name} ... {verdict}  {self.value}{suffix}"

    def as_dict(self) -> dict:
        return {
            "check": self.number,
            "name": self.name,
            "passed": self.passed,
            "value": self.value,
            "detail": self.detail,
            "awaiting_feature": self.awaiting_feature,
        }


# --- small read helpers (pure reads; never write to the store) ---------------

def read_jsonl(path: str) -> list[dict]:
    rows: list[dict] = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def read_json(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def latest_rows(rows: list[dict], key: str) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for row in rows:
        if row.get(key):
            latest[str(row[key])] = row
    return latest


def parse_iso(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def copy_store_minimal(src: str, dst: str) -> None:
    """Copy the flat files a stage needs (top-level *.jsonl/*.json/*.ini).

    Skips snapshots/ and raw/ (bulk evidence, not needed by gates/queue)
    so the copy stays fast. Never copies INTO the source dir.
    """
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        if name.endswith((".jsonl", ".json", ".ini")):
            path = os.path.join(src, name)
            if os.path.isfile(path):
                shutil.copy2(path, os.path.join(dst, name))


# --- check 1: queue >= 3 ------------------------------------------------------

def check_queue(data_dir: str, pipeline_log: str | None) -> CheckResult:
    tmp = tempfile.mkdtemp(prefix="mittified_accept_queue_")
    try:
        copy_store_minimal(data_dir, tmp)
        from s09_triage.queue import build_morning_queue

        queue = build_morning_queue(base=tmp)
        n = len(queue.shortlist)
        ids = [getattr(lead, "lead_id", "?") for lead in queue.shortlist]
        scores = [getattr(lead, "score", 0.0) for lead in queue.shortlist]
        shown = ", ".join(
            f"{lid} ({s})" for lid, s in zip(ids, scores)) or "(empty)"
        log_note = ""
        if pipeline_log and os.path.exists(pipeline_log):
            with open(pipeline_log, encoding="utf-8", errors="replace") as f:
                text = f.read()
            for line in text.splitlines():
                if line.strip().startswith("queue:"):
                    log_note = f" Pipeline log: '{line.strip()}'."
                    break
        return CheckResult(
            1, "queue >= 3", n >= QUEUE_MIN, f"queue={n}  [{shown}]",
            detail=(f"MorningQueue.shortlist on a temp copy of the store; "
                    f"considered={queue.total_considered} eligible leads, "
                    f"excluded={len(queue.excluded)} with named reasons."
                    + log_note),
        )
    except Exception as exc:  # noqa: BLE001 — a check that errors is a FAIL
        return CheckResult(1, "queue >= 3", False, f"queue=ERROR ({exc})",
                           detail="build_morning_queue raised; see value.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- check 2: velocity > 0 ----------------------------------------------------

def _stored_velocity(leads: dict[str, dict]) -> tuple[str, float, float] | None:
    """Tier (a): per-lead velocity fields, if the s03->s08 wiring stored any."""
    best: tuple[str, float, float] | None = None
    for lead_id, row in leads.items():
        ratio = row.get("velocity_ratio")
        z = row.get("velocity_z")
        if isinstance(ratio, (int, float)) and isinstance(z, (int, float)):
            if best is None or ratio > best[1]:
                best = (lead_id, float(ratio), float(z))
    return best


def _velocity_jsonl(data_dir: str) -> tuple[float, int] | None:
    """Tier (b): velocity.jsonl readings (VelocityReading schema)."""
    rows = read_jsonl(os.path.join(data_dir, "velocity.jsonl"))
    if not rows:
        return None
    best = 0.0
    for row in rows:
        views = float(row.get("views_per_hour") or 0)
        baseline = float(row.get("baseline_rate") or 0)
        ratio = views / baseline if baseline > 0 else 0.0
        best = max(best, ratio)
    return best, len(rows)


def _norm(text: str) -> str:
    """Lower-case, strip punctuation, collapse whitespace.

    Mirrors ``s03_graph.mention_velocity._normalize`` (kept local so the
    script does not import a private helper): lead entities are stored
    normalised (``duckybhai``) while the roster holds canonical spellings
    (``Ducky Bhai``), so a verbatim lookup matches almost nothing (3 of
    2,213 on the live store). Matching is done on the normalised form.
    """
    import re as _re
    import string as _string
    _ws = _re.compile(r"\s+")
    _punct = str.maketrans("", "", _string.punctuation)
    if not text:
        return ""
    return _ws.sub(" ", str(text).lower().translate(_punct)).strip()


def _recomputed_velocity(data_dir: str) -> dict:
    """Tier (c): recompute mention velocity from the store's own packets.

    One mention_series pass over packets.jsonl (published clock), then
    velocity_for_entity per scored lead's entities, now = newest
    published date in the corpus (per s03's own rule — never wall clock).
    The series is built ONLY over the roster names the scored leads'
    entities resolve to (normalised match, see _norm): the full roster
    is ~1,000 mostly-handle names and a full-roster pass takes ~9 min,
    while the resolved subset is what the check can attribute to a lead.
    """
    from mittified_monitor.core.models import AssetPacket, from_dict
    from s03_graph.mention_velocity import (
        mention_series,
        velocity_for_entity,
    )

    packet_rows = read_jsonl(os.path.join(data_dir, "packets.jsonl"))
    packets: list[AssetPacket] = []
    for row in packet_rows:
        try:
            packets.append(from_dict(AssetPacket, row))
        except TypeError:
            continue
    # Roster = canonical names from the latest graph snapshot.
    roster: list[str] = []
    for record in read_jsonl(os.path.join(data_dir, "graph_state.jsonl")):
        if isinstance(record, dict) and record.get("type") == "snapshot":
            roster = [str(n.get("canonical_name", ""))
                      for n in (record.get("nodes") or [])
                      if isinstance(n, dict) and n.get("canonical_name")]
    leads = latest_rows(read_jsonl(os.path.join(data_dir, "leads.jsonl")),
                        "lead_id")
    scored = [r for r in leads.values()
              if float(r.get("score") or 0) > 0
              and not r.get("blocked_reason")
              and (r.get("status") or "").lower() != "quarantined"]
    # Resolve each scored lead's entities to roster spellings on the
    # normalised form; entities that resolve to nothing are not roster
    # entities and can carry no measured velocity.
    roster_by_norm = {_norm(name): name for name in roster}
    entity_to_roster: dict[str, str] = {}
    for lead in scored:
        for entity in (lead.get("entities") or []):
            key = _norm(str(entity))
            if key in roster_by_norm:
                entity_to_roster[str(entity)] = roster_by_norm[key]
    subset_roster = sorted(set(entity_to_roster.values()))
    series, coverage = mention_series(packets, subset_roster)
    times = [t for times_list in series.values() for t in times_list]
    now = max(times) if times else None

    best_ratio = 0.0
    best_z = 0.0
    best_entity = ""
    best_lead = ""
    entities_checked = 0
    entities_resolved = 0
    entities_with_baseline = 0
    for lead in scored:
        for entity in (lead.get("entities") or []):
            entities_checked += 1
            canonical = entity_to_roster.get(str(entity))
            if canonical is None:
                continue
            entities_resolved += 1
            entity_times = series.get(canonical, [])
            if now is None or not entity_times:
                continue
            v = velocity_for_entity(entity_times, canonical, now)
            if v.velocity_ratio is None:
                continue  # no baseline (first sighting) — unmeasurable, not zero
            entities_with_baseline += 1
            if v.velocity_ratio > best_ratio:
                best_ratio = float(v.velocity_ratio)
                best_z = float(v.robust_z or 0.0)
                best_entity = str(entity)
                best_lead = str(lead.get("lead_id", ""))
    return {
        "packets": len(packets),
        "roster": len(roster),
        "roster_subset": len(subset_roster),
        "undated_packets": coverage.get("undated", 0),
        "now": now.isoformat() if now else None,
        "scored_leads": len(scored),
        "entities_checked": entities_checked,
        "entities_resolved": entities_resolved,
        "entities_with_baseline": entities_with_baseline,
        "best_ratio": best_ratio,
        "best_z": best_z,
        "best_entity": best_entity,
        "best_lead": best_lead,
    }


def check_velocity(data_dir: str) -> CheckResult:
    leads = latest_rows(read_jsonl(os.path.join(data_dir, "leads.jsonl")),
                        "lead_id")
    stored = _stored_velocity(leads)
    if stored is not None:
        lead_id, ratio, z = stored
        spike = ratio >= VELOCITY_MIN_RATIO and z >= VELOCITY_MIN_Z
        return CheckResult(
            2, "velocity > 0", ratio > 0,
            f"max_ratio={ratio:.2f} z={z:.2f} (stored, lead {lead_id})",
            detail=("Tier (a): per-lead velocity_ratio/velocity_z stored on "
                    "leads.jsonl by the s03->s08 wiring. Spike bar "
                    f"(ratio >= {VELOCITY_MIN_RATIO}, z >= {VELOCITY_MIN_Z}, "
                    f"the _velocity_bonus gate): {'met' if spike else 'NOT met'}."))
    vfile = _velocity_jsonl(data_dir)
    if vfile is not None:
        best, n = vfile
        return CheckResult(
            2, "velocity > 0", best > 0,
            f"max_ratio={best:.2f} (velocity.jsonl, {n} readings)",
            detail="Tier (b): velocity.jsonl readings; ratio = "
                   "views_per_hour / baseline_rate.")
    try:
        rec = _recomputed_velocity(data_dir)
    except Exception as exc:  # noqa: BLE001
        return CheckResult(2, "velocity > 0", False, f"velocity=ERROR ({exc})",
                           detail="Recompute raised; see value.")
    passed = rec["best_ratio"] > 0
    spike = (rec["best_ratio"] >= VELOCITY_MIN_RATIO
             and rec["best_z"] >= VELOCITY_MIN_Z)
    return CheckResult(
        2, "velocity > 0", passed,
        f"max_ratio={rec['best_ratio']:.2f} z={rec['best_z']:.2f} "
        f"(entity {rec['best_entity']!r}, lead {rec['best_lead']})",
        detail=(f"Tier (c) RECOMPUTED from the store (no stored velocity "
                f"exists yet — see module docstring, AWAITING FEATURE): "
                f"{rec['packets']} packets, roster={rec['roster']} "
                f"(subset resolved from scored leads={rec['roster_subset']}), "
                f"undated_packets={rec['undated_packets']}, "
                f"now(newest published)={rec['now']}, "
                f"scored_leads={rec['scored_leads']}, "
                f"entities_checked={rec['entities_checked']}, "
                f"entities_resolved_to_roster={rec['entities_resolved']}, "
                f"entities_with_baseline={rec['entities_with_baseline']}. "
                f"Spike bar (ratio >= {VELOCITY_MIN_RATIO} and "
                f"z >= {VELOCITY_MIN_Z}, the _velocity_bonus gate): "
                f"{'met' if spike else 'NOT met — velocity is real but would '
                f'not fire the scorer bonus'}. Pass needs a measured "
                f"velocity_ratio > 0 on a scored lead's entity."),
        awaiting_feature=True,
    )


# --- check 3: spillover active -------------------------------------------------

def _event_surfaces(row: dict) -> int:
    """Best-effort count of distinct surfaces on one event/story row."""
    surfaces = row.get("surfaces")
    if isinstance(surfaces, dict):
        return len(surfaces)
    if isinstance(surfaces, list):
        return len({str(s) for s in surfaces})
    for key in ("platforms", "evidence", "per_surface"):
        value = row.get(key)
        if isinstance(value, dict):
            return len(value)
        if isinstance(value, list):
            plats = {str(item.get("platform", "")) for item in value
                     if isinstance(item, dict) and item.get("platform")}
            if plats:
                return len(plats)
    return 0


def check_spillover(data_dir: str, pipeline_log: str | None,
                    run_started_at: datetime | None) -> CheckResult:
    events = 0
    artifact = ""
    multi_surface = 0
    artifact_mtime: float | None = None
    for name in SPILLOVER_ARTIFACTS:
        path = os.path.join(data_dir, name)
        rows = read_jsonl(path)
        if rows:
            events = len(rows)
            artifact = name
            multi_surface = sum(1 for r in rows if _event_surfaces(r) >= 2)
            artifact_mtime = os.path.getmtime(path)
            break
    stage_ran = ""
    if pipeline_log and os.path.exists(pipeline_log):
        with open(pipeline_log, encoding="utf-8", errors="replace") as f:
            text = f.read()
        for line in text.splitlines():
            low = line.lower()
            if "spillover" in low or "correlation" in low:
                stage_ran = f"pipeline log line: '{line.strip()}'"
                break
    if not stage_ran and run_started_at is not None and artifact_mtime:
        if artifact_mtime >= run_started_at.timestamp():
            stage_ran = (f"artifact mtime "
                         f"{datetime.fromtimestamp(artifact_mtime, tz=timezone.utc).isoformat()} "
                         f">= run start {run_started_at.isoformat()}")
    passed = events >= 1 and bool(stage_ran)
    return CheckResult(
        3, "spillover active", passed,
        f"events={events} ({artifact or 'no artifact'}) "
        f"multi_surface={multi_surface} stage_ran={'yes' if stage_ran else 'no'}",
        detail=(f"Contract: {SPILLOVER_ARTIFACTS[0]} from "
                f"run_correlation_stage or {SPILLOVER_ARTIFACTS[1]} from "
                f"detect_spillover, >= 1 event spanning >= 2 surfaces, "
                f"plus stage-ran evidence. {stage_ran or 'No stage-ran '
                f'evidence (pass --pipeline-log or --run-started-at).'} "
                f"AWAITING FEATURE: no spillover stage is wired into "
                f"__main__._run_pipeline yet and neither artifact exists "
                f"on the live store; the spillover-wiring coordinator "
                f"owns landing it."),
        awaiting_feature=True,
    )


# --- check 4: deterministic IDs across 2 rebuilds ------------------------------

def _id_sets(data_dir: str) -> tuple[set[str], set[str]]:
    clusters = {str(r["cluster_id"]) for r in
                read_jsonl(os.path.join(data_dir, "clusters.jsonl"))
                if r.get("cluster_id")}
    leads = {str(r["lead_id"]) for r in
             read_jsonl(os.path.join(data_dir, "leads.jsonl"))
             if r.get("lead_id")}
    return clusters, leads


def check_deterministic_ids(data_dir: str) -> CheckResult:
    tmp = tempfile.mkdtemp(prefix="mittified_accept_ids_")
    try:
        copy_store_minimal(data_dir, tmp)
        from s07_gates.gates import run_gates_stage

        run_gates_stage(tmp, rebuild=True)
        clusters1, leads1 = _id_sets(tmp)
        run_gates_stage(tmp, rebuild=True)
        clusters2, leads2 = _id_sets(tmp)
        diff_clusters = clusters1.symmetric_difference(clusters2)
        diff_leads = leads1.symmetric_difference(leads2)
        diff = len(diff_clusters) + len(diff_leads)
        sample = sorted(diff_clusters | diff_leads)[:10]
        return CheckResult(
            4, "deterministic IDs", diff == 0,
            f"diff={diff} (clusters={len(clusters1)} leads={len(leads1)} "
            f"identical across 2 rebuilds)" + (f" e.g. {sample}" if sample else ""),
            detail=("Two run_gates_stage(rebuild=True) passes on a temp "
                    "copy of the store (same frozen packets); IDs are "
                    "content-derived (deterministic_cluster_id: sha256 of "
                    "the earliest primary URL; lead_id = lead-<cluster_id>). "
                    "A literal double --pipeline run is NOT this test: the "
                    "sweep ingests new packets between runs, and __main__ "
                    "calls gates without rebuild (idempotent skip)."),
        )
    except Exception as exc:  # noqa: BLE001
        return CheckResult(4, "deterministic IDs", False,
                           f"diff=ERROR ({exc})",
                           detail="Double rebuild raised; see value.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- check 5: weights.json written by s10 ---------------------------------------

def check_weights(data_dir: str, run_started_at: datetime | None,
                  weights_mtime_before: float | None) -> CheckResult:
    path = os.path.join(data_dir, "weights.json")
    weights = read_json(path)
    if weights is None:
        return CheckResult(5, "weights.json by s10", False,
                           "weights.json=missing/unparseable",
                           detail="No weights.json in the store dir.")
    features = weights.get("features") or {}
    differing = {k: v for k, v in features.items()
                 if isinstance(v, (int, float))
                 and abs(float(v) - WEIGHT_DEFAULT) > 1e-9}
    updated_at = parse_iso(str(weights.get("updated_at") or ""))
    mtime = os.path.getmtime(path)
    mtime_iso = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()
    written_evidence = ""
    written = False
    if weights_mtime_before is not None:
        written = mtime > weights_mtime_before
        written_evidence = (f"mtime {mtime_iso} > pre-run marker "
                            f"{weights_mtime_before} (epoch)")
    elif run_started_at is not None:
        written = bool(updated_at and updated_at >= run_started_at) or \
            mtime >= run_started_at.timestamp()
        written_evidence = (f"updated_at={weights.get('updated_at')} / "
                            f"mtime {mtime_iso} vs run start "
                            f"{run_started_at.isoformat()}")
    else:
        state = read_json(os.path.join(data_dir, "learning_state.json")) or {}
        last_run = parse_iso(str(state.get("last_run_at") or ""))
        if updated_at and last_run:
            written = (last_run - timedelta(hours=1) <= updated_at <= last_run
                       + timedelta(seconds=60))
            written_evidence = (f"fallback: updated_at="
                                f"{weights.get('updated_at')} vs "
                                f"learning_state last_run_at="
                                f"{state.get('last_run_at')} (runs="
                                f"{state.get('runs')}); pass --weights-mtime-before "
                                f"or --run-started-at for strict evidence")
        else:
            written_evidence = ("no run marker: pass --weights-mtime-before "
                                "or --run-started-at (recorded before the "
                                "pipeline run) for strict evidence")
    passed = bool(features) and bool(differing) and written
    return CheckResult(
        5, "weights.json by s10", passed,
        f"features={len(features)} differing={len(differing)} "
        f"updated_at={weights.get('updated_at')} written_by_this_run="
        f"{'yes' if written else 'no'}",
        detail=(f"Differing weights (vs default {WEIGHT_DEFAULT}): "
                f"{differing or '(none)'}. {written_evidence}. "
                f"weights.json is only rewritten when learning moves a "
                f"weight (new decision / miss / race win / 7d outcome) — "
                f"a run with no new learning signal leaves it untouched "
                f"and this check then fails honestly."),
    )


# --- CLI -----------------------------------------------------------------------

CHECKS = {
    1: ("queue >= 3", check_queue),
    2: ("velocity > 0", check_velocity),
    3: ("spillover active", check_spillover),
    4: ("deterministic IDs", check_deterministic_ids),
    5: ("weights.json by s10", check_weights),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mittified Monitor acceptance checklist (Blocker 6). "
                    "Read-only on --data except temp copies. Exit 0 iff "
                    "every selected check passes.")
    parser.add_argument("--data", default=None,
                        help="Store dir to check (default: the app data dir "
                             "via MITTIFIED_DATA / %%LOCALAPPDATA%%).")
    parser.add_argument("--pipeline-log", default=None,
                        help="Path to the pipeline run's stdout log "
                             "(check 3 stage-ran evidence, check 1 cross-check).")
    parser.add_argument("--run-started-at", default=None,
                        help="Pipeline run start, ISO-8601 UTC "
                             "(checks 3 and 5 recency evidence).")
    parser.add_argument("--weights-mtime-before", type=float, default=None,
                        help="weights.json mtime (epoch seconds) recorded "
                             "BEFORE the pipeline run (check 5, preferred).")
    parser.add_argument("--checks", default="1,2,3,4,5",
                        help="Subset to run, e.g. '1,4' (testing only; a "
                             "subset verdict is NOT acceptance).")
    parser.add_argument("--report", default=None,
                        help="Write a JSON summary to this path.")
    args = parser.parse_args(argv)

    try:
        wanted = [int(x) for x in args.checks.split(",") if x.strip()]
    except ValueError:
        print("error: --checks must be comma-separated numbers, e.g. '1,4'")
        return 2
    if any(n not in CHECKS for n in wanted):
        print(f"error: --checks values must be in 1..5, got {wanted}")
        return 2

    if args.data:
        data_dir = args.data
    else:
        from mittified_monitor.core.models import data_dir as _dd
        data_dir = _dd()
    if not os.path.isdir(data_dir):
        print(f"error: store dir not found: {data_dir}")
        return 2
    run_started_at = parse_iso(args.run_started_at) if args.run_started_at else None
    if args.run_started_at and run_started_at is None:
        print(f"error: --run-started-at is not ISO-8601: {args.run_started_at}")
        return 2

    print(f"acceptance check — data={data_dir}")
    results: list[CheckResult] = []
    for n in wanted:
        if n == 1:
            result = check_queue(data_dir, args.pipeline_log)
        elif n == 2:
            result = check_velocity(data_dir)
        elif n == 3:
            result = check_spillover(data_dir, args.pipeline_log, run_started_at)
        elif n == 4:
            result = check_deterministic_ids(data_dir)
        else:
            result = check_weights(data_dir, run_started_at,
                                   args.weights_mtime_before)
        results.append(result)
        print(result.line())
        if result.detail:
            print(f"      {result.detail}")

    passed = sum(1 for r in results if r.passed)
    subset = len(wanted) != 5
    print(f"ACCEPTANCE: {passed}/{len(results)} PASS"
          + ("  (SUBSET RUN — not an acceptance verdict)" if subset else ""))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump({"data_dir": data_dir,
                       "checks_run": wanted,
                       "passed": passed,
                       "total": len(results),
                       "results": [r.as_dict() for r in results]},
                      f, ensure_ascii=False, indent=2)
        print(f"report written: {args.report}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
