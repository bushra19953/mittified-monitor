"""Tests for run_gates_stage (Stage 3 pipeline entry point).

Runs against throwaway tmp dirs only — fixtures from tests.helpers,
no network, no real handles, no real data.
"""

import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.clustering import collapse_duplicates
from s07_gates.gates import _collapse_duplicates_memoized, run_gates_stage
from tests.helpers import pkt


def _seed_packets(base: str, packets: list[AssetPacket]) -> None:
    store = JsonlStore("packets", base)
    for p in packets:
        store.append(to_dict(p))


def _read(base: str, name: str) -> list[dict]:
    return JsonlStore(name, base).read_all()


def _multi_packet_cluster() -> list[AssetPacket]:
    """Two packets, shared entity, two platforms -> passes every gate."""
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta",
            ["CreatorAlpha", "CreatorBeta"])
    b = pkt("p2", "CreatorBeta replies to CreatorAlpha",
            ["CreatorAlpha", "CreatorBeta"],
            at="2026-12-01T20:00:00+00:00",
            platform="instagram", handle="CreatorBeta")
    return [a, b]


def test_admitted_cluster_writes_new_lead(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["quarantined"] == 0
    assert result["blocked_reasons"] == {}
    assert result["leads_written"] == 1

    leads = _read(base, "leads")
    assert len(leads) == 1
    lead = leads[0]
    assert lead["lead_id"] == "lead-cluster-001"
    assert lead["status"] == "new"
    assert lead["blocked_reason"] == ""
    assert lead["title"] == "CreatorAlpha responds to CreatorBeta"
    assert lead["entities"] == ["creatoralpha", "creatorbeta"]
    assert lead["platforms"] == ["instagram", "youtube"]
    assert lead["earliest_receipt_at"] == "2026-12-01T10:00:00+00:00"
    assert lead["earliest_receipt_url"] == "https://example.test/watch/p1"
    assert lead["created_at"]


def test_single_clip_cluster_is_quarantined_with_reason(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, [pkt("p1", "CreatorAlpha solo vlog",
                             ["CreatorAlpha"])])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 0
    assert result["quarantined"] == 1
    assert result["blocked_reasons"] == {
        "isolated_single_clip_no_spillover": 1}

    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["status"] == "quarantined"
    assert leads[0]["blocked_reason"] == "isolated_single_clip_no_spillover"


def test_no_receipt_cluster_quarantined_by_quarantine_gate(tmp_path):
    base = str(tmp_path)
    # count_snapshot with no URL and no screenshot: no primary receipt,
    # so the quarantine gate (first in registry order) fires.
    p = pkt("p1", "CreatorAlpha count snapshot", ["CreatorAlpha"],
            kind="count_snapshot")
    p.source_url = ""
    q = pkt("p2", "CreatorBeta count snapshot", ["CreatorAlpha", "CreatorBeta"],
            kind="count_snapshot", at="2026-12-01T12:00:00+00:00",
            platform="instagram", handle="CreatorBeta")
    q.source_url = ""
    _seed_packets(base, [p, q])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["quarantined"] == 1
    assert result["blocked_reasons"] == {"no_primary_receipt_quarantine": 1}
    leads = _read(base, "leads")
    assert leads[0]["status"] == "quarantined"
    assert leads[0]["blocked_reason"] == "no_primary_receipt_quarantine"


def test_audit_rows_record_per_gate_verdicts(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    _seed_packets(base, [pkt("p3", "CreatorGamma solo", ["CreatorGamma"],
                             at="2026-12-02T10:00:00+00:00",
                             handle="CreatorGamma")])
    result = run_gates_stage(base)
    assert result["clusters"] == 2

    rows = _read(base, "gated_stories")
    assert len(rows) == 2
    by_cluster = {r["cluster_id"]: r for r in rows}
    admitted_row = by_cluster["cluster-001"]
    assert admitted_row["passed"] is True
    assert admitted_row["blocked_reason"] == ""
    assert admitted_row["lead_id"] == "lead-cluster-001"
    assert set(admitted_row["gate_verdicts"]) == {
        "quarantine_gate", "khabri_gap_gate", "corroboration_gate",
        "single_clip_gate"}
    assert all(v["passed"] for v in admitted_row["gate_verdicts"].values())

    refused_row = by_cluster["cluster-002"]
    assert refused_row["passed"] is False
    assert refused_row["verdict_gate"] == "single_clip_gate"
    assert refused_row["blocked_reason"] == "isolated_single_clip_no_spillover"
    assert refused_row["gate_verdicts"]["single_clip_gate"]["passed"] is False
    assert refused_row["gate_verdicts"]["quarantine_gate"]["passed"] is True


def test_rerun_does_not_duplicate_leads_or_audit_rows(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    first = run_gates_stage(base)
    second = run_gates_stage(base)

    assert first["leads_written"] == 1
    assert second["leads_written"] == 0
    assert second["gated_stories_written"] == 0
    assert first["clusters_written"] == 1
    assert second["clusters_written"] == 0
    # Evaluation still runs on the re-run; only the writes are deduped.
    assert second["clusters"] == 1
    assert second["admitted"] == 1
    assert len(_read(base, "leads")) == 1
    assert len(_read(base, "gated_stories")) == 1
    assert len(_read(base, "clusters")) == 1


def test_empty_packets_returns_zeros_and_writes_nothing(tmp_path):
    base = str(tmp_path)
    result = run_gates_stage(base)
    assert result == {
        "clusters": 0, "admitted": 0, "quarantined": 0,
        "blocked_reasons": {}, "leads_written": 0,
        "gated_stories_written": 0, "clusters_written": 0,
        "duplicates_collapsed": 0,
        "clusters_merged": 0, "rebuilt": False,
        "packets_with_entities": 0, "packets_enriched_rows": 0,
        "probation_candidates": 0, "probation_candidate_clusters": [],
        "creator_identities": 0, "mention_nodes_folded": 0,
        "known_creators": 0}
    assert not os.path.exists(os.path.join(base, "leads.jsonl"))
    assert not os.path.exists(os.path.join(base, "gated_stories.jsonl"))
    assert not os.path.exists(os.path.join(base, "clusters.jsonl"))


def test_every_refusal_names_blocked_reason(tmp_path):
    """No path admits or refuses silently: every quarantined lead and
    every audit row carries a named blocked_reason."""
    base = str(tmp_path)
    _seed_packets(base, [pkt("p1", "CreatorAlpha solo", ["CreatorAlpha"]),
                         pkt("p2", "CreatorBeta solo", ["CreatorBeta"],
                             handle="CreatorBeta")])
    result = run_gates_stage(base)
    assert result["quarantined"] == 2
    for lead in _read(base, "leads"):
        assert lead["status"] == "quarantined"
        assert lead["blocked_reason"]
    for row in _read(base, "gated_stories"):
        assert row["blocked_reason"]
        assert row["verdict_gate"] in row["gate_verdicts"]

# ---------------------------------------------------------------------------
# FIX 6 (task 63, store-wide dedupe + rebuild)
# ---------------------------------------------------------------------------

def _tpe_shape_packets() -> list[AssetPacket]:
    """Three identical-text re-uploads whose published dates span 9 days
    (the live TPE triple's shape): the clustering fallback cannot merge
    the far-apart one, so only the store-wide dedupe folds all three
    into one lead. Same capture time, so the origin is the smallest
    packet_id by tie-break."""
    text = ("How the Establishment destroyed Pakistan - Pervez Musharraf "
            "- Episode 3 #TPE")
    return [
        pkt("p1", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts", handle="The Pakistan Experience",
            metrics={"published": "2026-11-09T21:55:00+00:00"}),
        pkt("p2", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts", handle="The Pakistan Experience",
            metrics={"published": "2026-11-01T12:42:25+00:00"}),
        pkt("p3", text, [], at="2026-12-06T01:48:02+00:00",
            kind="podcast", platform="podcasts", handle="The Pakistan Experience",
            metrics={"published": "2026-10-31T11:13:00+00:00"}),
    ]


def test_store_wide_dedupe_collapses_identical_reuploads(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _tpe_shape_packets())
    result = run_gates_stage(base)

    # Three re-uploads -> one origin, one lead, both dups recorded.
    assert result["duplicates_collapsed"] == 2
    assert result["clusters_merged"] == 1
    assert result["clusters"] == 1
    assert result["quarantined"] == 1  # one kept clip, no spillover
    assert result["blocked_reasons"] == {
        "isolated_single_clip_no_spillover": 1}

    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["lead_id"] == "lead-cluster-001"
    assert leads[0]["status"] == "quarantined"

    rows = _read(base, "gated_stories")
    assert len(rows) == 1
    assert rows[0]["packet_ids"] == ["p1"]  # origin only
    assert rows[0]["duplicate_of"] == {"p2": "p1", "p3": "p1"}
    assert rows[0]["dropped_packet_ids"] == ["p2", "p3"]


def test_duplicate_reupload_recorded_on_admitted_cluster(tmp_path):
    base = str(tmp_path)
    packets = _multi_packet_cluster()
    # Exact re-upload of p1: same text, new id, same entities.
    packets.append(pkt("p3", "CreatorAlpha responds to CreatorBeta",
                      ["CreatorAlpha", "CreatorBeta"],
                      at="2026-12-01T10:00:00+00:00"))
    _seed_packets(base, packets)
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["duplicates_collapsed"] == 1
    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["status"] == "new"
    rows = _read(base, "gated_stories")
    assert rows[0]["packet_ids"] == ["p1", "p2"]
    assert rows[0]["duplicate_of"] == {"p3": "p1"}
    assert rows[0]["dropped_packet_ids"] == ["p3"]


def test_memoized_dedupe_matches_collapse_duplicates():
    """The stage's fast dedupe must apply the identical greedy rule as
    clustering.collapse_duplicates: same origins, same duplicate map,
    same dropped order — including empty-text and threshold-edge cases."""
    cases = [
        [],  # empty
        [pkt("a", "", [])],
        [pkt("a", "CreatorAlpha solo vlog", ["CreatorAlpha"]),
         pkt("b", "CreatorAlpha solo vlog", ["CreatorAlpha"])],
        _tpe_shape_packets(),
        [pkt("a", "CreatorAlpha responds to CreatorBeta",
             ["CreatorAlpha", "CreatorBeta"]),
         pkt("b", "CreatorBeta replies to CreatorAlpha",
             ["CreatorAlpha", "CreatorBeta"],
             at="2026-12-01T20:00:00+00:00", platform="instagram",
             handle="CreatorBeta"),
         pkt("c", "CreatorAlpha responds to CreatorBeta",
             ["CreatorAlpha", "CreatorBeta"])],
    ]
    for packets in cases:
        want = collapse_duplicates(packets)
        got = _collapse_duplicates_memoized(packets)
        assert got.origin_packet_id == want.origin_packet_id
        assert got.duplicate_of == want.duplicate_of
        assert got.dropped_packet_ids == want.dropped_packet_ids


def test_rebuild_drops_stale_leads(tmp_path):
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    run_gates_stage(base)

    # Simulate stale rows from an earlier run: a lead + audit row for a
    # cluster that no longer exists in the current store.
    JsonlStore("leads", base).append(
        {"lead_id": "lead-cluster-999", "title": "stale", "status": "new"})
    JsonlStore("gated_stories", base).append(
        {"cluster_id": "cluster-999", "packet_ids": ["ghost"],
         "lead_id": "lead-cluster-999"})
    JsonlStore("clusters", base).append(
        {"cluster_id": "cluster-999", "lead_id": "lead-cluster-999",
         "packet_ids": ["ghost"]})
    assert len(_read(base, "leads")) == 2

    # Routine re-run: idempotent append, stale rows linger.
    plain = run_gates_stage(base)
    assert plain["rebuilt"] is False
    assert plain["leads_written"] == 0
    assert len(_read(base, "leads")) == 2
    assert len(_read(base, "clusters")) == 2

    # Rebuild: fresh files from the current store, stale rows gone.
    rebuilt = run_gates_stage(base, rebuild=True)
    assert rebuilt["rebuilt"] is True
    assert rebuilt["leads_written"] == 1
    assert rebuilt["gated_stories_written"] == 1
    assert rebuilt["clusters_written"] == 1
    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["lead_id"] == "lead-cluster-001"
    rows = _read(base, "gated_stories")
    assert len(rows) == 1
    assert rows[0]["cluster_id"] == "cluster-001"
    cluster_rows = _read(base, "clusters")
    assert len(cluster_rows) == 1
    assert cluster_rows[0] == {
        "cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
        "packet_ids": ["p1", "p2"]}


def test_clusters_jsonl_is_lead_packet_join(tmp_path):
    """clusters.jsonl: exactly one row per cluster, exactly the fixed
    schema {"cluster_id", "lead_id", "packet_ids"} — the join the
    scoring stage reads to attach packets to a lead."""
    base = str(tmp_path)
    _seed_packets(base, _multi_packet_cluster())
    _seed_packets(base, [pkt("p3", "CreatorGamma solo", ["CreatorGamma"],
                             at="2026-12-02T10:00:00+00:00",
                             handle="CreatorGamma")])
    result = run_gates_stage(base)
    assert result["clusters"] == 2
    assert result["clusters_written"] == 2

    rows = _read(base, "clusters")
    assert len(rows) == 2
    assert all(set(r) == {"cluster_id", "lead_id", "packet_ids"}
               for r in rows)
    by_cluster = {r["cluster_id"]: r for r in rows}
    assert by_cluster["cluster-001"] == {
        "cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
        "packet_ids": ["p1", "p2"]}
    assert by_cluster["cluster-002"] == {
        "cluster_id": "cluster-002", "lead_id": "lead-cluster-002",
        "packet_ids": ["p3"]}
    # Every lead has exactly one cluster row, joined by lead_id.
    lead_ids = {lead["lead_id"] for lead in _read(base, "leads")}
    assert {r["lead_id"] for r in rows} == lead_ids


def test_news_group_shape_produces_one_lead(tmp_path):
    """FWICE shape, fictionalized: two news outlets, different texts,
    same story (shared content tokens + title overlap + same-day
    publish) -> exactly one lead row."""
    base = str(tmp_path)
    a = pkt("n1", "CineBoard seeks blanket ban on Riverdale shows on "
                  "StreamHub amid Starfall row",
            [], platform="news", kind="post", handle="Harbor Press",
            metrics={"published": "2026-12-03T06:41:12+00:00"})
    b = pkt("n2", "Film body urges ministry to ban Riverdale shows on "
                  "StreamHub amid Starfall row",
            [], at="2026-12-03T08:00:00+00:00",
            platform="news", kind="post", handle="North Desk",
            metrics={"published": "2026-12-03T03:15:31+00:00"})
    _seed_packets(base, [a, b])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["duplicates_collapsed"] == 0
    leads = _read(base, "leads")
    assert len(leads) == 1
    assert leads[0]["status"] == "new"
    assert leads[0]["platforms"] == ["news"]
    cluster_rows = _read(base, "clusters")
    assert cluster_rows == [{
        "cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
        "packet_ids": ["n1", "n2"]}]


# ---------------------------------------------------------------------------
# Entity-graph wiring (second-brain decision, 2026-12-06)
# ---------------------------------------------------------------------------

def _seed_enriched(base: str, rows: list[dict]) -> None:
    """Write packets_enriched.jsonl rows directly (as the graph stage
    would): {"packet_id", "metrics": {"entities": [...]}}."""
    store = JsonlStore("packets_enriched", base)
    for row in rows:
        store.append(row)


def _seed_graph_snapshot(base: str, node_ids: list[str]) -> None:
    JsonlStore("graph_state", base).append({
        "type": "snapshot",
        "at": "2026-12-06T00:00:00+00:00",
        "nodes": [{"node_id": nid, "canonical_name": nid,
                   "last_seen_at": "2026-12-06T00:00:00+00:00"}
                  for nid in node_ids],
        "edges": [],
    })


def test_stored_enriched_entities_cluster_at_min_two(tmp_path):
    """Entities attached ONLY via packets_enriched.jsonl (the packets
    themselves carry none) still cluster — and only when >= 2 are
    shared: the stage reads the enriched store."""
    base = str(tmp_path)
    a = pkt("p1", "CreatorAlpha responds to CreatorBeta", [])
    b = pkt("p2", "CreatorBeta replies to CreatorAlpha", [],
            at="2026-12-01T20:00:00+00:00", platform="instagram",
            handle="CreatorBeta")
    _seed_packets(base, [a, b])
    _seed_enriched(base, [
        {"packet_id": "p1", "metrics": {"entities": ["creatoralpha", "creatorbeta"]}},
        {"packet_id": "p2", "metrics": {"entities": ["creatoralpha", "creatorbeta"]}},
    ])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["packets_enriched_rows"] == 2
    assert result["packets_with_entities"] == 2
    leads = _read(base, "leads")
    assert leads[0]["entities"] == ["creatoralpha", "creatorbeta"]


def test_one_shared_entity_does_not_cluster_at_min_two(tmp_path):
    """Two packets sharing exactly ONE entity stay split at
    min_shared_entities=2 — even with near-identical text, which the
    old fallback would have merged (entities present => no fallback).
    The texts share 5 content tokens (overlap 0.26, above the 0.25
    fallback bar) but no shared bigram/trigram in the same order, so
    the entity backfill mines nothing that would rescue the merge —
    and the overlap stays below the 0.6 dedupe bar, so the store-wide
    dedupe cannot fold them either."""
    base = str(tmp_path)
    a = pkt("p1", "sunset river market festival lights music dance "
                  "crowd evening harbor garden bridge", [])
    b = pkt("p2", "sunset valley garden mountain bridge road river "
                  "evening window table chair cloud", [],
            handle="CreatorBeta")
    _seed_packets(base, [a, b])
    _seed_enriched(base, [
        {"packet_id": "p1", "metrics": {"entities": ["sharedone"]}},
        {"packet_id": "p2", "metrics": {"entities": ["sharedone"]}},
    ])
    result = run_gates_stage(base)

    assert result["clusters"] == 2
    assert result["admitted"] == 0
    assert result["quarantined"] == 2


def _reversed_word_pair(pid_a: str, pid_b: str, handle: str) -> list[AssetPacket]:
    """Two news packets (outlets emit no handle entity) whose texts
    share 5 content tokens (overlap 0.26, above the 0.25 fallback bar)
    but no shared bigram/trigram in the same order, so the entity
    backfill mines nothing and the pair can only merge via the text
    fallback — and the overlap stays below the 0.6 dedupe bar, so the
    store-wide dedupe cannot fold them either."""
    return [
        pkt(pid_a, "sunset river market festival lights music dance "
                   "crowd evening harbor garden bridge", [],
            platform="news", kind="post", handle=handle),
        pkt(pid_b, "sunset valley garden mountain bridge road river "
                   "evening window table chair cloud", [],
            platform="news", kind="post", handle=handle),
    ]


def test_unknown_creator_clusters_via_fallback_and_is_probation_candidate(tmp_path):
    """Brand-new unknown creator (entity-less, outlet absent from the
    graph snapshot) still clusters via the text fallback and is
    flagged probation_candidate in the audit row and the result."""
    base = str(tmp_path)
    _seed_packets(base, _reversed_word_pair("n1", "n2", "BrandNewPress"))
    _seed_graph_snapshot(base, ["Daily Chronicle"])
    result = run_gates_stage(base)

    assert result["clusters"] == 1
    assert result["admitted"] == 1
    assert result["probation_candidates"] == 1
    assert result["probation_candidate_clusters"] == ["cluster-001"]
    rows = _read(base, "gated_stories")
    assert rows[0]["probation_candidate"] is True
    # Canonical creator id, not the raw handle: probation operates on
    # resolved identities (identity wiring, 2026-12-06).
    assert rows[0]["probation_creators"] == ["brandnewpress"]


def test_known_creator_entity_less_pair_stays_split(tmp_path):
    """Same pair, but the outlet IS in the graph snapshot: the fallback
    must not fire for a known creator, so the packets stay singletons
    and nothing is flagged as a probation candidate."""
    base = str(tmp_path)
    _seed_packets(base, _reversed_word_pair("n1", "n2", "Daily Chronicle"))
    _seed_graph_snapshot(base, ["Daily Chronicle"])
    result = run_gates_stage(base)

    assert result["clusters"] == 2
    assert result["probation_candidates"] == 0
    assert result["probation_candidate_clusters"] == []
    rows = _read(base, "gated_stories")
    assert all(row["probation_candidate"] is False for row in rows)
