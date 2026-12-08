"""Tests for graph-stage creator-identity wiring: the stored graph holds
one merged node per creator (canonical id, per-platform aliases, merge
evidence recorded in the snapshot).

All handles are invented fixtures; no network, no real data. The live
proof for the real creators (duckybhai / mittified / soomrosays) is the
--pipeline run on data_live, not these tests.
"""

from mittified_monitor.core.models import (
    AssetPacket,
    GraphEdge,
    GraphNode,
    to_dict,
    utcnow,
)
from mittified_monitor.core.store import JsonlStore
from s03_graph.graph import (
    HALF_LIFE_DAYS,
    LivingGraph,
    _days_between,
    group_to_canonical_map,
    migrate_nodes_to_identities,
    run_graph_stage,
)
from s03_graph.identity import attach_aliases, resolve_creators

T0 = "2026-12-06T00:00:00+00:00"


def _packet(packet_id, handle, platform, text="", at=T0, url=None):
    pkt = AssetPacket(
        packet_id=packet_id,
        source_url=url or f"https://example.invalid/{packet_id}",
        captured_at=at, creator_handle=handle, platform=platform,
        kind="post", text=text)
    return pkt


def _write_packets(base, packets):
    store = JsonlStore("packets", base=base)
    for pkt in packets:
        store.append(to_dict(pkt))


def _fixture_packets():
    """Same shapes as the live store's three merged creators, invented
    handles: one creator split across platforms by spelling."""
    return [
        _packet("p1", "Mitti Fied Fixture", "youtube"),
        _packet("p2", "Mitti Fied Fixture", "youtube"),
        _packet("p3", "@mittified_fixture", "instagram"),
        _packet("p4", "@ducky_fixture", "tiktok"),
        _packet("p5", "ducky_fixture", "x"),
        _packet("p6", "@ducky_fixture", "instagram"),
        _packet("p7", "Soomro Says Fixture", "youtube"),
        _packet("p8", "@soomrosays_fixture", "instagram"),
        # Rajab-shaped: three spellings, no handle equality, no cross-post.
        _packet("p9", "@raajab_fixture", "tiktok"),
        _packet("p10", "rajab_fixture", "x"),
        _packet("p11", "RajabFixture.pk", "facebook"),
        # A mention of the Ducky-shaped creator (mention nodes stay split).
        _packet("p12", "Some News Fixture", "news",
                text="New episode ft. Ducky Fixture"),
    ]


def _legacy_graph_with_split_nodes():
    """A graph as the pre-wiring stage wrote it: one node per raw handle."""
    graph = LivingGraph()
    for node_id, aliases in [
        ("Mitti Fied Fixture", {"youtube": "Mitti Fied Fixture"}),
        ("@mittified_fixture", {"instagram": "@mittified_fixture"}),
        ("@ducky_fixture", {"tiktok": "@ducky_fixture",
                             "instagram": "@ducky_fixture"}),
        ("ducky_fixture", {"x": "ducky_fixture"}),
        ("Soomro Says Fixture", {"youtube": "Soomro Says Fixture"}),
        ("@soomrosays_fixture", {"instagram": "@soomrosays_fixture"}),
        ("@raajab_fixture", {"tiktok": "@raajab_fixture"}),
        ("rajab_fixture", {"x": "rajab_fixture"}),
        ("RajabFixture.pk", {"facebook": "RajabFixture.pk"}),
    ]:
        node = GraphNode(node_id=node_id, canonical_name=node_id,
                         last_seen_at=T0)
        node.aliases.update(aliases)
        graph.add_node(node)
    # Mention-only nodes: no aliases, must survive migration untouched.
    for name in ("Ducky Fixture", "Rajab Fixture"):
        graph.add_node(GraphNode(node_id=name, canonical_name=name,
                                 last_seen_at=T0))
    graph.add_node(GraphNode(node_id="Fan Fixture", canonical_name="Fan Fixture",
                             last_seen_at=T0))
    # Edges off the split nodes: two parallel edges that collide after
    # the remap (weights must sum), plus a self-loop the remap creates.
    graph.edges[("@ducky_fixture", "Fan Fixture")] = GraphEdge(
        src="@ducky_fixture", dst="Fan Fixture", weight=1.0, last_bump_at=T0)
    graph.edges[("ducky_fixture", "Fan Fixture")] = GraphEdge(
        src="ducky_fixture", dst="Fan Fixture", weight=2.0, last_bump_at=T0)
    graph.edges[("Mitti Fied Fixture", "@mittified_fixture")] = GraphEdge(
        src="Mitti Fied Fixture", dst="@mittified_fixture", weight=1.0,
        last_bump_at=T0)
    graph.edges[("@mittified_fixture", "Ducky Fixture")] = GraphEdge(
        src="@mittified_fixture", dst="Ducky Fixture", weight=1.0,
        last_bump_at=T0)
    return graph


def test_migration_merges_split_nodes_and_remaps_edges():
    packets = _fixture_packets()
    identities = resolve_creators(packets)
    graph = _legacy_graph_with_split_nodes()
    attach_aliases(graph, identities)
    report = migrate_nodes_to_identities(graph, identities)

    assert report["nodes_merged"] == 9  # 6 multi-platform + 3 Rajab re-keyed
    assert report["edges_remapped"] == 3
    assert report["edges_merged"] == 1  # the two Fan Fixture edges collide
    assert report["edges_dropped"] == 1  # Mitti Fied <-> @mittified self-loop
    assert report["unresolved_nodes"] == []

    assert graph.nodes["mittifiedfixture"].aliases == {
        "youtube": "Mitti Fied Fixture", "instagram": "@mittified_fixture"}
    assert graph.nodes["duckyfixture"].aliases == {
        "tiktok": "@ducky_fixture", "instagram": "@ducky_fixture",
        "x": "ducky_fixture"}
    assert graph.nodes["soomrosaysfixture"].aliases == {
        "youtube": "Soomro Says Fixture", "instagram": "@soomrosays_fixture"}
    for gone in ("Mitti Fied Fixture", "@mittified_fixture",
                 "@ducky_fixture", "ducky_fixture",
                 "Soomro Says Fixture", "@soomrosays_fixture"):
        assert gone not in graph.nodes

    # Mention-only nodes are untouched by the migration.
    assert graph.nodes["Ducky Fixture"].aliases == {}
    assert graph.nodes["Rajab Fixture"].aliases == {}

    # Rajab-shaped spellings stay three separate identities.
    for canonical in ("raajabfixture", "rajabfixture", "rajabfixturepk"):
        assert canonical in graph.nodes
        assert graph.nodes[canonical].aliases != {}
    assert graph.nodes["raajabfixture"].aliases == {"tiktok": "@raajab_fixture"}

    # No edge references a removed node; the colliding pair summed.
    assert graph.edges[("duckyfixture", "Fan Fixture")].weight == 3.0
    assert graph.edges[("mittifiedfixture", "Ducky Fixture")].weight == 1.0
    for (src, dst) in graph.edges:
        assert src in graph.nodes and dst in graph.nodes


def test_migration_is_idempotent():
    packets = _fixture_packets()
    identities = resolve_creators(packets)
    graph = _legacy_graph_with_split_nodes()
    attach_aliases(graph, identities)
    migrate_nodes_to_identities(graph, identities)
    node_count = len(graph.nodes)
    edge_count = len(graph.edges)
    second = migrate_nodes_to_identities(graph, identities)
    assert second["nodes_merged"] == 0
    assert second["edges_remapped"] == 0
    assert len(graph.nodes) == node_count
    assert len(graph.edges) == edge_count


def test_stage_writes_canonical_nodes_and_evidence(tmp_path):
    base = str(tmp_path)
    _write_packets(base, _fixture_packets())
    report = run_graph_stage(base=base)

    assert report["identities_resolved"] == 7  # 3 merged + 3 Rajab + 1 news
    assert report["nodes_merged"] == 0  # fresh store: no raw nodes to fold
    assert report["identity_evidence"] == 3

    graph = LivingGraph.load(base=base)
    assert graph.nodes["mittifiedfixture"].aliases == {
        "youtube": "Mitti Fied Fixture", "instagram": "@mittified_fixture"}
    assert graph.nodes["duckyfixture"].aliases == {
        "tiktok": "@ducky_fixture", "instagram": "@ducky_fixture",
        "x": "ducky_fixture"}
    assert graph.nodes["soomrosaysfixture"].aliases == {
        "youtube": "Soomro Says Fixture", "instagram": "@soomrosays_fixture"}
    for gone in ("Mitti Fied Fixture", "@mittified_fixture",
                 "@ducky_fixture", "ducky_fixture",
                 "Soomro Says Fixture", "@soomrosays_fixture"):
        assert gone not in graph.nodes

    # Merge evidence is recorded on the stored graph, per identity.
    evidence = graph.identity_evidence
    assert set(evidence) == {"mittifiedfixture", "duckyfixture",
                             "soomrosaysfixture"}
    for canonical in evidence:
        assert evidence[canonical][0]["signal"] == "same_normalized_handle"

    # Rajab-shaped spellings stay split, with no merge evidence.
    assert graph.nodes["raajabfixture"].aliases == {"tiktok": "@raajab_fixture"}
    assert graph.nodes["rajabfixture"].aliases == {"x": "rajab_fixture"}
    assert graph.nodes["rajabfixturepk"].aliases == {"facebook": "RajabFixture.pk"}
    assert "raajabfixture" not in evidence
    assert "rajabfixture" not in evidence

    # Mention nodes are still mention nodes (folding is gates' job).
    assert graph.nodes["Ducky Fixture"].aliases == {}


def test_stage_migrates_previously_split_store(tmp_path):
    base = str(tmp_path)
    _legacy_graph_with_split_nodes().save(base=base)
    _write_packets(base, _fixture_packets())
    report = run_graph_stage(base=base)

    assert report["nodes_merged"] == 9
    assert report["edges_remapped"] == 3
    graph = LivingGraph.load(base=base)
    assert graph.nodes["mittifiedfixture"].aliases == {
        "youtube": "Mitti Fied Fixture", "instagram": "@mittified_fixture"}
    assert graph.nodes["duckyfixture"].aliases == {
        "tiktok": "@ducky_fixture", "instagram": "@ducky_fixture",
        "x": "ducky_fixture"}
    # The merged edge sums to 3.0, then the stage tick decays it over the
    # days since the fixture's last bump (T0) at the 30-day half-life.
    # The expected value is computed from T0 and now with the same
    # decay the stage applies — a fixed floor cannot work: the old
    # "2.9 < weight" bound expired on 2026-12-08, ~2 days after T0,
    # as the decay kept running (pre-existing failure, unrelated to
    # any feature change). The stage's tick and this check run
    # seconds apart, so a 0.0005 tolerance covers the clock skew.
    merged_weight = graph.edges[("duckyfixture", "Fan Fixture")].weight
    days = _days_between(T0, utcnow())
    expected = round(3.0 * (0.5 ** (days / HALF_LIFE_DAYS)), 4)
    assert abs(merged_weight - expected) < 0.0005
    # A second run changes nothing: migration is a no-op once merged.
    second = run_graph_stage(base=base)
    assert second["nodes_merged"] == 0
    assert second["nodes"] == report["nodes"]
    assert LivingGraph.load(base=base).nodes["mittifiedfixture"].aliases == {
        "youtube": "Mitti Fied Fixture", "instagram": "@mittified_fixture"}


def test_evidence_persists_across_save_load(tmp_path):
    graph = LivingGraph()
    graph.identity_evidence = {
        "duckyfixture": [{"signal": "same_normalized_handle",
                          "detail": "normalized handle 'duckyfixture'"}],
    }
    graph.save(base=str(tmp_path))
    loaded = LivingGraph.load(base=str(tmp_path))
    assert loaded.identity_evidence == graph.identity_evidence


def test_group_to_canonical_map_covers_every_alias():
    identities = resolve_creators(_fixture_packets())
    mapping = group_to_canonical_map(identities)
    assert mapping[("youtube", "mittifiedfixture")] == "mittifiedfixture"
    assert mapping[("instagram", "mittifiedfixture")] == "mittifiedfixture"
    assert mapping[("x", "duckyfixture")] == "duckyfixture"
    assert mapping[("tiktok", "raajabfixture")] == "raajabfixture"
    assert mapping[("x", "rajabfixture")] == "rajabfixture"
    assert mapping[("facebook", "rajabfixturepk")] == "rajabfixturepk"
