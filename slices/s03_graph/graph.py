"""Living weighted graph — tasks 21 and 22.

The 1,368 historical entities are a living graph: every co-mention, reply,
or roast raises edge weight, and unmentioned nodes decay on a 30-day
half-life. Active slots are EARNED — by recent view velocity or
cross-creator spillover — never whitelisted. There is no permanent VIP list
anywhere in this module; `pin_vip()` exists only to fail loudly if any
caller ever tries to add one.

Persistence is append-only JSONL through core.store ("graph_state"), one
snapshot record per save; load takes the latest snapshot. All timestamps are
ISO-8601 UTC strings (see core.models.utcnow).
"""

from __future__ import annotations

from datetime import datetime, timezone

from mittified_monitor.core.models import (
    AssetPacket,
    GraphEdge,
    GraphNode,
    from_dict,
    to_dict,
    utcnow,
)
from mittified_monitor.core.store import JsonlStore

from .discovery import extract_description_credits, extract_mentions
from .entities import enrich_packets

# --- task 21: edge bump weights per interaction kind -------------------------
BUMP_WEIGHTS = {
    "co-mention": 1.0,
    "reply": 1.5,
    "roast": 2.0,
}

# --- task 21: decay -----------------------------------------------------------
HALF_LIFE_DAYS = 30.0
EDGE_PRUNE_BELOW = 0.05  # edges decayed below this are dropped

# --- task 22: earning an active slot ------------------------------------------
# A node holds an active slot when its recent breakout score clears this, or
# when it has a strong edge to a node that is already active (spillover).
VELOCITY_FLOOR = 1.5
SPILLOVER_FLOOR = 2.0
# A node with no qualifying signal for this long has faded to cold storage.
ACTIVE_WINDOW_DAYS = 7.0

STORE_NAME = "graph_state"


def _parse_ts(ts: str) -> datetime:
    if not ts:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _days_between(earlier: str, later: str) -> float:
    delta = _parse_ts(later) - _parse_ts(earlier)
    return max(delta.total_seconds() / 86400.0, 0.0)


class LivingGraph:
    """In-memory living graph over core GraphNode / GraphEdge records."""

    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: dict[tuple[str, str], GraphEdge] = {}
        # Packet ids whose mentions have already been applied to this
        # graph. Persisted in the snapshot so run_graph_stage() is safe
        # to re-run: a second pass skips already-applied packets instead
        # of bumping the same edges a second time.
        self.processed_packet_ids: set[str] = set()
        # Timestamp decay was last applied. Decay is incremental: each pass
        # only ages the interval since the previous pass (or since the edge's
        # last bump, whichever is later), so calling decay() twice for the
        # same moment is a no-op instead of double-decaying.
        self._last_decay_at: str | None = None

    # -- nodes -----------------------------------------------------------------
    def add_node(self, node: GraphNode) -> GraphNode:
        """Add or replace a node by id. Never overwrites a live state with
        a bare import: an existing node's state is preserved unless the new
        record explicitly carries a non-cold state."""
        existing = self.nodes.get(node.node_id)
        if existing is not None and node.state == "cold" and existing.state != "cold":
            node.state = existing.state
            node.last_seen_at = node.last_seen_at or existing.last_seen_at
        self.nodes[node.node_id] = node
        return node

    def add_alias(self, node_id: str, platform: str, handle: str) -> None:
        """Record one cross-platform handle on a canonical node (task 35
        plumbing; alias-aware discovery lives in s04_recruitment)."""
        node = self.nodes[node_id]  # KeyError when the node is unknown: loud.
        node.aliases[platform] = handle

    # -- edges -----------------------------------------------------------------
    def bump(self, src_id: str, dst_id: str, kind: str, at: str | None = None) -> GraphEdge:
        """Task 21: one co-mention / reply / roast raises the edge weight.

        Co-mentions are symmetric, so both directions are bumped. Replies
        and roasts are directional: only src -> dst. Both endpoints' last
        seen timestamps move to `at`. Unknown kind raises ValueError.
        """
        if kind not in BUMP_WEIGHTS:
            raise ValueError(f"unknown interaction kind: {kind!r} (want one of {sorted(BUMP_WEIGHTS)})")
        if src_id not in self.nodes or dst_id not in self.nodes:
            raise KeyError(f"bump needs both endpoints in the graph: {src_id!r}, {dst_id!r}")
        at = at or utcnow()
        edge = self._bump_one(src_id, dst_id, BUMP_WEIGHTS[kind], at)
        if kind == "co-mention" and src_id != dst_id:
            self._bump_one(dst_id, src_id, BUMP_WEIGHTS[kind], at)
        return edge

    def _bump_one(self, src_id: str, dst_id: str, amount: float, at: str) -> GraphEdge:
        edge = self.edges.get((src_id, dst_id))
        if edge is None:
            edge = GraphEdge(src=src_id, dst=dst_id, weight=0.0, last_bump_at=at)
            self.edges[(src_id, dst_id)] = edge
        edge.weight = round(edge.weight + amount, 3)
        edge.last_bump_at = at
        self.nodes[src_id].last_seen_at = at
        self.nodes[dst_id].last_seen_at = at
        return edge

    def incident_edges(self, node_id: str) -> list[GraphEdge]:
        return [e for (s, d), e in self.edges.items() if s == node_id or d == node_id]

    # -- decay -------------------------------------------------------------------
    def decay(self, now: str | None = None) -> dict:
        """Task 21: apply the 30-day half-life to every edge.

        weight *= 0.5 ** (days_since_last_bump / 30). Edges decayed below
        EDGE_PRUNE_BELOW are dropped. Nodes left with no incident edges and
        no recent sighting fall to "cold". Returns a small report.
        """
        now = now or utcnow()
        pruned = 0
        for key in list(self.edges):
            edge = self.edges[key]
            # Decay only the interval since the last decay pass (or since
            # the edge's last bump, whichever is later).
            start = edge.last_bump_at
            if self._last_decay_at and _parse_ts(self._last_decay_at) > _parse_ts(start):
                start = self._last_decay_at
            days = _days_between(start, now)
            edge.weight = round(edge.weight * (0.5 ** (days / HALF_LIFE_DAYS)), 4)
            if edge.weight < EDGE_PRUNE_BELOW:
                del self.edges[key]
                pruned += 1
        self._last_decay_at = now
        cold = 0
        for node in self.nodes.values():
            if node.state == "probation":
                continue  # probation is owned by ProbationWatchlist
            touched = self.incident_edges(node.node_id)
            stale = _days_between(node.last_seen_at, now) > ACTIVE_WINDOW_DAYS
            if not touched and stale and node.state != "cold":
                node.state = "cold"
                cold += 1
        return {"pruned_edges": pruned, "faded_to_cold": cold, "edges_left": len(self.edges)}

    # -- task 22: earned slots, no whitelist -------------------------------------
    def pin_vip(self, node_id: str) -> None:
        """Deliberately refused. Task 22 bans permanent VIP whitelists: a
        slot is earned by recent velocity or spillover, or it is lost. This
        method exists so any future caller that tries to pin a creator gets
        a loud failure instead of a silent permanent slot."""
        raise RuntimeError(
            "task 22: permanent VIP whitelists are banned — "
            f"node {node_id!r} must earn its active slot from recent velocity or spillover"
        )

    def refresh_active_slots(self, now: str | None = None,
                             breakout_scores: dict[str, float] | None = None) -> dict:
        """Recompute which nodes hold an active slot, from pre-decay state.

        A node is active when its breakout score clears VELOCITY_FLOOR, or
        when it has an edge at/above SPILLOVER_FLOOR to a node that was
        active before this pass. Anything else fades to cold. Probation
        nodes are untouched (owned by ProbationWatchlist). States are read
        from a snapshot taken before the pass, so the result cannot depend
        on iteration order.
        """
        now = now or utcnow()
        scores = breakout_scores or {}
        before = {nid: n.state for nid, n in self.nodes.items()}
        changed = {"activated": [], "faded": []}
        for node in self.nodes.values():
            if node.state == "probation":
                continue
            earned = scores.get(node.node_id, 0.0) >= VELOCITY_FLOOR
            if not earned:
                for edge in self.incident_edges(node.node_id):
                    other = edge.dst if edge.src == node.node_id else edge.src
                    if edge.weight >= SPILLOVER_FLOOR and before.get(other) == "active":
                        earned = True
                        break
            new_state = "active" if earned else "cold"
            if new_state != node.state:
                (changed["activated"] if earned else changed["faded"]).append(node.node_id)
            node.state = new_state
        return changed

    def tick(self, now: str | None = None, breakout_scores: dict[str, float] | None = None) -> dict:
        """One maintenance pass: decay, then re-earn active slots."""
        now = now or utcnow()
        report = self.decay(now)
        report.update(self.refresh_active_slots(now, breakout_scores))
        return report

    def cold_storage(self) -> list[GraphNode]:
        """Nodes currently faded to cold storage (task 22)."""
        return [n for n in self.nodes.values() if n.state == "cold"]

    def active_nodes(self) -> list[GraphNode]:
        return [n for n in self.nodes.values() if n.state == "active"]

    # -- persistence (append-only JSONL snapshots) -------------------------------
    def save(self, base: str | None = None) -> None:
        JsonlStore(STORE_NAME, base=base).append({
            "type": "snapshot",
            "at": utcnow(),
            "last_decay_at": self._last_decay_at,
            "processed_packet_ids": sorted(self.processed_packet_ids),
            "nodes": [to_dict(n) for n in self.nodes.values()],
            "edges": [to_dict(e) for e in self.edges.values()],
        })

    @classmethod
    def load(cls, base: str | None = None) -> "LivingGraph":
        graph = cls()
        snapshots = [r for r in JsonlStore(STORE_NAME, base=base).read_all()
                     if r.get("type") == "snapshot"]
        if not snapshots:
            return graph
        latest = snapshots[-1]
        graph._last_decay_at = latest.get("last_decay_at")
        graph.processed_packet_ids = set(latest.get("processed_packet_ids") or [])
        for raw in latest.get("nodes", []):
            graph.nodes[raw["node_id"]] = from_dict(GraphNode, raw)
        for raw in latest.get("edges", []):
            graph.edges[(raw["src"], raw["dst"])] = from_dict(GraphEdge, raw)
        return graph


# --- pipeline stage: packets -> living graph ----------------------------------

PACKETS_STORE = "packets"
# Enriched packets (metrics["entities"] populated by entities.enrich_packets)
# are appended here, one row per packet, so downstream stages can read
# entity-bearing packets without the graph stage rewriting packets.jsonl
# (the store is append-only and packets.jsonl is the sweep's record).
ENRICHED_PACKETS_STORE = "packets_enriched"


def _normalise_handle(name: str) -> str:
    """Compare handles ignoring a leading '@' and case."""
    return (name or "").strip().lstrip("@").lower()


def run_graph_stage(base: str | None = None) -> dict:
    """Stage 2 of the end-to-end pipeline: build the living graph from
    captured packets.

    Reads AssetPackets from ``packets.jsonl`` in ``base``, adds one node
    per distinct ``creator_handle`` (``canonical_name`` = handle), bumps
    co-mention edges for @mentions and description credits found in each
    packet's text (plus a ``description`` entry in ``metrics`` where an
    adapter stored one), then runs one tick (30-day decay + active-slot
    re-earn) and saves the snapshot with ``LivingGraph.save(base)``.

    Safe to re-run: the graph is loaded first, nodes are keyed by handle
    so re-import never duplicates them, and packet ids already applied
    (persisted in the snapshot) are skipped, so edges are never bumped
    twice for the same packet.

    FIX 1 hook: packets are enriched with ``entities.enrich_packets``
    before graph building (corpus-mined recurring phrases need the full
    packet list), and each newly processed packet's enriched row is
    appended to ``packets_enriched.jsonl`` (one row per packet ever, via
    the same processed-id guard), so downstream clustering can read
    entity-bearing packets without the graph stage rewriting
    ``packets.jsonl`` (the store is append-only and packets.jsonl is the
    sweep's record). The graph itself is deliberately UNCHANGED by
    enrichment — no entity nodes or edges are added here, so node/edge
    counts keep their existing meaning (creator + mention graph); entity
    co-occurrence edges are a separate later step, not smuggled in with
    this fix. ``run_gates_stage`` still reads ``packets.jsonl`` today,
    so the parent must point it at the enriched store (or merge the
    entities) for the fix to reach the queue — see the FIX 1 report.

    No breakout scores are passed to the tick: RSS packets carry no view
    counts, so no velocity signal exists at this stage — a node earns an
    active slot only from a velocity score (velocity.py / later stages)
    or spillover from an already-active neighbour. On mention-free RSS
    data every node therefore stays cold; that is the graph's designed
    behaviour, not a missing step.

    Returns a report dict with at least ``packets_read``, ``nodes``,
    ``edges`` and ``active_nodes``.
    """
    rows = JsonlStore(PACKETS_STORE, base=base).read_all()
    graph = LivingGraph.load(base=base)

    packets_read = len(rows)
    processed = 0
    skipped = 0
    mentions_found = 0
    edges_bumped = 0
    packets_enriched = 0
    entities_found: set[str] = set()

    # Parse first (counting skips exactly as before), then enrich the
    # whole corpus: recurring-phrase mining needs every packet, including
    # ones already applied to the graph in an earlier run.
    parsed: list[AssetPacket] = []
    for row in rows:
        if not isinstance(row, dict):
            skipped += 1
            continue
        try:
            packet = from_dict(AssetPacket, row)
        except TypeError:
            skipped += 1
            continue
        if not packet.packet_id or not (packet.creator_handle or "").strip():
            skipped += 1
            continue
        parsed.append(packet)
    enriched = {p.packet_id: p for p in enrich_packets(parsed)}

    enriched_store = JsonlStore(ENRICHED_PACKETS_STORE, base=base)

    for packet in parsed:
        packet = enriched[packet.packet_id]
        handle = (packet.creator_handle or "").strip()
        if packet.packet_id in graph.processed_packet_ids:
            continue  # already applied — re-run safe, no double bump
        at = packet.captured_at or utcnow()

        node = graph.nodes.get(handle)
        if node is None:
            node = GraphNode(node_id=handle, canonical_name=handle,
                             last_seen_at=at)
            graph.add_node(node)
        elif at and (not node.last_seen_at
                     or _parse_ts(at) > _parse_ts(node.last_seen_at)):
            node.last_seen_at = at
        if packet.platform:
            node.aliases[packet.platform] = handle

        # FIX 1: count the distinct entity keys this packet carries
        # (report only — the graph itself takes no entity nodes/edges).
        for key in (packet.metrics or {}).get("entities") or []:
            entities_found.add(key)

        texts = [packet.text or ""]
        description = (packet.metrics or {}).get("description")
        if description:
            texts.append(str(description))
        names: list[str] = []
        for text in texts:
            for name in extract_mentions(text) + extract_description_credits(text):
                if name not in names:
                    names.append(name)
        mentions_found += len(names)
        for name in names:
            if _normalise_handle(name) == _normalise_handle(handle):
                continue  # self-mention: no self-edge
            if name not in graph.nodes:
                graph.add_node(GraphNode(node_id=name, canonical_name=name,
                                         last_seen_at=at))
            graph.bump(handle, name, "co-mention", at)
            edges_bumped += 1

        graph.processed_packet_ids.add(packet.packet_id)
        enriched_store.append(to_dict(packet))
        packets_enriched += 1
        processed += 1

    tick_report = graph.tick()
    graph.save(base=base)
    return {
        "packets_read": packets_read,
        "packets_processed": processed,
        "packets_skipped": skipped,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "active_nodes": len(graph.active_nodes()),
        "mentions_found": mentions_found,
        "edges_bumped": edges_bumped,
        "packets_enriched": packets_enriched,
        "entities_found": len(entities_found),
        "tick": tick_report,
    }
