"""Task 34 — bud second-degree connections around rising entrants.

When a rising creator enters the pool, their close circle (co-mentioned
collaborators, shared guests, rival responders one hop out, and the circle
behind them one more hop out) is recruited early, so it is already tracked
before the next escalation. Pure graph walk over core GraphEdge records —
no network calls.
"""

from __future__ import annotations

from collections import deque

from mittified_monitor.core.models import GraphEdge

from .aliases import candidate_id_for
from .models import RecruitmentCandidate


def bud_second_degree(
    edges: list[GraphEdge],
    entrant_id: str,
    min_weight: float = 1.0,
    max_candidates: int = 25,
    exclude: tuple[str, ...] = (),
    nodes_by_id: dict | None = None,
    now: str = "",
) -> list[RecruitmentCandidate]:
    """Breadth-first budding to depth 2 from `entrant_id`.

    Only edges with weight >= min_weight are followed. Degree-1 neighbours
    come first, then degree-2, each sorted by edge weight descending.
    The entrant, `exclude` ids and already-budded ids are never returned.
    """
    adjacency: dict[str, list[tuple[str, float]]] = {}
    for edge in edges:
        if edge.weight < min_weight:
            continue
        adjacency.setdefault(edge.src, []).append((edge.dst, edge.weight))
        adjacency.setdefault(edge.dst, []).append((edge.src, edge.weight))

    excluded = {entrant_id, *exclude}
    found: dict[str, tuple[int, list[str], float]] = {}  # id -> (degree, path, weight)
    queue: deque[tuple[str, int, list[str], float]] = deque()
    for neighbour, weight in sorted(
        adjacency.get(entrant_id, []), key=lambda t: -t[1]
    ):
        queue.append((neighbour, 1, [entrant_id, neighbour], weight))

    while queue:
        node_id, degree, path, weight = queue.popleft()
        if node_id in excluded or node_id in found:
            continue
        found[node_id] = (degree, path, weight)
        if degree == 1:
            for nxt, w in sorted(
                adjacency.get(node_id, []), key=lambda t: -t[1]
            ):
                if nxt not in excluded and nxt not in found:
                    queue.append((nxt, 2, path + [nxt], min(weight, w)))

    ordered = sorted(found.items(), key=lambda kv: (kv[1][0], -kv[1][2]))
    out: list[RecruitmentCandidate] = []
    for node_id, (degree, path, weight) in ordered[:max_candidates]:
        info = (nodes_by_id or {}).get(node_id)
        out.append(
            RecruitmentCandidate(
                candidate_id=candidate_id_for(node_id),
                handle=node_id,
                canonical_name=getattr(info, "canonical_name", "") or "",
                source="second_degree",
                role="second_degree",
                subscribers=getattr(info, "subscribers", 0) or 0,
                evidence=f"linked to rising entrant {entrant_id} "
                f"via {' -> '.join(path)} (edge weight {weight:g})",
                relation_path=path,
                degree=degree,
                discovered_at=now,
            )
        )
    return out
