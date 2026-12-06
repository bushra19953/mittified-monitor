"""Tests for task 34 — second-degree budding around rising entrants."""

from fixtures import edge, node
from recruitment.second_degree import bud_second_degree


def _graph():
    # entrant --a(3)-- b(2) and e(2.5); entrant --d(1); b --c(2) is 3 hops out.
    return [
        edge("entrant", "a", 3.0),
        edge("a", "b", 2.0),
        edge("a", "e", 2.5),
        edge("b", "c", 2.0),
        edge("entrant", "d", 1.0),
    ]


def test_buds_first_and_second_degree():
    buds = bud_second_degree(_graph(), "entrant")
    by_id = {b.handle: b for b in buds}
    assert by_id["a"].degree == 1
    assert by_id["d"].degree == 1
    assert by_id["b"].degree == 2
    assert by_id["e"].degree == 2
    assert "c" not in by_id  # three hops out, not second degree
    assert all(b.source == "second_degree" for b in buds)


def test_relation_path_recorded():
    buds = bud_second_degree(_graph(), "entrant")
    by_id = {b.handle: b for b in buds}
    assert by_id["a"].relation_path == ["entrant", "a"]
    assert by_id["b"].relation_path == ["entrant", "a", "b"]
    assert by_id["e"].relation_path == ["entrant", "a", "e"]


def test_degree_one_before_degree_two():
    buds = bud_second_degree(_graph(), "entrant")
    degrees = [b.degree for b in buds]
    assert degrees == sorted(degrees)
    assert degrees[0] == 1


def test_exclusions_and_entrant_never_returned():
    buds = bud_second_degree(_graph(), "entrant", exclude=("a",))
    handles = [b.handle for b in buds]
    assert "entrant" not in handles
    assert "a" not in handles
    # b and e are reachable only via a, so they must not appear either
    assert "b" not in handles
    assert "e" not in handles
    assert handles == ["d"]


def test_weight_threshold_filters_weak_edges():
    buds = bud_second_degree(_graph(), "entrant", min_weight=2.5)
    assert [b.handle for b in buds] == ["a", "e"]


def test_max_candidates_cap():
    edges = [edge("entrant", f"n{i}", 1.0) for i in range(10)]
    buds = bud_second_degree(edges, "entrant", max_candidates=3)
    assert len(buds) == 3


def test_unknown_entrant_buds_nothing():
    assert bud_second_degree(_graph(), "fixture_ghost") == []


def test_node_info_attached_when_known():
    nodes = {"a": node("a", "Fixture A", subscribers=42_000)}
    buds = bud_second_degree(_graph(), "entrant", nodes_by_id=nodes)
    a = next(b for b in buds if b.handle == "a")
    assert a.canonical_name == "Fixture A"
    assert a.subscribers == 42_000
