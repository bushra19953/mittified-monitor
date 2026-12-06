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

Entry points (all enforce `run_all_gates`):
  - admit_lead(lead, ctx)        -> GateVerdict (mutates lead)
  - admit_cluster(cluster, packets, ctx) -> GateVerdict (cluster-level)
  - greenlit_feed(leads, contexts) -> list[Lead] (only passed leads)
  - run_gates_stage(base)        -> dict (Stage 3 pipeline: cluster the
    packets in packets.jsonl, collapse task-63 duplicates store-wide,
    gate every cluster, write one Lead per cluster to leads.jsonl + one
    audit row per cluster to gated_stories.jsonl + one row per cluster
    to clusters.jsonl (the lead -> packet join for scoring); idempotent
    on re-run, or a full rebuild with rebuild=True)

The Gemini Web gap findings (task 65) are HUMAN-side input: the <= 5-item
batch export (task 78, owned by the scoring slice) is read by a human in
Gemini Web, and the findings are entered as `GapFindings`. This code never
calls any AI API.
"""

from __future__ import annotations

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

from .clustering import (
    DEFAULT_OVERLAP_THRESHOLD,
    STOPWORDS,
    DedupeResult,
    apply_receipt_stamp,
    cluster_packets,
)
from .normalize import normalize_tokens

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


# ---------------------------------------------------------------------------
# Registry — the single source of truth. Entry points cannot skip a gate
# because they all call run_all_gates, which iterates this list.
# ---------------------------------------------------------------------------

GATES = (quarantine_gate, khabri_gap_gate, corroboration_gate, single_clip_gate)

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
) -> GateContext:
    """Build a GateContext from a cluster's packets.

    Derivable from packets: packet/platform counts, multi-creator spillover
    (>= 2 distinct handles), deleted-upload spillover (metrics flag), and
    primary-receipt presence (a post/clip/reel with a URL counts as video,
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
        elif p.kind in ("post", "clip", "reel") and p.source_url:
            receipt_kinds.append("video")
        elif p.kind == "podcast" and p.source_url:
            receipt_kinds.append("audio")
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
) -> GateVerdict:
    """Admit one cluster: build the context from its packets, run the gates.

    The verdict is returned; callers must act on it (admit_lead /
    greenlit_feed do). There is no path that admits a cluster without
    running the gates.
    """
    ctx = context_from_packets(
        packets,
        khabri_published=khabri_published,
        gap=gap,
        claim_kind=claim_kind,
        self_claim_only=self_claim_only,
        corroboration=corroboration,
        spillover=spillover,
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
    duplicates instead of silently dropping them. Merged clusters keep
    the smallest cluster_id of the group, the union of entities, the
    earliest first_seen_at, and packet_ids in input-packet order.
    Clusters with no duplicate edge pass through unchanged. A duplicate
    whose origin is in no cluster is kept, never silently dropped: only
    duplicates with a clustered origin are folded away.
    """
    cluster_of: dict[str, int] = {}
    for idx, cluster in enumerate(clusters):
        for pid in cluster.packet_ids:
            cluster_of[pid] = idx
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
        cluster_id = min(c.cluster_id for c in member_clusters)
        packet_ids = sorted(
            {pid for c in member_clusters for pid in c.packet_ids} - dropped,
            key=lambda pid: order.get(pid, 1 << 30),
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


def run_gates_stage(base: str | None = None, *, rebuild: bool = False) -> dict:
    """Stage 3: cluster packets, gate every cluster, write Leads + audit.

    Reads AssetPackets from packets.jsonl in ``base`` (defaults to the
    configured data dir), clusters them with cluster_packets, collapses
    task-63 duplicates store-wide BEFORE leads are written (FIX 6: the
    earliest packet of each duplicate set is the origin; later overlaps
    are recorded in the audit row's ``duplicate_of``, never silently
    dropped; comments are excluded from dedupe — distinct engagement,
    never re-uploads; a duplicate's cluster folds into its origin's
    cluster, so one lead is written per merged cluster), and runs the
    gates on EVERY
    cluster via admit_cluster — there is no path that admits a cluster
    without the gates, and every refusal names its blocked_reason.
    Gates run on the kept origin packets only, so three copies of one
    clip still count as one clip for the single-clip gate. Writes:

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
    # Fix 3: link comments to their parent packets first (records
    # metrics["parent_packet_id"]), then fold each linked comment's
    # cluster into its parent's cluster — clustering.py is untouched.
    packets = attach_comments_to_parents(packets)
    clusters = merge_linked_comments_into_parent_clusters(
        cluster_packets(packets), packets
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
        # The authoritative decision — gates run on every cluster.
        verdict = admit_cluster(cluster, members)
        # Per-gate detail for the audit row (same inputs, same outcome).
        ctx = context_from_packets(members)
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
    }
