"""Story scoring (SOP tasks 71, 74, 75).

Task 71 — signal-to-noise ratio: verifiable primary receipts divided by
speculative rumor volume::

    snr = receipts / max(rumors, 1)

Task 74 — isolated single-source TikTok noise is penalised unless another
platform (YouTube, Instagram, X, Facebook, News/Police) corroborates it
with real evidence (a primary receipt or a corroborating packet); a rumor
repost on a second platform is not corroboration.

Task 75 — active two-sided friction and rising curiosity gaps are rewarded;
recycled PR stunts with zero new receipts are downranked.

All weights are plain module constants so they can be inspected and tuned
without touching logic (cf. task 16 plain-text config, owned by slice s02).
No network, no AI: dumb arithmetic only — smart reading is Gemini Web's job.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from mittified_monitor.core.models import (
    AssetPacket,
    Lead,
    data_dir,
    from_dict,
    to_dict,
)
from mittified_monitor.core.store import JsonlStore

from .bookmarks import open_bookmarks
from .evidence import (
    classify_packet_evidence,
    evidence_counts,
    flag_missing_evidence,
)
from .gemini_batch import bookmark_item, build_batches, transcript_item, write_batch
from .velocity import (
    measure_arrival_velocities,
    measure_view_velocities,
)

# --- Tunable weights (inspectable constants, no hidden magic) -------------
TIKTOK_SINGLE_SOURCE_FACTOR = 0.5  # task 74: uncorroborated TikTok-only
PR_STUNT_FACTOR = 0.4              # task 75: recycled stunt, zero receipts
FRICTION_PER_EXTRA_SIDE = 0.25     # task 75: bonus per side beyond the first
FRICTION_BONUS_CAP = 0.5
CURIOSITY_BONUS_CAP = 0.5          # task 75: unanswered proof-request share
SCORE_MAX = 10.0

# --- Early-trend signals (deep layer: tasks 25-28, 44, 57, 67, 72, 76) ----
# A correlated, accelerating story scores above an isolated clip. Each
# factor is an inspectable constant; the ordering is proven by regression
# tests in tests/test_early_signals.py, not by assertion in this file.
CORRELATION_BONUS_PER_SURFACE = 0.5  # per extra surface beyond the first
CORRELATION_BONUS_CAP = 1.0
VELOCITY_SPIKE_RATIO = 2.0   # mention-velocity ratio that earns a bonus
VELOCITY_BONUS_CAP = 1.0     # bonus = 0.5 * log2(ratio), capped
PHASE_INSTITUTIONAL_BONUS = 0.5   # reached police/court/news action
PHASE_COUNTER_RECEIPT_BONUS = 0.25  # primary receipt after a response
MUTED_FEUD_FACTOR = 0.25     # task 76: muted feud, no new proof

#: Platforms whose presence counts as corroboration for task 74.
CORROBORATING_PLATFORMS = {"youtube", "instagram", "x", "facebook", "news"}


@dataclass
class FrictionSignals:
    """Friction signals for a story (task 75).

    These are observations, not guesses: ``sides_active`` counts distinct
    entities whose audiences are actively targeting each other (task 54),
    ``curiosity_gap`` is the share of comments that are unanswered proof
    requests (0.0–1.0), ``new_receipts`` counts primary receipts that
    appeared with this escalation, and ``is_recycled_pr_stunt`` is set only
    when the story matches a known PR-stunt pattern with no new proof.

    SUPPLY STATUS (2026-12-06, no-human-side rule): there is currently NO
    automated supplier for these signals — the live pipes carry no comment
    data at all, so every story scores with default (zero) friction. They
    must NOT be filled by human reads or a bookmark queue. The unblock is
    an automated comments pipe (yt-dlp comment extraction on public
    videos — see the bottleneck report); until it lands, friction stays
    0.0 and the score says so in the breakdown.
    """

    sides_active: int = 0
    accusation_hits: int = 0
    curiosity_gap: float = 0.0
    new_receipts: int = 0
    is_recycled_pr_stunt: bool = False


@dataclass
class EarlySignals:
    """Deep-layer signals for one story (tasks 25-28, 44, 57, 67, 72, 76).

    All of these are MEASURED upstream, never guessed here:
    - ``velocity_ratio`` / ``velocity_z``: s03 mention velocity for the
      story's lead entity (None when the entity has no baseline — a
      first sighting earns no velocity bonus, by design).
    - ``surface_count``: distinct platforms in the story's packets
      (s05 correlation); 1 means an isolated single-surface story.
      When the story's packets take part in an s05 spillover event,
      this is the WIDER of the lead's own surface count and the
      event's surface span — the crossover, not just the cluster, is
      what task 44 rewards (see ``derive_early_signals``).
    - ``phase``: narrative phase from ``phases.current_phase`` (task 72).
    - ``feud_muted`` / ``feud_reopened``: s08 feud registry verdict for
      the story's entity pair (task 76).
    - ``credibility_factor``: s07 credibility-ledger downrank factor for
      the story's worst-offending entity (task 67); 1.0 = clean.
    """

    velocity_ratio: float | None = None
    velocity_z: float | None = None
    surface_count: int = 1
    phase: str = "claim"
    feud_muted: bool = False
    feud_reopened: bool = False
    credibility_factor: float = 1.0


@dataclass
class ScoreBreakdown:
    """Transparent breakdown of every factor behind a score."""

    receipts: int = 0
    rumors: int = 0
    signal_to_noise: float = 0.0
    tiktok_penalty_applied: bool = False
    friction_bonus: float = 0.0
    pr_stunt_penalty_applied: bool = False
    correlation_bonus: float = 0.0
    velocity_bonus: float = 0.0
    phase_bonus: float = 0.0
    feud_penalty_applied: bool = False
    credibility_factor: float = 1.0
    final_score: float = 0.0


def _has_outside_corroboration(packets: list[AssetPacket]) -> bool:
    """True when a platform other than TikTok genuinely backs the story.

    Only a packet carrying real evidence counts — classified "primary"
    (e.g. a clip with a source URL) or "corroboration" (e.g. a news post
    with a source URL, or evidence=corroboration) — on a corroborating
    platform (YouTube, Instagram, X, Facebook, News). A rumor repost is
    not corroboration, and a TikTok packet that merely marks itself
    evidence=corroboration does not count: the backing must come from
    outside TikTok.
    """
    return any(
        classify_packet_evidence(p) in ("primary", "corroboration")
        and p.platform in CORROBORATING_PLATFORMS
        for p in packets
    )


def _friction_bonus(signals: FrictionSignals) -> float:
    if signals.sides_active < 2:
        return 0.0
    side_bonus = min(
        FRICTION_PER_EXTRA_SIDE * (signals.sides_active - 1), FRICTION_BONUS_CAP
    )
    curiosity = max(0.0, min(1.0, signals.curiosity_gap))
    curiosity_bonus = min(CURIOSITY_BONUS_CAP * curiosity, CURIOSITY_BONUS_CAP)
    return round(side_bonus + curiosity_bonus, 3)


def _correlation_bonus(surface_count: int) -> float:
    """+0.5 per surface beyond the first, capped at 1.0 (tasks 44/57).

    One surface earns nothing: an isolated clip is the baseline, not a
    bonus. Two surfaces earn 0.5, three or more earn the cap.
    """
    if surface_count < 2:
        return 0.0
    return round(
        min(CORRELATION_BONUS_PER_SURFACE * (surface_count - 1),
            CORRELATION_BONUS_CAP), 3)


def _velocity_bonus(ratio: float | None, z: float | None) -> float:
    """Log-scaled bonus for a measured mention-velocity spike (tasks 25-27).

    Only a ratio at/above VELOCITY_SPIKE_RATIO with a robust z at/above
    2.0 earns anything — a flat big creator and a first sighting with no
    baseline (ratio None) both earn 0.0. Bonus is 0.5 * log2(ratio),
    capped at 1.0, so a 4x spike earns 1.0 and an 8x spike earns no more.
    """
    import math

    if ratio is None or z is None:
        return 0.0
    if ratio < VELOCITY_SPIKE_RATIO or z < 2.0:
        return 0.0
    return round(min(VELOCITY_BONUS_CAP, 0.5 * math.log2(ratio)), 3)


def _phase_bonus(phase: str, packet_count: int) -> float:
    """Bonus for a narrative that actually advanced (task 72).

    Requires >= 2 packets: a single news packet is "institutional" by
    the phase rule (news platform = institutional marker), so a lone
    news post must not earn a phase bonus for merely existing. With two
    or more packets, reaching counter-receipt earns 0.25 and reaching
    institutional action earns 0.5.
    """
    if packet_count < 2:
        return 0.0
    if phase == "institutional":
        return PHASE_INSTITUTIONAL_BONUS
    if phase == "counter-receipt":
        return PHASE_COUNTER_RECEIPT_BONUS
    return 0.0


def derive_early_signals(
    packets: list[AssetPacket],
    velocity_ratio: float | None = None,
    velocity_z: float | None = None,
    feud_muted: bool = False,
    feud_reopened: bool = False,
    credibility_factor: float = 1.0,
    spillover_surfaces: int = 0,
) -> EarlySignals:
    """Build EarlySignals from a story's packets + measured upstream values.

    Surface count and phase are derived here from the packets
    themselves; velocity, feud and credibility arrive measured from
    their owning slices (s03, s08 feuds, s07 ledger) and are passed
    through untouched — this function never invents them.
    ``spillover_surfaces`` is the widest surface span of any s05
    spillover event covering the lead's packets (read by
    run_scoring_stage from spillover_events.jsonl, written by the
    gates stage): a lead whose own packets sit on one surface still
    earns the correlation bonus for the crossover its story is part
    of — the event's span, not just the cluster's, is what task 44
    rewards. 0 (default) means no event covers the lead.
    """
    from .phases import current_phase

    return EarlySignals(
        velocity_ratio=velocity_ratio,
        velocity_z=velocity_z,
        surface_count=max(
            len({p.platform for p in packets}), spillover_surfaces),
        phase=current_phase(packets),
        feud_muted=feud_muted,
        feud_reopened=feud_reopened,
        credibility_factor=credibility_factor,
    )


def score_story(
    packets: list[AssetPacket],
    friction: FrictionSignals | None = None,
    early: EarlySignals | None = None,
) -> ScoreBreakdown:
    """Score one candidate story. Deterministic; no I/O.

    ``early`` (optional) carries the deep-layer signals. Without it the
    story scores exactly as before — the early layer only ever adds
    measured signal, never changes the base SNR arithmetic.
    """
    friction = friction or FrictionSignals()
    early = early or EarlySignals()
    counts = evidence_counts(packets)
    snr = counts["receipts"] / max(counts["rumor"], 1)

    breakdown = ScoreBreakdown(
        receipts=counts["receipts"],
        rumors=counts["rumor"],
        signal_to_noise=round(snr, 3),
        credibility_factor=early.credibility_factor,
    )

    score = snr
    # Task 74: penalise isolated single-source TikTok noise. A rumor
    # repost on a second platform is not corroboration — the penalty
    # applies whenever the story starts on TikTok and nothing outside
    # TikTok genuinely backs it.
    if any(p.platform == "tiktok" for p in packets) and not _has_outside_corroboration(packets):
        score *= TIKTOK_SINGLE_SOURCE_FACTOR
        breakdown.tiktok_penalty_applied = True

    # Task 75: downrank recycled PR stunts with zero new receipts.
    if friction.is_recycled_pr_stunt and friction.new_receipts == 0:
        score *= PR_STUNT_FACTOR
        breakdown.pr_stunt_penalty_applied = True

    # Task 75: reward two-sided friction + rising curiosity gaps.
    breakdown.friction_bonus = _friction_bonus(friction)
    score += breakdown.friction_bonus

    # Deep layer: correlation, velocity, phase — additive bonuses, each
    # capped, each earned only by measured signal.
    breakdown.correlation_bonus = _correlation_bonus(early.surface_count)
    breakdown.velocity_bonus = _velocity_bonus(
        early.velocity_ratio, early.velocity_z)
    breakdown.phase_bonus = _phase_bonus(early.phase, len(packets))
    score += (breakdown.correlation_bonus
              + breakdown.velocity_bonus
              + breakdown.phase_bonus)

    # Task 76: a muted feud stays down-ranked unless genuinely new proof
    # reopened it. Task 67: repeat staged-prank offenders are down-ranked
    # by the credibility ledger factor. Both are multipliers, applied
    # last, so they can never be averaged away by a bonus.
    if early.feud_muted and not early.feud_reopened:
        score *= MUTED_FEUD_FACTOR
        breakdown.feud_penalty_applied = True
    factor = max(0.10, min(1.0, early.credibility_factor))
    score *= factor

    breakdown.final_score = round(max(0.0, min(SCORE_MAX, score)), 3)
    return breakdown


def apply_to_lead(
    lead: Lead,
    packets: list[AssetPacket],
    friction: FrictionSignals | None = None,
    early: EarlySignals | None = None,
) -> Lead:
    """Write the score onto a core Lead (task 71). Returns the lead."""
    breakdown = score_story(packets, friction, early)
    lead.signal_to_noise = breakdown.signal_to_noise
    lead.score = breakdown.final_score
    return lead


def snr_band(snr: float) -> str:
    """Human-readable band for triage: strong >= 1, weak 0.5–1, poor < 0.5."""
    if snr >= 1.0:
        return "strong"
    if snr >= 0.5:
        return "weak"
    return "poor"


# --- Stage runner (pipeline stage 4: scoring + Gemini Web batching) --------

#: SNR below this band ("poor") means the lead genuinely needs human
#: reading: its receipts cannot carry the rumor volume on their own.
NEEDS_READING_MAX_SNR = 0.5

#: Subdirectory of the data dir where Gemini Web batch exports land.
GEMINI_BATCH_SUBDIR = "gemini_batches"


def _latest_rows(store: JsonlStore, key: str) -> dict[str, dict]:
    """Latest row per ``key`` wins (append-only store, task 71 pattern)."""
    rows: dict[str, dict] = {}
    for record in store.read_all():
        if not isinstance(record, dict):
            continue
        row_key = record.get(key)
        if row_key:
            rows[str(row_key)] = record
    return rows


def _upsert_lead_rows(base: str, updated: dict[str, dict]) -> int:
    """UPSERT scored leads into ``leads.jsonl`` keyed by ``lead_id`` (FIX 6).

    The core store is append-only by design (PARENT-OWNED, never edited),
    so a re-score used to append a second row per lead — the live store
    grew to 1,003 rows for 914 unique leads. This helper rewrites the
    file instead: one row per lead_id, latest row wins, updated rows
    substituted in place, first-seen order preserved, leads the stage
    did not score (quarantined / blocked) kept as their latest row.
    Rows without a lead_id are dropped (they are unkeyable and the
    stage's own reader already ignores them).
    The rewrite is atomic (temp file in the same directory + os.replace),
    so a crash mid-write never leaves a torn leads file. Returns the
    row count written.
    """
    store = JsonlStore("leads", base=base)
    ordered: dict[str, dict] = {}
    for record in store.read_all():
        if not isinstance(record, dict):
            continue
        row_key = record.get("lead_id")
        if row_key:
            ordered[str(row_key)] = record
    for lead_id, row in updated.items():
        ordered[str(lead_id)] = row
    fd, tmp_path = tempfile.mkstemp(
        dir=os.path.dirname(store.path), prefix="leads.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            for row in ordered.values():
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        os.replace(tmp_path, store.path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return len(ordered)


def _lead_id_for_cluster_id(cluster_id: str) -> str:
    """Lead id the gates stage writes for a cluster id (FIX 7).

    ``run_gates_stage`` writes ``lead_id = f"lead-{cluster_id}"`` — so a
    bare cluster id (``cluster-001``) maps to ``lead-cluster-001``. A
    cluster id that already carries the ``lead-`` prefix (the legacy
    fixture convention, where cluster_id == lead_id) maps to itself.
    """
    cluster_id = str(cluster_id or "")
    return cluster_id if cluster_id.startswith("lead-") else f"lead-{cluster_id}"


def _resolve_lead_packets(base: str) -> dict[str, list[str]]:
    """Map lead_id -> packet_ids, in resolution order (FIX 7).

    1. ``clusters.jsonl`` when present — rows
       ``{"cluster_id", "lead_id", "packet_ids"}``. The row's ``lead_id``
       wins when present, else it is derived from ``cluster_id``. Each
       mapping is registered under BOTH the lead_id and the cluster_id,
       so the legacy convention (cluster_id == lead_id) keeps working.
    2. ``gated_stories.jsonl`` audit rows (``cluster_id`` + ``packet_ids``
       + ``lead_id``) — fills any lead ``clusters.jsonl`` did not cover.
       A later source never overwrites an earlier one for the same lead,
       so the cluster mapping always wins where it exists.

    Only the mapping is resolved here; the actual packets are read from
    ``packets.jsonl`` by packet_id in :func:`_packets_for_lead`.
    """
    lead_packets: dict[str, list[str]] = {}

    def _register(lead_id: str, cluster_id: str, packet_ids) -> None:
        ids = [str(p) for p in (packet_ids or []) if p]
        for key in {lead_id, cluster_id}:
            if key and key not in lead_packets:
                lead_packets[key] = list(ids)

    for record in JsonlStore("clusters", base=base).read_all():
        if not isinstance(record, dict):
            continue
        cluster_id = str(record.get("cluster_id") or "")
        if not cluster_id:
            continue
        lead_id = str(record.get("lead_id") or "") or _lead_id_for_cluster_id(
            cluster_id
        )
        _register(lead_id, cluster_id, record.get("packet_ids"))

    for record in JsonlStore("gated_stories", base=base).read_all():
        if not isinstance(record, dict):
            continue
        cluster_id = str(record.get("cluster_id") or "")
        if not cluster_id:
            continue
        lead_id = str(record.get("lead_id") or "") or _lead_id_for_cluster_id(
            cluster_id
        )
        _register(lead_id, cluster_id, record.get("packet_ids"))

    return lead_packets


def _spillover_surfaces_by_packet(base: str) -> dict[str, int]:
    """packet_id -> widest spillover-event surface span covering it.

    Reads ``spillover_events.jsonl`` (written by the gates stage,
    one row per s05 detect_spillover event with ``packet_ids`` and a
    per-platform ``surfaces`` map). A packet in several events takes
    the widest span. Missing file -> {} (the stage ran before the
    gates stage ever wrote events, or no event fired) — scoring is
    unchanged, never guessed.
    """
    surfaces: dict[str, int] = {}
    for record in JsonlStore("spillover_events", base=base).read_all():
        if not isinstance(record, dict):
            continue
        span = len(record.get("surfaces") or {})
        if span < 2:
            continue
        for pid in record.get("packet_ids") or []:
            if pid and span > surfaces.get(str(pid), 0):
                surfaces[str(pid)] = span
    return surfaces


def _packets_for_lead(
    lead: Lead,
    packets_by_id: dict[str, AssetPacket],
    lead_packets: dict[str, list[str]],
) -> list[AssetPacket]:
    """Packets belonging to one lead.

    Linkage, in order (core Lead carries no packet list, so the stage
    derives it — never invents it):
    1. The cluster mapping resolved by :func:`_resolve_lead_packets`:
       ``clusters.jsonl`` first, then ``gated_stories.jsonl`` audit rows
       for any lead the cluster file did not cover. Looked up by the
       lead's ``lead_id`` — the old code keyed this map by
       ``cluster_id`` while looking it up by ``lead_id``, so with the
       gates stage's ``lead-<cluster_id>`` ids every lookup missed and
       every admitted lead scored 0.0 on an empty packet set (FIX 7).
    2. Fallback, entity overlap: packets whose ``metrics["entities"]``
       or ``creator_handle`` matches one of the lead's entities
       (case-insensitive). A lead with no cluster and no matching
       packet scores with an empty packet set and is flagged for
       human reading — never silently attached to unrelated packets.
    """
    ids = lead_packets.get(lead.lead_id)
    if ids:
        return [packets_by_id[i] for i in ids if i in packets_by_id]
    entities = {str(e).strip().lower() for e in (lead.entities or []) if str(e).strip()}
    if not entities:
        return []
    matched: list[AssetPacket] = []
    for packet in packets_by_id.values():
        packet_entities = {
            str(e).strip().lower()
            for e in ((packet.metrics or {}).get("entities") or [])
            if str(e).strip()
        }
        if packet_entities & entities:
            matched.append(packet)
        elif (packet.creator_handle or "").strip().lower() in entities:
            matched.append(packet)
    return matched


def _needs_human_reading(lead: Lead, packets: list[AssetPacket]) -> str:
    """Reason a lead needs Gemini Web human reading, or "" if it does not.

    Criteria (all derived from the lead's own evidence, never guessed):
    - no packets attached at all (nothing to score — a human must check);
    - missing-evidence flags on the lead (task 80);
    - SNR in the "poor" band (< 0.5): receipts cannot carry the rumors.
    """
    if not packets:
        return "no_packets_attached"
    if lead.missing_evidence:
        return "missing_evidence"
    if lead.signal_to_noise < NEEDS_READING_MAX_SNR:
        return "low_snr"
    return ""


def _batch_item_text(lead: Lead, packets: list[AssetPacket], reason: str) -> str:
    """Paste-ready item text: what a human should read, and why.

    This is a READING REQUEST, not a result: it contains only the lead's
    own titles/URLs plus the reason it needs reading. It contains no
    Gemini output, real or fabricated — Gemini Web has not seen it yet.
    """
    why = {
        "no_packets_attached": (
            "No packets are attached to this lead, so there is nothing "
            "to score. Check whether its packets were lost upstream or "
            "the lead was created by mistake."
        ),
        "missing_evidence": (
            "Evidence is missing: "
            + ", ".join(
                str(flag).replace("[MISSING_EVIDENCE] ", "")
                for flag in (lead.missing_evidence or [])
            )
            + ". Find the missing receipt(s) or confirm they do not exist."
        ),
        "low_snr": (
            f"Signal-to-noise is {lead.signal_to_noise} (poor band): "
            "speculative rumor volume outweighs verifiable receipts. "
            "Read the packets below and judge which claims, if any, "
            "have a real receipt behind them."
        ),
    }[reason]
    lines = [
        f"Lead: {lead.title or lead.lead_id} (id {lead.lead_id})",
        f"Score: {lead.score} | SNR: {lead.signal_to_noise} "
        f"({snr_band(lead.signal_to_noise)}) | "
        f"packets: {len(packets)}",
        "",
        "WHY THIS NEEDS HUMAN READING:",
        why,
        "",
        "PACKETS TO READ:",
    ]
    for packet in packets:
        lines.append(f"- [{packet.platform}] {packet.text or '(no text)'}")
        if packet.source_url:
            lines.append(f"  {packet.source_url}")
    if not packets:
        lines.append("- (none)")
    return "\n".join(lines)


def run_scoring_stage(
    base: str | None = None,
    friction_by_lead: dict[str, FrictionSignals] | None = None,
    early_by_lead: dict[str, EarlySignals] | None = None,
    view_series_by_lead: dict[str, list[tuple[datetime, float]]] | None = None,
) -> dict:
    """Stage 4: score every admissible lead, export Gemini Web batches.

    Reads ``leads.jsonl`` / ``packets.jsonl`` (and ``clusters.jsonl``
    when present, else the ``gated_stories.jsonl`` audit rows — see
    :func:`_resolve_lead_packets`) from ``base`` (default
    ``mittified_monitor.core`` ``data_dir()``), scores each lead that is not quarantined/blocked
    with :func:`apply_to_lead`, stamps its task-80 missing-evidence
    flags, and UPSERTS the updated Lead row back into ``leads.jsonl``
    keyed by ``lead_id`` (:func:`_upsert_lead_rows`, FIX 6) — a re-score
    updates the existing row instead of appending a duplicate, and a
    run over a store that already holds duplicates collapses them to
    one row per lead. Leads needing human reading — missing evidence, poor
    SNR, or no packets — are exported as <= 5-item Gemini Web batches
    (``gemini_batch.build_batches`` / ``write_batch``) under
    ``<base>/gemini_batches/``. The export says what a human should
    read and why; it contains no Gemini output, fabricated or otherwise.

    ``friction_by_lead`` optionally supplies human/Gemini-Web friction
    signals per lead_id (task 75); without it every lead scores with
    default (zero) friction — the stage never guesses friction.

    ``early_by_lead`` optionally supplies measured deep-layer signals
    per lead_id (velocity from s03, feud verdicts from s08, credibility
    from the s07 ledger); without it the stage derives the early
    signals from the lead's own packets with :func:`derive_early_signals`
    (surface count + narrative phase — FIX 3: before this wiring the
    stage called :func:`apply_to_lead` without the ``early`` argument,
    so ``derive_early_signals`` never ran and the correlation / velocity
    / phase bonuses never fired for any lead).

    Velocity (FIX 4c): the derivation above now ALSO carries a measured
    velocity pair. Before scoring, the stage resolves every lead's
    packets once and measures the first-window arrival rate of each
    story against the corpus baseline (``velocity.measure_arrival_velocities``)
    — packets per hour in the first hour after the story's earliest
    published date, median + MAD across every lead with a dated
    packet — and passes the resulting ``(velocity_ratio, velocity_z)``
    into :func:`derive_early_signals`, so the ``_velocity_bonus``
    gates (ratio >= 2.0, z >= 2.0) are evaluated on real measured
    values instead of ``None``. No bonus value or threshold changes:
    only the missing measurement is supplied. A lead with no dated
    packets, or a corpus with no usable baseline, measures
    ``(None, None)`` and earns no bonus — never a guessed one.

    ``view_series_by_lead`` optionally supplies a view time series
    per lead_id — ``{lead_id: [(observed_at, views), ...]}`` with
    ``observed_at`` a timezone-aware ``datetime`` and ``views`` a
    cumulative count (the series the headless-learning worker builds
    as a separate module; this stage only consumes it). When a lead
    has a measurable series, its view velocity supersedes the arrival
    proxy for that lead — direct view-count evidence beats packet
    counting; when it has none, or its series cannot support a rate
    (fewer than two observations in the first window), the arrival
    measurement stands. Without the argument, arrival rate alone
    drives the bonus.

    Spillover (second-brain decision, 2026-12-06): the stage reads
    ``spillover_events.jsonl`` (written by the gates stage from s05
    detect_spillover) and passes each lead's widest covering event
    span into :func:`derive_early_signals` as ``spillover_surfaces``,
    so the correlation bonus (+0.5 per surface beyond the first,
    capped at 1.0 — the task-44 bonus) fires on the crossover's
    span, not just the lead's own cluster's surfaces. A lead whose
    packets sit on one surface but whose story jumped to three earns
    the full 1.0; a lead already spanning three surfaces gains
    nothing more. No spillover file, or no event covering the lead,
    means no boost — never guessed. Reported as
    ``spillover_boosted_leads`` (scored leads whose event span
    exceeded their own surface count).

    A measured ``EarlySignals`` supplied per lead in
    ``early_by_lead`` still wins over both measurements (existing
    precedence — a caller-supplied upstream signal is never
    overwritten by the stage's own derivation).

    Human-side loop (tasks 4, 12, 78): every OPEN bookmark in the s02
    bookmark queue is exported as a <= 5-item ``bookmark`` Gemini Web
    batch under ``<base>/gemini_batches/`` (``gemini-bookmark-*.json`` /
    ``.md``), alongside the lead ``transcription`` batches. A bookmark
    item carries the surface, the bookmarked URL verbatim, the handle,
    the reason it was queued, and what the human should check — no
    captured post text, because code never saw the post. Resolved
    bookmarks are not exported (``open_bookmarks`` excludes them), so
    recording a finding stops the re-export.

    Safe to re-run: scoring is deterministic from the packets, so a
    second run upserts rows with identical score fields and the row
    count does not grow; the missing-evidence flags are deduped by
    :func:`flag_missing_evidence`. Bookmark batch files are overwritten
    deterministically (same batch ids), so a re-run before any finding
    is recorded re-exports the same open bookmarks instead of
    duplicating them.

    Returns a summary dict with ``leads_scored``,
    ``leads_skipped_quarantined``, ``avg_score``, ``gemini_batch_items``
    and ``needs_human_reading`` — plus ``bookmark_items``,
    ``bookmark_batches`` and ``bookmark_batch_files`` for the
    human-side loop, and velocity reporting: ``velocity_baseline``
    (corpus median/MAD first-window arrival rate + leads measured),
    ``view_velocity_baseline`` (same shape for the view series, zeros
    when no series was supplied), ``leads_with_velocity_bonus``
    (scored leads whose measured velocity passed the bonus gates) and
    ``velocity_undated_leads`` (scored leads with no dated packets,
    so no velocity could be measured for them), and spillover
    reporting: ``spillover_boosted_leads`` (scored leads whose
    covering spillover event spanned more surfaces than their own
    packets, so the correlation bonus grew).
    """
    base = base or data_dir()
    friction_by_lead = friction_by_lead or {}
    early_by_lead = early_by_lead or {}
    view_series_by_lead = view_series_by_lead or {}

    lead_rows = _latest_rows(JsonlStore("leads", base=base), "lead_id")
    packet_rows = _latest_rows(JsonlStore("packets", base=base), "packet_id")
    packets_by_id: dict[str, AssetPacket] = {}
    for pid, record in packet_rows.items():
        try:
            packets_by_id[pid] = from_dict(AssetPacket, record)
        except TypeError:
            continue

    cluster_packets = _resolve_lead_packets(base)

    # Spillover (second-brain decision, 2026-12-06): the gates stage
    # writes spillover_events.jsonl (s05 detect_spillover on the kept
    # packets, after clustering/dedupe). A lead whose packets take
    # part in a multi-surface event earns the correlation bonus for
    # the event's span, not just its own cluster's surfaces — the
    # crossover is the signal task 44 rewards. The map is built once
    # here; the per-lead span is passed into derive_early_signals
    # below. No spillover file -> no boost, unchanged behaviour.
    spillover_surfaces = _spillover_surfaces_by_packet(base)

    # FIX 4c: measure velocity BEFORE scoring. Resolve every lead's
    # packets once (the scoring loop below reuses this map instead of
    # resolving again), then measure each story's first-window arrival
    # rate against the corpus baseline. A view time series, when
    # supplied, is measured the same way and supersedes the arrival
    # proxy for the leads it covers.
    lead_objs: dict[str, Lead] = {}
    lead_packets: dict[str, list[AssetPacket]] = {}
    for lead_id in sorted(lead_rows):
        try:
            lead = from_dict(Lead, lead_rows[lead_id])
        except TypeError:
            continue
        lead_objs[lead_id] = lead
        lead_packets[lead_id] = _packets_for_lead(
            lead, packets_by_id, cluster_packets)
    arrival_baseline, arrival_by_lead = measure_arrival_velocities(
        lead_packets)
    view_baseline: dict = {
        "median_rate_per_hour": 0.0, "mad": 0.0, "leads_measured": 0,
    }
    view_by_lead: dict = {}
    if view_series_by_lead:
        view_baseline, view_by_lead = measure_view_velocities(
            view_series_by_lead)

    def _measured_velocity(lead_id: str):
        """(ratio, z, verdict) the stage measured for one lead.

        View velocity wins when it yields a usable pair; otherwise
        the arrival proxy stands. (None, None, verdict) when neither
        measurement produced a pair.
        """
        view = view_by_lead.get(lead_id)
        if view is not None and view.velocity_ratio is not None \
                and view.velocity_z is not None:
            return view.velocity_ratio, view.velocity_z, view.verdict
        arrival = arrival_by_lead.get(lead_id)
        if arrival is not None:
            return (arrival.velocity_ratio, arrival.velocity_z,
                    arrival.verdict)
        return None, None, "undated"

    leads_scored = 0
    leads_skipped_quarantined = 0
    leads_with_no_packets = 0
    leads_with_velocity_bonus = 0
    leads_with_spillover_boost = 0
    velocity_undated_leads = 0
    scores: list[float] = []
    reading_items: list[dict] = []
    updated: dict[str, dict] = {}

    for lead_id in sorted(lead_objs):
        lead = lead_objs[lead_id]
        if (lead.status or "").lower() == "quarantined" or lead.blocked_reason:
            leads_skipped_quarantined += 1
            continue
        packets = lead_packets.get(lead_id, [])
        if not packets:
            leads_with_no_packets += 1
        friction = friction_by_lead.get(lead.lead_id)
        # FIX 3: derive the early signals from this lead's packets and
        # pass them through apply_to_lead, so the correlation / velocity
        # / phase bonuses actually fire. A measured EarlySignals supplied
        # per lead (velocity, feud, credibility) wins; otherwise the
        # derivation supplies surface count + phase from the packets
        # plus the FIX 4c measured velocity pair for this lead.
        early = early_by_lead.get(lead.lead_id)
        if early is None:
            ratio, z, verdict = _measured_velocity(lead.lead_id)
            if verdict == "spiking":
                leads_with_velocity_bonus += 1
            if verdict == "undated":
                velocity_undated_leads += 1
            # Spillover: the widest event span covering any of this
            # lead's packets; 0 when no event covers it. A supplied
            # early_by_lead still wins (existing precedence) — the
            # boost applies to the derived path only.
            spill_surfaces = max(
                (spillover_surfaces.get(p.packet_id, 0) for p in packets),
                default=0,
            )
            own_surfaces = len({p.platform for p in packets})
            if spill_surfaces > own_surfaces:
                leads_with_spillover_boost += 1
            early = derive_early_signals(
                packets, velocity_ratio=ratio, velocity_z=z,
                spillover_surfaces=spill_surfaces)
        apply_to_lead(lead, packets, friction, early)
        flag_missing_evidence(lead, packets)
        updated[lead.lead_id] = to_dict(lead)
        leads_scored += 1
        scores.append(lead.score)
        reason = _needs_human_reading(lead, packets)
        if reason:
            reading_items.append(
                transcript_item(
                    item_id=lead.lead_id,
                    text=_batch_item_text(lead, packets, reason),
                    source_url=lead.earliest_receipt_url or "",
                )
            )

    # FIX 6: one atomic UPSERT after the loop — never append-per-lead.
    # A crash mid-loop now writes nothing instead of a half-scored file.
    _upsert_lead_rows(base, updated)

    avg_score = round(sum(scores) / len(scores), 3) if scores else 0.0
    batch_files: list[str] = []
    batches = build_batches(reading_items, kind="transcription") if reading_items else []
    for batch in batches:
        batch_files.extend(write_batch(batch, Path(base) / GEMINI_BATCH_SUBDIR).values())

    # Human-side loop: open bookmarks -> <= 5-item bookmark batches.
    # A bookmark with no URL cannot be read by anyone; skip it loudly
    # in the summary rather than failing the whole stage over it.
    bookmark_items: list[dict] = []
    bookmark_skipped_no_url = 0
    for bookmark in open_bookmarks(base):
        if not (bookmark.get("url") or "").strip():
            bookmark_skipped_no_url += 1
            continue
        bookmark_items.append(bookmark_item(bookmark))
    bookmark_batch_files: list[str] = []
    bookmark_batches = (
        build_batches(bookmark_items, kind="bookmark")
        if bookmark_items else []
    )
    for batch in bookmark_batches:
        bookmark_batch_files.extend(
            write_batch(batch, Path(base) / GEMINI_BATCH_SUBDIR).values())

    return {
        "leads_scored": leads_scored,
        "leads_skipped_quarantined": leads_skipped_quarantined,
        "avg_score": avg_score,
        "gemini_batch_items": len(reading_items),
        "needs_human_reading": len(reading_items),
        "leads_with_no_packets": leads_with_no_packets,
        "gemini_batches": len(batches),
        "gemini_batch_files": sorted(batch_files),
        "bookmark_items": len(bookmark_items),
        "bookmark_batches": len(bookmark_batches),
        "bookmark_batch_files": sorted(bookmark_batch_files),
        "bookmarks_skipped_no_url": bookmark_skipped_no_url,
        "velocity_baseline": arrival_baseline,
        "view_velocity_baseline": view_baseline,
        "leads_with_velocity_bonus": leads_with_velocity_bonus,
        "velocity_undated_leads": velocity_undated_leads,
        "spillover_boosted_leads": leads_with_spillover_boost,
    }
