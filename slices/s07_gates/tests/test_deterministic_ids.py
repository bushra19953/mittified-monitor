"""Deterministic cluster/lead ids (second-brain decision, 2026-12-06).

A cluster id is ``cluster-<sha256 hex>`` over its earliest primary URL
(see s07_gates.clustering.deterministic_cluster_id). These tests prove
the contract the scoring UPSERT depends on:

- determinism: the same story gets the same id across two independent
  runs, and input order / story growth never renames it;
- non-collision: distinct stories get distinct ids.

Runs against throwaway tmp dirs / fixtures only — no network, no real
handles, no real data.
"""

import hashlib

from mittified_monitor.core.models import AssetPacket, Cluster, to_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.clustering import (
    cluster_packets,
    collapse_duplicates,
    deterministic_cluster_id,
)
from s07_gates.gates import _merge_duplicate_clusters, run_gates_stage
from tests.helpers import pkt


def _ids_by_packet(clusters: list[Cluster]) -> dict[str, str]:
    """packet_id -> cluster_id, for comparing runs regardless of order."""
    out = {}
    for cluster in clusters:
        for pid in cluster.packet_ids:
            out[pid] = cluster.cluster_id
    return out


def _story_pair() -> list[AssetPacket]:
    """Two clips, shared entities, two platforms — one story."""
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta",
            ["CreatorAlpha", "CreatorBeta"], kind="clip")
    b = pkt("p2", "CreatorBeta replies to CreatorAlpha",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-01T20:00:00+00:00",
            platform="instagram", handle="CreatorBeta", kind="clip")
    return [a, b]


def test_same_input_same_id_across_two_runs():
    """Same packets, clustered twice in independent calls -> same ids."""
    first = cluster_packets(_story_pair())
    second = cluster_packets(_story_pair())
    assert len(first) == len(second) == 1
    assert first[0].cluster_id == second[0].cluster_id
    assert first[0].cluster_id.startswith("cluster-")


def test_shuffled_input_same_ids():
    """Input order must not rename a story: permutation-invariant ids."""
    packets = _story_pair() + [
        pkt("p3", "CreatorGamma solo vlog", ["CreatorGamma"],
            at="2026-12-02T10:00:00+00:00", handle="CreatorGamma",
            kind="clip"),
    ]
    forward = _ids_by_packet(cluster_packets(packets))
    backward = _ids_by_packet(cluster_packets(list(reversed(packets))))
    assert forward == backward
    assert len(set(forward.values())) == 2


def test_distinct_stories_distinct_ids():
    """Non-collision: every cluster in a mixed run gets a unique id."""
    packets = _story_pair() + [
        pkt("p3", "CreatorGamma solo vlog", ["CreatorGamma"],
            at="2026-12-02T10:00:00+00:00", handle="CreatorGamma",
            kind="clip"),
        pkt("p4", "CreatorDelta cooking stream", ["CreatorDelta"],
            at="2026-12-02T11:00:00+00:00", handle="CreatorDelta",
            kind="clip"),
    ]
    clusters = cluster_packets(packets)
    ids = [c.cluster_id for c in clusters]
    assert len(ids) == len(set(ids)) == 3


def test_growing_story_keeps_id():
    """A later receipt joining the story must not rename it: the id
    derives from the earliest packet, never from the member set."""
    base_id = cluster_packets(_story_pair())[0].cluster_id
    grown = _story_pair() + [
        pkt("p3", "CreatorAlpha responds to CreatorBeta again",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-02T10:00:00+00:00", kind="clip"),
    ]
    clusters = cluster_packets(grown)
    assert len(clusters) == 1
    assert clusters[0].cluster_id == base_id


def test_same_earliest_url_same_id_despite_different_members():
    """Two observations of one story that share the origin packet but
    differ in later members are the same story: identical ids."""
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta",
            ["CreatorAlpha", "CreatorBeta"], kind="clip")
    b = pkt("p2", "CreatorBeta replies to CreatorAlpha",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-01T20:00:00+00:00", platform="instagram",
            handle="CreatorBeta", kind="clip")
    c = pkt("p3", "CreatorGamma reacts to CreatorAlpha",
            ["CreatorAlpha", "CreatorGamma"],
            at="2026-12-01T21:00:00+00:00", platform="x",
            handle="CreatorGamma", kind="clip")
    assert deterministic_cluster_id([a, b]) == deterministic_cluster_id([a, c])


def test_id_is_sha256_of_earliest_url():
    """The scheme, stated plainly: sha256 of the earliest packet's
    source_url, first 16 hex chars, under the cluster- prefix."""
    packets = _story_pair()
    want = "cluster-" + hashlib.sha256(
        b"https://example.test/watch/p1").hexdigest()[:16]
    assert deterministic_cluster_id(packets) == want
    assert cluster_packets(packets)[0].cluster_id == want


def test_empty_source_url_falls_back_to_packet_id():
    """An earliest packet with no URL still gets a stable, distinct id
    from its packet_id — never an empty key, never a shared id."""
    a = pkt("p1", "CreatorAlpha count snapshot", ["CreatorAlpha"],
            kind="count_snapshot")
    a.source_url = ""
    b = pkt("p2", "CreatorBeta count snapshot", ["CreatorBeta"],
            kind="count_snapshot")
    b.source_url = ""
    assert deterministic_cluster_id([a]) == (
        "cluster-" + hashlib.sha256(b"p1").hexdigest()[:16])
    assert deterministic_cluster_id([a]) != deterministic_cluster_id([b])
    assert deterministic_cluster_id([a]) == deterministic_cluster_id([a])


def test_empty_member_list_is_deterministic():
    assert deterministic_cluster_id([]) == deterministic_cluster_id([])


def test_dedupe_merge_rekeys_to_content_id():
    """A dedupe-merged cluster's id must equal the id clustering would
    assign the merged set directly — not the smallest pre-merge id.
    TPE shape: three identical re-uploads; only the origin survives,
    so the merged id is the origin packet's id."""
    text = ("How the Establishment destroyed Pakistan - Pervez Musharraf "
            "- Episode 3 #TPE")
    packets = [
        pkt("p1", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts",
            handle="The Pakistan Experience",
            metrics={"published": "2026-11-09T21:55:00+00:00"}),
        pkt("p2", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts",
            handle="The Pakistan Experience",
            metrics={"published": "2026-11-01T12:42:25+00:00"}),
        pkt("p3", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts",
            handle="The Pakistan Experience",
            metrics={"published": "2026-10-31T11:13:00+00:00"}),
    ]
    clusters = cluster_packets(packets)
    dedupe = collapse_duplicates(packets)
    merged, _ = _merge_duplicate_clusters(
        clusters, dedupe.duplicate_of, packets)
    assert len(merged) == 1
    assert merged[0].packet_ids == ["p1"]
    # The id of the merged set, computed directly from its members.
    assert merged[0].cluster_id == deterministic_cluster_id([packets[0]])
    # ... and the same id clustering the surviving set alone assigns.
    assert merged[0].cluster_id == cluster_packets([packets[0]])[0].cluster_id


def test_stage_ids_stable_across_two_independent_runs(tmp_path):
    """Two independent stage runs over identical stores write identical
    cluster ids and lead ids — the rebuild-shift is gone."""
    def _run(base: str) -> tuple[set[str], set[str]]:
        store = JsonlStore("packets", base)
        for p in _story_pair():
            store.append(to_dict(p))
        run_gates_stage(base)
        clusters = JsonlStore("clusters", base).read_all()
        leads = JsonlStore("leads", base).read_all()
        return (
            {r["cluster_id"] for r in clusters},
            {r["lead_id"] for r in leads},
        )

    first = _run(str(tmp_path / "a"))
    second = _run(str(tmp_path / "b"))
    assert first == second
    assert len(first[0]) == 1
    cluster_id = next(iter(first[0]))
    assert next(iter(first[1])) == f"lead-{cluster_id}"


def test_stage_id_survives_growth_and_reordering(tmp_path):
    """Stage level: shuffle the packets and add a later receipt to the
    story — the original lead keeps its id and no second lead row for
    the same story appears."""
    base = str(tmp_path)
    store = JsonlStore("packets", base)
    for p in _story_pair():
        store.append(to_dict(p))
    run_gates_stage(base)
    leads = JsonlStore("leads", base).read_all()
    assert len(leads) == 1
    original_lead_id = leads[0]["lead_id"]

    # Rebuild the packet store shuffled, with a later receipt added.
    packets = list(reversed(_story_pair())) + [
        pkt("p3", "CreatorAlpha responds to CreatorBeta again",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-02T10:00:00+00:00", kind="clip"),
    ]
    import os
    os.remove(store.path)
    store = JsonlStore("packets", base)
    for p in packets:
        store.append(to_dict(p))
    result = run_gates_stage(base, rebuild=True)
    assert result["clusters"] == 1
    leads = JsonlStore("leads", base).read_all()
    assert len(leads) == 1
    assert leads[0]["lead_id"] == original_lead_id
