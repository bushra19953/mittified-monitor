"""Task 35 — cross-platform identity aliases as one canonical node.

A spike on one surface must trigger monitoring on every surface linked to the
same creator. This module is pure bookkeeping: it resolves handles to a
canonical node and fans a spike out to all linked surfaces. It performs no
network calls and never touches a login; the actual re-prioritisation of
polling lives in the sweep slice (s02), which consumes the fan-out list.
"""

from __future__ import annotations

from mittified_monitor.core.models import GraphNode

PLATFORMS = ("youtube", "instagram", "x", "facebook", "tiktok", "news")


def normalise_handle(handle: str) -> str:
    """Lowercase, strip whitespace and a leading '@', collapse every run of
    separators (space, dot, dash, underscore) to a single underscore, so
    "Fixture Alpha", "fixture.alpha" and "@fixture_alpha" all match."""
    import re

    clean = re.sub(r"[^a-z0-9]+", "_", (handle or "").strip().lstrip("@").lower())
    return clean.strip("_")


def candidate_id_for(handle: str) -> str:
    """Stable, filesystem-safe id for a recruited handle."""
    clean = normalise_handle(handle)
    return f"cand-{clean or 'unknown'}"


class AliasIndex:
    """(platform, normalised handle) -> canonical node_id."""

    def __init__(self) -> None:
        self._by_handle: dict[tuple[str, str], str] = {}
        self._nodes: dict[str, GraphNode] = {}

    def register(self, node: GraphNode) -> None:
        """Index a node under every handle in its aliases map, plus its
        canonical name as a youtube-style handle for convenience."""
        self._nodes[node.node_id] = node
        for platform, handle in (node.aliases or {}).items():
            key = (platform.lower(), normalise_handle(handle))
            if key[1]:
                self._by_handle.setdefault(key, node.node_id)
        # Canonical name is also resolvable (handles are often the name).
        key = ("youtube", normalise_handle(node.canonical_name))
        if key[1]:
            self._by_handle.setdefault(key, node.node_id)

    def resolve(self, platform: str, handle: str) -> str | None:
        """Canonical node_id for a platform handle, or None if unknown."""
        return self._by_handle.get((platform.lower(), normalise_handle(handle)))

    def node(self, node_id: str) -> GraphNode | None:
        return self._nodes.get(node_id)

    def fan_out(self, node_id: str, spiked_platform: str | None = None) -> list[str]:
        """All platforms linked to this canonical node, spiked one first.

        A spike on one surface triggers monitoring on every linked surface
        (task 35). Returns [] for an unknown node. The caller (sweep) decides
        the poll order; this list is the complete trigger set.
        """
        node = self._nodes.get(node_id)
        if node is None:
            return []
        platforms = sorted({p.lower() for p in (node.aliases or {}).keys()})
        if spiked_platform and spiked_platform.lower() in platforms:
            platforms.remove(spiked_platform.lower())
            platforms.insert(0, spiked_platform.lower())
        return platforms

    def merge_nodes(self, primary: GraphNode, duplicate: GraphNode) -> GraphNode:
        """Merge a duplicate node into a primary (same creator, two records).

        Keeps the primary node_id/canonical name; unions aliases (primary wins
        on platform conflict); takes the max subscribers/baseline and the
        latest last_seen_at; state is active if either node is active, else
        the primary's state. Returns a new GraphNode; inputs are untouched.
        """
        aliases = dict(duplicate.aliases or {})
        aliases.update(primary.aliases or {})
        state = primary.state
        if duplicate.state == "active":
            state = "active"
        last_seen = max(
            (primary.last_seen_at or "", duplicate.last_seen_at or ""),
        )
        return GraphNode(
            node_id=primary.node_id,
            canonical_name=primary.canonical_name,
            aliases=aliases,
            subscribers=max(primary.subscribers, duplicate.subscribers),
            baseline_median_views=max(
                primary.baseline_median_views, duplicate.baseline_median_views
            ),
            state=state,
            last_seen_at=last_seen,
        )


def reprioritise_surfaces(fan_out: list[str], current_order: list[str]) -> list[str]:
    """Task 35 trigger (pure): move the fan-out surfaces to the front of a
    polling order, in fan-out order (spiked surface first), keeping the
    relative order of everything else. Surfaces in neither list are
    untouched; a surface already first stays first. The sweep calls this
    the moment a spike is detected so the linked surfaces poll next."""
    wanted = [s for s in (fan_out or []) if s in current_order]
    rest = [s for s in current_order if s not in wanted]
    return wanted + rest
