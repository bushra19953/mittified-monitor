"""Gates for Pillar 4 (SOP tasks 65, 66, 69, 70) + enforcement registry.

Gate discipline (gate_enforcement_audit skill):
  - Every gate names its refusal in code as `blocked_reason`.
  - Every entry point enforces the SAME `run_all_gates` — there is no
    bypass flag, no `force` parameter, no alternate return on any path.
  - A gate result is never computed without being read: `run_all_gates`
    returns the first failing verdict, and each entry point applies that
    verdict (sets `blocked_reason`, quarantines, or excludes from the feed).
  - Tests run on throwaway fixture records only (see tests/).

Gate inventory (name -> what it blocks, fields read, entry points):
  - quarantine_gate      : rumor with NO primary receipt -> quarantined,
                           excluded from the greenlit feed.
                           Reads: has_primary_receipt, receipt_kinds.
  - khabri_gap_gate      : story Khabri 2.0 already published, with NO
                           comment gap / missing receipt / skipped origin.
                           Reads: khabri_published, gap findings.
  - corroboration_gate   : high-stakes self-claim (arrest / boycott /
                           breakup) from the creator's own vlog only.
                           Reads: claim_kind, self_claim_only, corroboration.
  - single_clip_gate     : isolated single-clip outrage with no measurable
                           spillover. Reads: packet_count, platform_count,
                           spillover signals.
  - relevance_gate       : off-brief story with no tie to a roster creator
                           (Bushra, 2026-12-08 — source accounts, not the
                           generic internet). Reads: roster_tie (computed
                           by the caller from the roster set: lead entities,
                           normalized title, packet creator_handles).
                           Not evaluated when no roster is supplied
                           (roster_tie None) — fixture dirs have no config.

Entry points (all enforce `run_all_gates`):
  - admit_lead(lead, ctx)        -> GateVerdict (mutates lead)
  - admit_cluster(cluster, packets, ctx) -> GateVerdict (cluster-level)
  - greenlit_feed(leads, contexts) -> list[Lead] (only passed leads)
  - run_gates_stage(base)        -> dict (Stage 3 pipeline: cluster the
    packets in packets.jsonl, collapse task-63 duplicates store-wide,
    gate every cluster, write one Lead per cluster to leads.jsonl + one
    audit row per cluster to gated_stories.jsonl + one row per cluster
    to clusters.jsonl (the lead -> packet join for scoring); idempotent
    on re-run, or a full rebuild with rebuild=True. Entity-graph wiring
    (second-brain decision, 2026-12-06): packets are read with their
    entities attached — stored rows from packets_enriched.jsonl overlaid
    on packets.jsonl, backfilled in-memory by s03 enrich_packets for
    packets the incremental enriched store never covered — and clustered
    with cluster_packets(min_shared_entities=2, known_creators=<graph
    nodes>), so the text fallback fires only for brand-new unknown
    creators; those fallback clusters are flagged probation_candidate
    in the audit row and counted in the result.)

Creator-identity wiring (2026-12-06): the stage resolves the run's
packets into CreatorIdentity objects (s03_graph.identity.
resolve_creators) ONCE, folds mention-derived graph nodes into those
identities on normalized-handle equality only (_fold_mention_nodes),
and passes the handle -> canonical-id map into cluster_packets and
the probation check, so clustering and probation operate on canonical
creator ids, not raw handle strings. Genuinely unknown creators keep
the text fallback -> probation behaviour unchanged; their canonical id
is just their normalized handle.

The Gemini Web gap findings (task 65) are HUMAN-side input: the <= 5-item
batch export (task 78, owned by the scoring slice) is read by a human in
Gemini Web, and the findings are entered as `GapFindings`. This code never
calls any AI API.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from mittified_monitor.core.models import (
    AssetPacket,
    Cluster,
    Lead,
    from_dict,
    to_dict,
    utcnow,
)
from mittified_monitor.core.store import JsonlStore

# Spillover wiring (second-brain decision, 2026-12-06): the gates stage
# runs s05 detect_spillover on the kept packets after clustering/dedupe
# and feeds the events to the gates below and (via
# spillover_events.jsonl) to scoring. Cross-slice import, same pattern
# as the s03/s06 imports below.
from s05_spillover.models import to_dict as spillover_event_to_dict
from s05_spillover.spillover import build_spillover_roster, detect_spillover

from .clustering import (
    DEFAULT_OVERLAP_THRESHOLD,
    STOPWORDS,
    DedupeResult,
    apply_receipt_stamp,
    cluster_packets,
    deterministic_cluster_id,
    packet_entities,
)
from .normalize import normalize_entity, normalize_tokens

# Source-account relevance (Bushra, 2026-12-08): the roster set and the
# three-way tie check live in .relevance; the gate itself joins the
# registry below like every other gate.
from .relevance import (
    RELEVANCE_BLOCKED_REASON,
    lead_roster_match,
    roster_from_data_dir,
)

# Entity-graph wiring (second-brain decision, 2026-12-06): the gates
# stage reads entities from the s03 graph stage's enriched store and
# backfills them in-memory for packets the store never covered, then
# clusters with min_shared_entities=2 and the graph's known creators.
# Cross-slice import: slices/ is on sys.path in __main__.py and in the
# s07 test conftest (same as the s06 import below).
from s03_graph.entities import enrich_packets

# Creator-identity wiring (2026-12-06): the gates stage resolves the
# run's packets into one CreatorIdentity per real person (same import
# pattern as the entities import above) and runs clustering + probation
# on canonical creator ids, not raw handle strings. See
# _handle_to_canonical / _fold_mention_nodes / run_gates_stage.
from s03_graph.identity import normalize_handle, resolve_creators

# Fix 3: link comments to their parent video/post BEFORE clustering, so a
# comment inherits its parent's cluster instead of being gated standalone.
# Cross-slice import: slices/ is on sys.path in __main__.py and in the
# s07 test conftest.
from s06_comments.comment_parent_link import (
    attach_comments_to_parents,
    merge_linked_comments_into_parent_clusters,
)

# ---------------------------------------------------------------------------
# Verdicts and inputs
# ---------------------------------------------------------------------------

HIGH_STAKES_CLAIMS = {"arrest", "boycott", "breakup"}
CORROBORATION_KINDS = {"witness", "news", "fir", "third_party_receipt"}
PRIMARY_RECEIPT_KINDS = {"video", "screenshot", "news_report", "audio"}
SPILLOVER_SIGNALS = {
    "deleted_upload",
    "sponsor_action",
    "legal_action",
    "multi_creator_response",
    # Detected cross-surface spillover (task 44, second-brain decision
    # 2026-12-06): the gates stage runs s05 detect_spillover after
    # clustering/dedupe and passes this signal for every cluster whose
    # packets take part in a spillover event — the story demonstrably
    # jumped surfaces, so it is not an isolated single clip. It is a
    # signal kind, not a threshold change: the single-clip gate still
    # blocks 1-packet/1-platform clusters with no spillover at all.
    "cross_surface_spillover",
}


@dataclass
class GateVerdict:
    gate: str  # gate name, or "all" when every gate passed
    passed: bool
    blocked_reason: str = ""  # "" when passed; named refusal when blocked
    detail: dict = field(default_factory=dict)


@dataclass
class GapFindings:
    """What Gemini Web found in the Khabri 2.0 comment-gap batch (task 65).

    Human-side input only. `source` records which batch produced it.
    """

    unanswered_comment_gap: bool = False
    gap_phrases: list = field(default_factory=list)
    # e.g. "proof?", "full clip?", "biased"
    missing_primary_receipt: bool = False
    skipped_upstream_origin: bool = False
    source: str = "gemini_web"


@dataclass
class GateContext:
    """Everything the gates need for one lead / cluster evaluation."""

    # task 65
    khabri_published: bool = False
    gap: GapFindings | None = None
    # task 66
    claim_kind: str = ""  # "" | arrest | boycott | breakup | other
    self_claim_only: bool = False
    corroboration: list = field(default_factory=list)
    # task 69
    packet_count: int = 0
    platform_count: int = 0
    spillover: list = field(default_factory=list)
    # task 70
    has_primary_receipt: bool = False
    receipt_kinds: list = field(default_factory=list)
    # relevance gate (Bushra, 2026-12-08): does the lead tie to a roster
    # creator (entities / normalized title / packet creator_handle)?
    # None = not evaluated (no roster supplied by the caller) and the
    # gate passes — the fixture-based tests run on throwaway dirs with
    # no config and no real handles, so they must keep the old
    # behaviour; run_gates_stage always supplies the roster when the
    # data dir has a config.ini. True = tied, False = off-brief.
    roster_tie: bool | None = None


# ---------------------------------------------------------------------------
# The four gates (pure functions: context in, verdict out)
# ---------------------------------------------------------------------------

def quarantine_gate(ctx: GateContext) -> GateVerdict:
    """Task 70: quarantine rumors with no primary video/screenshot/news/audio."""
    if ctx.has_primary_receipt:
        return GateVerdict(gate="quarantine_gate", passed=True)
    return GateVerdict(
        gate="quarantine_gate",
        passed=False,
        blocked_reason="no_primary_receipt_quarantine",
        detail={"receipt_kinds": list(ctx.receipt_kinds)},
    )


def khabri_gap_gate(ctx: GateContext) -> GateVerdict:
    """Task 65: drop stories Khabri 2.0 already published — UNLESS a gap.

    A gap is any one of: an unanswered comment gap, a missing primary
    receipt, or a skipped upstream origin (all from Gemini Web findings).
    """
    if not ctx.khabri_published:
        return GateVerdict(gate="khabri_gap_gate", passed=True)
    gap = ctx.gap or GapFindings()
    gaps_found = []
    if gap.unanswered_comment_gap:
        gaps_found.append("unanswered_comment_gap")
    if gap.missing_primary_receipt:
        gaps_found.append("missing_primary_receipt")
    if gap.skipped_upstream_origin:
        gaps_found.append("skipped_upstream_origin")
    if gaps_found:
        return GateVerdict(
            gate="khabri_gap_gate",
            passed=True,
            detail={"gaps_found": gaps_found, "gap_phrases": list(gap.gap_phrases)},
        )
    return GateVerdict(
        gate="khabri_gap_gate",
        passed=False,
        blocked_reason="khabri_already_published_no_gap",
        detail={"gap_phrases": list(gap.gap_phrases)},
    )


def corroboration_gate(ctx: GateContext) -> GateVerdict:
    """Task 66: high-stakes self-claims need external corroboration.

    A creator claiming arrest / boycott / breakup in their own vlog stays
    unverified until a witness, news report, FIR, or third-party receipt
    confirms the stakes. Non-stakes claims always pass.
    """
    if ctx.claim_kind not in HIGH_STAKES_CLAIMS:
        return GateVerdict(gate="corroboration_gate", passed=True)
    if not ctx.self_claim_only:
        return GateVerdict(gate="corroboration_gate", passed=True)
    confirmed = [c for c in ctx.corroboration if c in CORROBORATION_KINDS]
    if confirmed:
        return GateVerdict(
            gate="corroboration_gate",
            passed=True,
            detail={"corroboration": confirmed},
        )
    return GateVerdict(
        gate="corroboration_gate",
        passed=False,
        blocked_reason="unverified_self_claim_needs_corroboration",
        detail={"claim_kind": ctx.claim_kind, "corroboration": []},
    )


def single_clip_gate(ctx: GateContext) -> GateVerdict:
    """Task 69: filter isolated single-clip outrage without spillover.

    A lone clip on one platform is dropped unless a measurable spillover
    followed: deleted upload, sponsor action, legal action, or a
    multi-creator response.
    """
    spillover = [s for s in ctx.spillover if s in SPILLOVER_SIGNALS]
    if ctx.packet_count <= 1 and ctx.platform_count <= 1 and not spillover:
        return GateVerdict(
            gate="single_clip_gate",
            passed=False,
            blocked_reason="isolated_single_clip_no_spillover",
            detail={
                "packet_count": ctx.packet_count,
                "platform_count": ctx.platform_count,
            },
        )
    return GateVerdict(
        gate="single_clip_gate",
        passed=True,
        detail={"spillover": spillover},
    )


def relevance_gate(ctx: GateContext) -> GateVerdict:
    """Source-account relevance (Bushra, 2026-12-08).

    A lead with no tie to a roster creator is off-brief — the generic
    internet (an Indian YouTuber, a podcast politics episode, a US-Iran
    war explainer) never reaches the queue, however well corroborated
    it is. ``roster_tie is None`` means the caller supplied no roster,
    so the gate is not evaluated and passes: the fixture tests run on
    throwaway dirs with no config, and the stage always supplies the
    roster when the data dir has one. Runs LAST in the registry, so an
    off-brief rumor with no receipt is still refused for no receipt.
    """
    if ctx.roster_tie is None:
        return GateVerdict(gate="relevance_gate", passed=True)
    if ctx.roster_tie:
        return GateVerdict(gate="relevance_gate", passed=True)
    return GateVerdict(
        gate="relevance_gate",
        passed=False,
        blocked_reason=RELEVANCE_BLOCKED_REASON,
    )


# ---------------------------------------------------------------------------
# Registry — the single source of truth. Entry points cannot skip a gate
# because they all call run_all_gates, which iterates this list.
# ---------------------------------------------------------------------------

GATES = (quarantine_gate, khabri_gap_gate, corroboration_gate, single_clip_gate,
         relevance_gate)

GATE_INVENTORY: dict[str, dict] = {
    "quarantine_gate": {
        "blocks": "rumor with no primary video / screenshot / news report / audio",
        "reads": ["has_primary_receipt", "receipt_kinds"],
        "entry_points": ["admit_lead", "admit_cluster", "greenlit_feed"],
    },
    "khabri_gap_gate": {
        "blocks": "story already published by Khabri 2.0 with no gap",
        "reads": ["khabri_published", "gap"],
        "entry_points": ["admit_lead", "admit_cluster", "greenlit_feed"],
    },
    "corroboration_gate": {
        "blocks": "unverified high-stakes self-claim (arrest/boycott/breakup)",
        "reads": ["claim_kind", "self_claim_only", "corroboration"],
        "entry_points": ["admit_lead", "admit_cluster", "greenlit_feed"],
    },
    "single_clip_gate": {
        "blocks": "isolated single-clip outrage with no spillover",
        "reads": ["packet_count", "platform_count", "spillover"],
        "entry_points": ["admit_lead", "admit_cluster", "greenlit_feed"],
    },
    "relevance_gate": {
        "blocks": "off-brief story with no tie to a roster creator",
        "reads": ["roster_tie"],
        "entry_points": ["admit_lead", "admit_cluster", "greenlit_feed"],
    },
}


def run_all_gates(ctx: GateContext) -> GateVerdict:
    """Run every gate in registry order; first failure wins (named reason).

    No bypass exists: there is no flag, parameter, or alternate path that
    skips a gate. A passing verdict has gate='all'.
    """
    for gate in GATES:
        verdict = gate(ctx)
        if not verdict.passed:
            return verdict
    return GateVerdict(gate="all", passed=True)


# ---------------------------------------------------------------------------
# Entry points — every one enforces run_all_gates.
# ---------------------------------------------------------------------------

def admit_lead(lead: Lead, ctx: GateContext) -> GateVerdict:
    """Admit one lead: run the gates and apply the verdict to the lead.

    On failure the lead's `blocked_reason` is set (named refusal) and a
    quarantine failure also sets status='quarantined'. The verdict is
    returned AND applied — the gate result is never computed-but-unread.
    """
    verdict = run_all_gates(ctx)
    if not verdict.passed:
        lead.blocked_reason = verdict.blocked_reason
        if verdict.gate == "quarantine_gate":
            lead.status = "quarantined"
    else:
        lead.blocked_reason = ""
    return verdict


def context_from_packets(
    packets: list[AssetPacket],
    *,
    khabri_published: bool = False,
    gap: GapFindings | None = None,
    claim_kind: str = "",
    self_claim_only: bool = False,
    corroboration: list | None = None,
    spillover: list | None = None,
    roster: set[str] | None = None,
    title: str = "",
    entities: list | None = None,
) -> GateContext:
    """Build a GateContext from a cluster's packets.

    Derivable from packets: packet/platform counts, multi-creator spillover
    (>= 2 distinct handles), deleted-upload spillover (metrics flag), and
    primary-receipt presence (a clip/reel with a URL counts as video —
    a plain text post never does (FIX 2, 2026-12-06: the scorer treats
    text posts as rumor, so the gates must not admit on them),
    a podcast with a URL counts as audio, a news-platform packet as a news
    report, metrics.has_screenshot as a screenshot). A podcast/reel
    WITHOUT a URL grants no receipt. Sponsor / legal spillover and claim details cannot be
    derived from packets — they arrive from the Gemini Web batch or human
    input and must be passed explicitly; when absent they are treated as
    not present, never guessed.
    """
    platforms = {p.platform for p in packets}
    handles = {p.creator_handle for p in packets if p.creator_handle}
    spill = list(spillover or [])
    if len(handles) >= 2 and "multi_creator_response" not in spill:
        spill.append("multi_creator_response")
    if any(p.metrics.get("deleted") for p in packets) and "deleted_upload" not in spill:
        spill.append("deleted_upload")
    receipt_kinds: list[str] = []
    for p in packets:
        if p.metrics.get("has_screenshot"):
            receipt_kinds.append("screenshot")
        elif p.platform == "news":
            receipt_kinds.append("news_report")
        elif p.kind in ("clip", "reel") and p.source_url:
            receipt_kinds.append("video")
        elif p.kind == "podcast" and p.source_url:
            receipt_kinds.append("audio")
    # Relevance (Bushra, 2026-12-08): evaluated only when the caller
    # supplies a roster — otherwise roster_tie stays None and the gate
    # passes (see relevance_gate). The title/entities here are the
    # cluster's; the packets carry their own creator_handles.
    roster_tie: bool | None = None
    if roster is not None:
        roster_tie = bool(lead_roster_match(
            title=title, entities=entities, packets=packets, roster=roster))
    return GateContext(
        khabri_published=khabri_published,
        gap=gap,
        claim_kind=claim_kind,
        self_claim_only=self_claim_only,
        corroboration=list(corroboration or []),
        packet_count=len(packets),
        platform_count=len(platforms),
        spillover=spill,
        has_primary_receipt=bool(receipt_kinds),
        receipt_kinds=sorted(set(receipt_kinds)),
        roster_tie=roster_tie,
    )


def admit_cluster(
    cluster: Cluster,
    packets: list[AssetPacket],
    *,
    khabri_published: bool = False,
    gap: GapFindings | None = None,
    claim_kind: str = "",
    self_claim_only: bool = False,
    corroboration: list | None = None,
    spillover: list | None = None,
    roster: set[str] | None = None,
) -> GateVerdict:
    """Admit one cluster: build the context from its packets, run the gates.

    The verdict is returned; callers must act on it (admit_lead /
    greenlit_feed do). There is no path that admits a cluster without
    running the gates. ``roster`` (when given) is the roster-entity set
    for the relevance gate: the cluster's entities and title (earliest
    packet's text) plus its packets' creator_handles are checked
    against it. Without a roster the relevance gate is not evaluated.
    """
    ctx = context_from_packets(
        packets,
        khabri_published=khabri_published,
        gap=gap,
        claim_kind=claim_kind,
        self_claim_only=self_claim_only,
        corroboration=corroboration,
        spillover=spillover,
        roster=roster,
        title=_cluster_title(packets, cluster),
        entities=list(cluster.entities),
    )
    return run_all_gates(ctx)


def greenlit_feed(leads: list[Lead], contexts: dict[str, GateContext]) -> list[Lead]:
    """The greenlit feed: only leads whose gates all pass (task 70).

    A blocked lead is excluded whatever its score — the gate verdict, not
    the score, decides admission. Leads with no context entry are treated
    as unevaluated and excluded (fail-closed, never fail-open).
    """
    greenlit: list[Lead] = []
    for lead in leads:
        ctx = contexts.get(lead.lead_id)
        if ctx is None:
            lead.blocked_reason = "no_gate_context_fail_closed"
            continue
        verdict = run_all_gates(ctx)
        if verdict.passed:
            lead.blocked_reason = ""
            greenlit.append(lead)
        else:
            lead.blocked_reason = verdict.blocked_reason
            if verdict.gate == "quarantine_gate":
                lead.status = "quarantined"
    return greenlit


# ---------------------------------------------------------------------------
# FIX 6 (task 63, store-wide dedupe) — helpers for run_gates_stage.
# ---------------------------------------------------------------------------

def _collapse_duplicates_memoized(
    packets: list[AssetPacket],
    overlap_threshold: float = DEFAULT_OVERLAP_THRESHOLD,
) -> DedupeResult:
    """Store-wide task-63 dedupe with the identical greedy rule as
    clustering.collapse_duplicates (earliest packet by capture time,
    packet_id tie-break, is the origin; a later packet overlapping any
    earlier anchor at or above the threshold is that anchor's duplicate),
    but with each packet's content tokens computed ONCE instead of once
    per comparison. collapse_duplicates re-tokenizes both texts on every
    pair, which measured 6m24s on the 1,601-packet live store; this runs
    the same store in ~6s with identical results (pinned by
    test_memoized_dedupe_matches_collapse_duplicates)."""
    ordered = sorted(packets, key=lambda p: (p.captured_at or "", p.packet_id))
    if not ordered:
        return DedupeResult(origin_packet_id="")
    token_sets = [
        {t for t in normalize_tokens(p.text) if t not in STOPWORDS}
        for p in ordered
    ]
    result = DedupeResult(origin_packet_id=ordered[0].packet_id)
    anchors: list[tuple[str, set[str]]] = [(ordered[0].packet_id, token_sets[0])]
    for pkt, tokens in zip(ordered[1:], token_sets[1:]):
        dup_of = None
        for anchor_id, anchor_tokens in anchors:
            if not tokens or not anchor_tokens:
                overlap = 0.0
            else:
                overlap = len(tokens & anchor_tokens) / len(tokens | anchor_tokens)
            if overlap >= overlap_threshold:
                dup_of = anchor_id
                break
        if dup_of is not None:
            result.duplicate_of[pkt.packet_id] = dup_of
            result.dropped_packet_ids.append(pkt.packet_id)
        else:
            anchors.append((pkt.packet_id, tokens))
    return result


def _merge_duplicate_clusters(
    clusters: list[Cluster],
    duplicate_of: dict[str, str],
    packets: list[AssetPacket],
) -> tuple[list[Cluster], dict[str, dict[str, str]]]:
    """Fold clusters linked by a task-63 duplicate edge into one cluster.

    A duplicate packet's cluster merges into its origin's cluster, so the
    merged cluster keeps only origin packets (duplicates dropped) and one
    lead is written per merged cluster. Returns (merged_clusters,
    duplicates_by_cluster): duplicates_by_cluster maps each merged
    cluster_id to {duplicate_packet_id: origin_packet_id} for every
    duplicate collapsing into it ({} when none), so the audit row records
    duplicates instead of silently dropping them. A merged cluster's id
    is RECOMPUTED from its kept member packets (deterministic_cluster_id
    over the earliest primary URL) — it must equal the id clustering
    would have assigned the merged set directly, or the same story gets
    one id via the dedupe path and another via the direct path. The
    earliest kept packet is always an origin (duplicates are later
    packets), so the recompute is stable. Clusters with no duplicate
    edge pass through unchanged. A duplicate whose origin is in no
    cluster is kept, never silently dropped: only duplicates with a
    clustered origin are folded away.
    """
    cluster_of: dict[str, int] = {}
    for idx, cluster in enumerate(clusters):
        for pid in cluster.packet_ids:
            cluster_of[pid] = idx
    by_id = {p.packet_id: p for p in packets}
    parent = list(range(len(clusters)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for dup, origin in duplicate_of.items():
        a = cluster_of.get(dup)
        b = cluster_of.get(origin)
        if a is not None and b is not None and a != b:
            union(a, b)

    dropped = {
        dup for dup, origin in duplicate_of.items() if origin in cluster_of
    }
    order = {p.packet_id: i for i, p in enumerate(packets)}
    groups: dict[int, list[int]] = {}
    for idx in range(len(clusters)):
        groups.setdefault(find(idx), []).append(idx)

    merged: list[Cluster] = []
    duplicates_by_cluster: dict[str, dict[str, str]] = {}
    for members in sorted(groups.values(), key=lambda g: min(g)):
        member_clusters = [clusters[i] for i in members]
        packet_ids = sorted(
            {pid for c in member_clusters for pid in c.packet_ids} - dropped,
            key=lambda pid: order.get(pid, 1 << 30),
        )
        # Re-key from the kept members: the merged cluster's id must be
        # the content-derived id of its own packet set (see the
        # docstring), not the smallest pre-merge id.
        cluster_id = deterministic_cluster_id(
            [by_id[pid] for pid in packet_ids if pid in by_id]
        )
        entities = sorted({e for c in member_clusters for e in c.entities})
        first_seen = min(
            (c.first_seen_at for c in member_clusters if c.first_seen_at),
            default="",
        )
        merged.append(
            Cluster(
                cluster_id=cluster_id,
                packet_ids=packet_ids,
                entities=entities,
                first_seen_at=first_seen,
            )
        )
        group_root = find(members[0])
        duplicates_by_cluster[cluster_id] = {
            dup: origin
            for dup, origin in duplicate_of.items()
            if dup in dropped
            and cluster_of.get(origin) is not None
            and find(cluster_of[origin]) == group_root
        }
    return merged, duplicates_by_cluster


def _rekey_clusters_to_content(
    clusters: list[Cluster],
    packets: list[AssetPacket],
) -> list[Cluster]:
    """Recompute every cluster's id from its own member packets.

    The s06 comment merge (merge_linked_comments_into_parent_clusters,
    s06-owned) keeps the smallest pre-merge cluster_id for a merged
    cluster — deterministic, but NOT the content-derived id of the
    merged set, so the same story would carry one id via the merge
    path and another via direct clustering. This pass restores the
    invariant after that merge: an unmerged cluster re-keys to the
    id it already has (the function is idempotent), a merged one gets
    the id its own packet set derives. Applied in run_gates_stage
    before the task-63 dedupe merge, which re-keys its own merges.
    """
    by_id = {p.packet_id: p for p in packets}
    rekeyed: list[Cluster] = []
    for cluster in clusters:
        members = [by_id[pid] for pid in cluster.packet_ids if pid in by_id]
        rekeyed.append(
            Cluster(
                cluster_id=deterministic_cluster_id(members),
                packet_ids=list(cluster.packet_ids),
                entities=list(cluster.entities),
                phase=cluster.phase,
                first_seen_at=cluster.first_seen_at,
            )
        )
    return rekeyed


# ---------------------------------------------------------------------------
# Stage 3 pipeline entry point
# ---------------------------------------------------------------------------

def _cluster_title(members: list[AssetPacket], cluster: Cluster) -> str:
    """Lead title: the earliest packet's text (its title on RSS feeds).

    Earliest by capture time, packet_id as deterministic tie-break.
    Falls back to the cluster id when no member carries text.
    """
    if not members:
        return cluster.cluster_id
    ordered = sorted(members, key=lambda p: (p.captured_at or "", p.packet_id))
    text = (ordered[0].text or "").strip()
    return text or cluster.cluster_id


# ---------------------------------------------------------------------------
# Entity-graph wiring (second-brain decision, 2026-12-06) — helpers for
# run_gates_stage. The gates stage is where entities reach the queue:
# it reads packets with entities attached and clusters on them.
# ---------------------------------------------------------------------------

def _load_enriched_entities(base: str | None) -> dict[str, list[str]]:
    """Stored entities per packet_id from packets_enriched.jsonl.

    The graph stage writes that store incrementally — one row per packet
    it processes for the first time — so on the live store it covers
    only the newest packets (40 of 1,661 rows at wiring time); the
    backfill in _attach_entities covers the rest. Missing file -> {}.
    """
    out: dict[str, list[str]] = {}
    for row in JsonlStore("packets_enriched", base).read_all():
        pid = row.get("packet_id")
        if not pid:
            continue
        ents = (row.get("metrics") or {}).get("entities") or []
        if ents:
            out[pid] = [str(e) for e in ents]
    return out


def _load_graph_snapshot(base: str | None) -> dict | None:
    """Latest graph_state snapshot dict, or None when none exists."""
    snapshots = [r for r in JsonlStore("graph_state", base).read_all()
                 if r.get("type") == "snapshot"]
    return snapshots[-1] if snapshots else None


def _known_creators_from_snapshot(
    snapshot: dict | None,
    handle_to_canonical: dict[str, str] | None = None,
) -> set[str] | None:
    """Normalized creator handles known to the living graph, or None.

    Read from a graph_state snapshot (node_ids + alias handles,
    normalized the same way clustering compares handles). None when no
    snapshot exists — the gates stage then cannot tell a known creator
    from a brand-new one, and cluster_packets keeps its previous
    fallback behaviour (every creator counts as unknown). With
    handle_to_canonical (the run's resolved identities) the set holds
    canonical creator ids instead: every raw spelling in the snapshot
    maps through the resolved identities, so one creator known under
    any alias counts as known under all of them. A spelling the run's
    identities never saw stays as its normalized raw handle — the
    pre-wiring behaviour for that handle.
    """
    if snapshot is None:
        return None
    known: set[str] = set()
    for node in snapshot.get("nodes", []) or []:
        for raw in [node.get("node_id", "")] + list(
                (node.get("aliases") or {}).values()):
            key = normalize_entity(str(raw or ""))
            if key:
                known.add(key)
    if handle_to_canonical:
        known = {handle_to_canonical.get(k, k) for k in known}
    return known


def _load_known_creators(
    base: str | None,
    handle_to_canonical: dict[str, str] | None = None,
) -> set[str] | None:
    """Normalized creator handles known to the living graph, or None.

    Read from the latest graph_state snapshot (node_ids + alias
    handles, normalized the same way clustering compares handles).
    None when no snapshot exists — the gates stage then cannot tell a
    known creator from a brand-new one, and cluster_packets keeps its
    previous fallback behaviour (every creator counts as unknown).
    """
    return _known_creators_from_snapshot(
        _load_graph_snapshot(base), handle_to_canonical
    )


def _handle_to_canonical(identities: dict | None) -> dict[str, str]:
    """{normalized raw handle -> canonical_id} for every resolved alias.

    Keys are normalize_entity spellings — the key space clustering and
    the known-creators check already use (handle_keys in
    cluster_packets, _known_creators_from_snapshot) — so a packet's
    creator_handle looks up its canonical id with the normalizer
    already in hand. Values are the s03 canonical ids
    (normalize_handle-normalized by resolve_creators). Every alias
    spelling maps, including mention-node spellings folded in by
    _fold_mention_nodes, and the canonical id maps to itself, so a
    packet carrying the canonical spelling resolves without an alias
    row. A handle no identity claims is absent — callers fall back to
    the raw normalized handle, which keeps genuinely unknown creators
    on the text-fallback / probation path unchanged.
    """
    mapping: dict[str, str] = {}
    for canonical_id, identity in (identities or {}).items():
        mapping.setdefault(normalize_entity(canonical_id), canonical_id)
        for handles in (identity.aliases or {}).values():
            for raw in handles:
                key = normalize_entity(str(raw))
                if key:
                    mapping.setdefault(key, canonical_id)
    return mapping


def _fold_mention_nodes(identities: dict | None, snapshot_nodes: list) -> int:
    """Fold mention-derived graph nodes into resolved identities.

    Decision (2026-12-06): a graph node whose normalized handle equals
    an identity's canonical id is the same person seen as a mention,
    not as a packet creator — e.g. mention node "Ducky Bhai"
    normalizes (s03 normalize_handle) to "duckybhai", the canonical id
    of the @duckybhai / duckybhai identity — so it folds into that
    identity as an alias, with evidence {"signal":
    "same_normalized_handle", "detail": "mention node ..."} recorded on
    the identity. Same for "Rajab Butt" and "Aroob Jatoi" nodes.
    Normalized-handle equality ONLY: a node sharing an entity with an
    identity never merges (entity-sharing alone is not identity), and a
    node whose spelling already appears in the identity's aliases is a
    creator spelling, not a mention — it is left alone, never
    double-counted. The s03 identity module itself stays packets-only;
    this folding happens here, where graph nodes meet resolved
    identities. A folded mention spelling is filed under the "mention"
    aliases key (it names no platform) so the handle -> canonical map
    picks it up for later packets. Returns the number of spellings
    folded. Mutates identities in place.
    """
    folded = 0
    for node in snapshot_nodes or []:
        spellings = [node.get("node_id", "")]
        spellings += list((node.get("aliases") or {}).values())
        for raw in spellings:
            key = normalize_handle(str(raw or ""))
            if not key:
                continue
            identity = (identities or {}).get(key)
            if identity is None:
                continue
            seen = {
                h for handles in identity.aliases.values() for h in handles
            }
            if str(raw) in seen:
                continue
            identity.aliases.setdefault("mention", set()).add(str(raw))
            identity.evidence.append({
                "signal": "same_normalized_handle",
                "detail": (
                    f"mention node {str(raw)!r} folds into canonical "
                    f"{identity.canonical_id!r}"
                ),
            })
            folded += 1
    return folded


def _attach_entities(
    packets: list[AssetPacket], base: str | None
) -> tuple[list[AssetPacket], int]:
    """Return packets with metrics["entities"] attached, plus the count
    of stored enriched rows read.

    Two sources, unioned per packet: (1) the stored rows from
    packets_enriched.jsonl (entities computed by an earlier graph run
    under its own corpus — kept, never dropped); (2) an in-memory
    enrich_packets pass over the FULL current corpus, which backfills
    every packet the incremental enriched store never covered (the
    live store's 1,601 pre-enrichment packets) under one consistent
    salience filter. A packet's OWN metrics["entities"] — entities
    already attached to the row in packets.jsonl — are unioned back
    in as well: enrich_packets' document-frequency ceiling can drop
    an entity shared by every packet of a tiny corpus (3 packets
    sharing 2 entities, ceiling 2), and an explicitly attached entity
    must never be silently stripped by a corpus-wide salience rule
    meant for mined phrases. Nothing is written back to
    packets_enriched.jsonl here — the graph stage stays the store's
    sole writer, so a gates run can never duplicate or desync its
    rows. Pure in-memory work; the input packets are never mutated
    (enrich_packets returns new objects, and the overlay copies
    metrics).
    """
    stored = _load_enriched_entities(base)
    enriched = {p.packet_id: p for p in enrich_packets(packets)}
    attached: list[AssetPacket] = []
    for packet in packets:
        computed = enriched.get(packet.packet_id)
        if computed is None:
            attached.append(packet)
            continue
        entities = set((computed.metrics or {}).get("entities") or [])
        entities.update(stored.get(packet.packet_id, []))
        # The packet's own explicitly attached entities survive the
        # salience filter (see docstring).
        entities.update(
            normalize_entity(str(e))
            for e in (packet.metrics or {}).get("entities") or []
        )
        if entities == set((computed.metrics or {}).get("entities") or []):
            attached.append(computed)
            continue
        metrics = dict(computed.metrics or {})
        metrics["entities"] = sorted(entities)
        attached.append(AssetPacket(
            packet_id=computed.packet_id,
            source_url=computed.source_url,
            captured_at=computed.captured_at,
            creator_handle=computed.creator_handle,
            platform=computed.platform,
            kind=computed.kind,
            text=computed.text,
            metrics=metrics,
            raw_path=computed.raw_path,
            blocked_reason=computed.blocked_reason,
        ))
    return attached, len(stored)


def _probation_candidates(
    clusters: list[Cluster],
    by_id: dict[str, AssetPacket],
    known_creators: set[str] | None,
    creator_identities: dict[str, str] | None = None,
) -> dict[str, list[str]]:
    """Fallback-merged clusters of brand-new unknown creators.

    A cluster qualifies when it has >= 2 packets, EVERY member carries
    no entity beyond its own creator-handle key (identity, not a story
    signal — see cluster_packets), and EVERY member's creator is
    unknown to the graph. Such a cluster can only exist because the
    text fallback merged it (the entity rule cannot fire on a lone
    handle key at min_shared_entities=2, and no story entity is
    present), so it is the unknown creator entering the pipeline —
    the auto-probation hook: the gates stage flags it (audit row +
    result) for the s03/s04 probation watchlists to pick up. Returns
    {cluster_id: [handles]}. No view/subscriber counts exist on RSS
    packets, so no ProbationWatchlist.place() call is possible here —
    place() needs a view-to-subscriber spike and a Desi region,
    neither of which the packets carry; flagging is the gates stage's
    half of the contract. With known_creators=None (no graph snapshot)
    nothing qualifies: unknown-ness cannot be established, so nothing
    is flagged rather than flagging every fallback cluster.

    With creator_identities (handle -> canonical id from the run's
    resolved identities) a cluster's creators are canonical ids, not
    raw handles: "Ducky Bhai" on YouTube and "@duckybhai" on TikTok
    count as ONE creator for the unknown check and the returned list,
    so a split creator is one probation decision, not three. Without
    the map the previous raw-handle behaviour stands.
    """
    if known_creators is None:
        return {}
    candidates: dict[str, list[str]] = {}
    for cluster in clusters:
        members = [by_id[pid] for pid in cluster.packet_ids if pid in by_id]
        if len(members) < 2:
            continue
        if any(
            packet_entities(p) - {normalize_entity(p.creator_handle or "")}
            for p in members
        ):
            continue
        handles = {(p.creator_handle or "") for p in members}
        if creator_identities is None:
            if any(
                normalize_entity(h) in known_creators for h in handles if h
            ):
                continue
            candidates[cluster.cluster_id] = sorted(handles)
            continue
        creators = {
            creator_identities.get(normalize_entity(h), normalize_entity(h))
            for h in handles
            if h
        }
        creators.discard("")
        if creators and not (creators & known_creators):
            candidates[cluster.cluster_id] = sorted(creators)
    return candidates


def _write_spillover_events(base: str | None, events) -> str | None:
    """Write spillover events as JSONL (one row per event).

    Derived snapshot, rewritten deterministically on every run — the
    same precedent as s05 correlation.write_correlated_stories, so a
    re-run never duplicates events and a fresh packet set replaces
    stale ones. No events -> no file (a previous run's file is
    removed, so a stale event can never linger). Returns the path
    written, or None when nothing was written.
    """
    path = JsonlStore("spillover_events", base=base).path
    if not events:
        if os.path.exists(path):
            os.remove(path)
        return None
    with open(path, "w", encoding="utf-8") as f:
        for event in events:
            f.write(json.dumps(
                spillover_event_to_dict(event), ensure_ascii=False) + "\n")
    return path


def run_gates_stage(base: str | None = None, *, rebuild: bool = False) -> dict:
    """Stage 3: cluster packets, gate every cluster, write Leads + audit.

    Reads AssetPackets from packets.jsonl in ``base`` (defaults to the
    configured data dir), attaches entities (stored packets_enriched
    rows overlaid, backfilled in-memory by s03 enrich_packets — see
    _attach_entities), resolves creator identities once
    (s03 resolve_creators; mention-derived graph nodes folded in on
    normalized-handle equality only — see _fold_mention_nodes), clusters
    them with
    cluster_packets(min_shared_entities=2, known_creators=<graph
    nodes>, creator_identities=<handle -> canonical id>) — at
    min_shared_entities=1 FWICE chains into a 628-packet blob, and the
    text fallback fires only for brand-new unknown creators — collapses
    task-63 duplicates store-wide BEFORE leads are written (FIX 6: the
    earliest packet of each duplicate set is the origin; later overlaps
    are recorded in the audit row's ``duplicate_of``, never silently
    dropped; comments are excluded from dedupe — distinct engagement,
    never re-uploads; a duplicate's cluster folds into its origin's
    cluster, so one lead is written per merged cluster), and runs the
    gates on EVERY cluster via admit_cluster — there is no path that
    admits a cluster without the gates, and every refusal names its
    blocked_reason. Source-account relevance (Bushra, 2026-12-08) runs
    as the fifth registry gate: a cluster with no tie to a roster
    creator (lead entities, normalized title, or a packet
    creator_handle — see s07_gates.relevance) is quarantined as
    off_brief_no_roster_entity, never deleted; the roster comes from
    <base>/config.ini, and a data dir without one skips the relevance
    check (reported as "relevance_roster": null). Gates run on the kept
    origin packets only, so three copies of one clip still count as one
    clip for the single-clip gate.
    Clusters of brand-new unknown creators (multi-packet, no member
    carrying any entity beyond its own creator-handle key, all
    creators outside the graph — mergeable only via the text fallback)
    are flagged ``probation_candidate`` in the audit row and counted
    in the result, for the s03/s04 probation watchlists to pick up;
    their creators are listed by canonical id, so one split creator is
    one probation decision. The result also reports
    ``creator_identities`` (resolved identities in this run),
    ``mention_nodes_folded`` (graph nodes folded into identities) and
    ``known_creators`` (canonical creators known to the graph).
    Writes:

      - leads.jsonl: one Lead per cluster. Admitted leads get
        status "new"; refused leads get status "quarantined" with
        blocked_reason set. Each lead carries lead_id, title (earliest
        packet's text), entities, platforms, earliest receipt stamp
        (apply_receipt_stamp), and created_at.
      - gated_stories.jsonl: one audit row per cluster (cluster_id,
        packet_ids, duplicate_of, dropped_packet_ids, per-gate verdicts,
        the deciding verdict's gate and blocked_reason, lead_id).
      - clusters.jsonl: one row per cluster, the lead -> packet join
        the scoring stage reads (task 71+): {"cluster_id", "lead_id",
        "packet_ids"}. packet_ids are the kept origin packets — the
        packets belonging to the lead. Without this file the scoring
        stage finds no packets for any lead (Lead rows carry no packet
        list) and everything scores 0.0.
      - spillover_events.jsonl: one row per detected cross-surface
        spillover event (s05 detect_spillover, task 44 — second-brain
        decision 2026-12-06), rewritten deterministically on every
        run. Computed on the kept origin packets AFTER clustering /
        dedupe and BEFORE the admit loop, so a cluster taking part in
        an event carries the "cross_surface_spillover" signal into
        single_clip_gate (a story that jumped surfaces is not an
        isolated single clip), the audit row records the event ids,
        and run_scoring_stage reads the file for the correlation
        bonus. Roster: graph snapshot canonical names filtered by
        s05 build_spillover_roster (multi-word phrases only). No gate
        threshold changes.

    Idempotent: a re-run skips clusters whose lead_id already exists in
    leads.jsonl (and whose cluster_id already exists in
    gated_stories.jsonl / clusters.jsonl), so no row is ever duplicated.
    The returned counts describe this run's evaluation; ``leads_written``
    counts only rows appended by this run (0 on a clean re-run).

    With rebuild=True the stage rebuilds all three output files from
    the CURRENT store instead of appending: existing leads.jsonl,
    gated_stories.jsonl and clusters.jsonl are deleted first, then every
    current cluster is written fresh — stale leads from earlier runs
    (e.g. singleton leads for packets that have since clustered, or
    duplicates that have since collapsed) are gone. Default False:
    rebuilds are a deliberate, operator-approved operation, never a
    side effect of a routine run.
    """
    packets = [
        from_dict(AssetPacket, row)
        for row in JsonlStore("packets", base).read_all()
    ]
    # Entity-graph wiring: attach entities (stored enriched rows +
    # in-memory backfill) and the graph's known creators, then cluster
    # on shared entities at min_shared_entities=2.
    packets, packets_enriched_rows = _attach_entities(packets, base)
    # Creator-identity wiring: resolve the run's creators ONCE — one
    # CreatorIdentity per real person, cross-platform aliases merged
    # on a concrete shared signal (s03_graph.identity.resolve_creators)
    # — then fold mention-derived graph nodes into those identities
    # (same normalized handle only; see _fold_mention_nodes), and run
    # clustering + probation on canonical creator ids, not raw handle
    # strings. Genuinely unknown creators keep the previous behaviour:
    # their canonical id is just their normalized handle, so the text
    # fallback and the probation flag still apply to them.
    identities = resolve_creators(packets)
    snapshot = _load_graph_snapshot(base)
    mention_nodes_folded = _fold_mention_nodes(
        identities, (snapshot or {}).get("nodes", []) or []
    )
    handle_to_canonical = _handle_to_canonical(identities)
    known_creators = _known_creators_from_snapshot(
        snapshot, handle_to_canonical
    )
    # Fix 3: link comments to their parent packets first (records
    # metrics["parent_packet_id"]), then fold each linked comment's
    # cluster into its parent's cluster — clustering.py is untouched.
    packets = attach_comments_to_parents(packets)
    clusters = _rekey_clusters_to_content(
        merge_linked_comments_into_parent_clusters(
            cluster_packets(
                packets,
                min_shared_entities=2,
                known_creators=known_creators,
                creator_identities=handle_to_canonical,
            ),
            packets,
        ),
        packets,
    )
    # Fix 6: task-63 dedupe across the store, BEFORE leads are written.
    # Comments are excluded from the dedupe input: two comments with the
    # same short text are distinct engagement, not re-uploads, and a
    # comment must never be dropped as a clip's duplicate either.
    store_dedupe = _collapse_duplicates_memoized(
        [p for p in packets if p.kind != "comment"]
    )
    clusters_before_dedupe = len(clusters)
    clusters, duplicates_by_cluster = _merge_duplicate_clusters(
        clusters, store_dedupe.duplicate_of, packets
    )
    by_id = {p.packet_id: p for p in packets}
    # Brand-new unknown creators, merged only via the text fallback:
    # flagged for the probation watchlists (see _probation_candidates).
    # Creators are canonical ids here, so a split creator is one
    # probation decision, not one per spelling.
    probation = _probation_candidates(
        clusters, by_id, known_creators, handle_to_canonical
    )
    # Spillover wiring (second-brain decision, 2026-12-06): detect
    # cross-surface spillover on the KEPT origin packets, AFTER
    # clustering/dedupe and BEFORE the admit loop below, so the events
    # are available to the gates decisions (a cluster taking part in
    # an event carries the "cross_surface_spillover" signal into
    # single_clip_gate) and to scoring (events are written to
    # spillover_events.jsonl, which run_scoring_stage reads for the
    # correlation bonus). The roster is the graph snapshot's canonical
    # names filtered by build_spillover_roster (multi-word phrases
    # only — substring matching is only safe for phrases). No gate
    # threshold changes: the signal only ever ADDS the spillover the
    # single-clip gate already asks about.
    kept_packets = [
        by_id[pid]
        for cluster in clusters
        for pid in cluster.packet_ids
        if pid in by_id
    ]
    spillover_roster = build_spillover_roster(
        (snapshot or {}).get("nodes", []) or []
    )
    spillover_events = detect_spillover(kept_packets, spillover_roster)
    _write_spillover_events(base, spillover_events)
    spillover_by_packet: dict[str, list[str]] = {}
    for event in spillover_events:
        for pid in event.packet_ids:
            spillover_by_packet.setdefault(pid, []).append(event.event_id)
    spillover_cluster_ids = {
        cluster.cluster_id
        for cluster in clusters
        if any(pid in spillover_by_packet for pid in cluster.packet_ids)
    }
    packets_with_entities = sum(
        1 for p in packets if packet_entities(p)
    )
    # Source-account relevance (Bushra, 2026-12-08): the roster set for
    # this data dir, or None when it has no config.ini (fixture dirs) —
    # then the relevance gate is not evaluated for this run. The live
    # data dir always has config.ini. The count is reported in the
    # result so a missing roster is visible, never silent.
    roster = roster_from_data_dir(base)

    lead_store = JsonlStore("leads", base)
    audit_store = JsonlStore("gated_stories", base)
    cluster_store = JsonlStore("clusters", base)
    if rebuild:
        # Full rebuild from the CURRENT store: drop all three output
        # files so stale leads/audit rows/cluster rows from earlier runs
        # cannot linger.
        for store in (lead_store, audit_store, cluster_store):
            if os.path.exists(store.path):
                os.remove(store.path)
        existing_lead_ids: set[str] = set()
        existing_audit_ids: set[str] = set()
        existing_cluster_ids: set[str] = set()
    else:
        existing_lead_ids = {
            r.get("lead_id") for r in lead_store.read_all() if r.get("lead_id")
        }
        existing_audit_ids = {
            r.get("cluster_id") for r in audit_store.read_all()
            if r.get("cluster_id")
        }
        existing_cluster_ids = {
            r.get("cluster_id") for r in cluster_store.read_all()
            if r.get("cluster_id")
        }

    admitted = 0
    quarantined = 0
    leads_written = 0
    audit_written = 0
    clusters_written = 0
    blocked_reasons: dict[str, int] = {}

    for cluster in clusters:
        members = [by_id[pid] for pid in cluster.packet_ids if pid in by_id]
        # Spillover signal for this cluster: the events its packets
        # take part in (see above). The SAME signal goes into the
        # admit decision and the per-gate audit detail, so the audit
        # row never disagrees with the decision.
        cluster_spillover_events = sorted({
            event_id
            for pid in cluster.packet_ids
            for event_id in spillover_by_packet.get(pid, [])
        })
        spillover_signals = (
            ["cross_surface_spillover"]
            if cluster_spillover_events else []
        )
        # The authoritative decision — gates run on every cluster.
        verdict = admit_cluster(
            cluster, members, spillover=spillover_signals, roster=roster)
        # Per-gate detail for the audit row (same inputs, same outcome).
        ctx = context_from_packets(
            members, spillover=spillover_signals, roster=roster,
            title=_cluster_title(members, cluster),
            entities=list(cluster.entities))
        gate_verdicts: dict[str, dict] = {}
        for gate_fn in GATES:
            gate_verdict = gate_fn(ctx)
            gate_verdicts[gate_fn.__name__] = {
                "passed": gate_verdict.passed,
                "blocked_reason": gate_verdict.blocked_reason,
            }

        lead_id = f"lead-{cluster.cluster_id}"
        if verdict.passed:
            admitted += 1
            status, blocked = "new", ""
        else:
            quarantined += 1
            status, blocked = "quarantined", verdict.blocked_reason
            blocked_reasons[blocked] = blocked_reasons.get(blocked, 0) + 1

        if lead_id not in existing_lead_ids:
            lead = Lead(
                lead_id=lead_id,
                title=_cluster_title(members, cluster),
                entities=list(cluster.entities),
                platforms=sorted({p.platform for p in members}),
                status=status,
                blocked_reason=blocked,
                created_at=utcnow(),
            )
            apply_receipt_stamp(lead, members)
            lead_store.append(to_dict(lead))
            existing_lead_ids.add(lead_id)
            leads_written += 1

        if cluster.cluster_id not in existing_audit_ids:
            cluster_dups = duplicates_by_cluster.get(cluster.cluster_id, {})
            audit_store.append(
                {
                    "cluster_id": cluster.cluster_id,
                    "packet_ids": list(cluster.packet_ids),
                    "duplicate_of": dict(cluster_dups),
                    "dropped_packet_ids": sorted(cluster_dups),
                    "gate_verdicts": gate_verdicts,
                    "verdict_gate": verdict.gate,
                    "passed": verdict.passed,
                    "blocked_reason": verdict.blocked_reason,
                    "lead_id": lead_id,
                    "spillover_events": cluster_spillover_events,
                    "probation_candidate": cluster.cluster_id in probation,
                    "probation_creators": probation.get(cluster.cluster_id, []),
                }
            )
            existing_audit_ids.add(cluster.cluster_id)
            audit_written += 1

        if cluster.cluster_id not in existing_cluster_ids:
            # The lead -> packet join for the scoring stage: exactly
            # {"cluster_id", "lead_id", "packet_ids"} — the schema the
            # scoring stage reads, no extra fields.
            cluster_store.append(
                {
                    "cluster_id": cluster.cluster_id,
                    "lead_id": lead_id,
                    "packet_ids": list(cluster.packet_ids),
                }
            )
            existing_cluster_ids.add(cluster.cluster_id)
            clusters_written += 1

    return {
        "clusters": len(clusters),
        "admitted": admitted,
        "quarantined": quarantined,
        "blocked_reasons": blocked_reasons,
        "leads_written": leads_written,
        "gated_stories_written": audit_written,
        "clusters_written": clusters_written,
        "duplicates_collapsed": len(store_dedupe.duplicate_of),
        "clusters_merged": clusters_before_dedupe - len(clusters),
        "rebuilt": rebuild,
        "packets_with_entities": packets_with_entities,
        "packets_enriched_rows": packets_enriched_rows,
        "probation_candidates": len(probation),
        "probation_candidate_clusters": sorted(probation),
        "creator_identities": len(identities),
        "mention_nodes_folded": mention_nodes_folded,
        "known_creators": (
            len(known_creators) if known_creators is not None else 0
        ),
        "spillover_events": len(spillover_events),
        "spillover_event_ids": [e.event_id for e in spillover_events],
        "spillover_clusters": len(spillover_cluster_ids),
        "relevance_roster": len(roster) if roster is not None else None,
        "relevance_quarantined": blocked_reasons.get(
            RELEVANCE_BLOCKED_REASON, 0),
    }
