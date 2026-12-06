"""Tests: run_scoring_stage (pipeline stage 4).

Fixture-only: fictional leads/packets/clusters in a tmp data dir. No
network, no real handles, no real personal data.
"""

import json
import os

from mittified_monitor.core.models import Cluster, Lead, to_dict
from mittified_monitor.core.store import JsonlStore

from s02_sweep.fallback import BookmarkQueue
from s08_scoring.scoring import EarlySignals, run_scoring_stage
from tests.helpers import clip, packet, reel, rumor_post


def _seed(base, leads, packets, clusters=()):
    for p in packets:
        JsonlStore("packets", base=base).append(to_dict(p))
    for c in clusters:
        JsonlStore("clusters", base=base).append(to_dict(c))
    for lead in leads:
        JsonlStore("leads", base=base).append(to_dict(lead))


def _latest_leads(base):
    latest = {}
    for row in JsonlStore("leads", base=base).read_all():
        latest[row["lead_id"]] = row
    return latest


def _read_batch_files(result):
    out = []
    for path in result["gemini_batch_files"]:
        with open(path, encoding="utf-8") as f:
            out.append(f.read())
    return out


def test_scores_leads_via_cluster_linkage_and_upserts_row(tmp_path):
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
        rumor_post("r1"),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "c2", "r1"])]
    leads = [Lead(lead_id="lead-1", title="Fictional story", entities=["creator_alpha"])]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["leads_skipped_quarantined"] == 0
    # receipts 2 / rumors 1 -> snr 2.0, + 0.5 correlation (YouTube + X
    # surfaces, FIX 3 wiring) -> score 2.5
    assert result["avg_score"] == 2.5
    latest = _latest_leads(base)
    assert latest["lead-1"]["score"] == 2.5
    assert latest["lead-1"]["signal_to_noise"] == 2.0
    # FIX 6 upsert: the scored row REPLACES the original — still 1 row.
    assert len(JsonlStore("leads", base=base).read_all()) == 1


def test_skips_quarantined_and_blocked_leads(tmp_path):
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1")]
    clusters = [
        Cluster(cluster_id="lead-ok", packet_ids=["c1"]),
        Cluster(cluster_id="lead-q", packet_ids=["c1"]),
        Cluster(cluster_id="lead-b", packet_ids=["c1"]),
    ]
    leads = [
        Lead(lead_id="lead-ok", title="ok"),
        Lead(lead_id="lead-q", title="q", status="quarantined",
             blocked_reason="no_primary_receipt_quarantine"),
        Lead(lead_id="lead-b", title="b",
             blocked_reason="khabri_already_published_no_gap"),
    ]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["leads_skipped_quarantined"] == 2
    latest = _latest_leads(base)
    # skipped leads were NOT rescored: still only their original rows,
    # and the scored lead was upserted in place — 3 rows total, not 4.
    assert latest["lead-q"]["score"] == 0.0
    assert latest["lead-b"]["score"] == 0.0
    assert len(JsonlStore("leads", base=base).read_all()) == 3


def test_latest_row_per_lead_wins(tmp_path):
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1"])]
    leads = [
        Lead(lead_id="lead-1", title="old title", score=9.9),
        Lead(lead_id="lead-1", title="new title", score=0.0),
    ]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)
    assert result["leads_scored"] == 1
    latest = _latest_leads(base)
    assert latest["lead-1"]["title"] == "new title"
    assert latest["lead-1"]["score"] == 1.0  # rescored from packets, not 9.9


def test_low_snr_and_missing_evidence_land_in_gemini_batch(tmp_path):
    base = str(tmp_path)
    # Rumor-only lead: snr 0, missing every receipt type.
    packets = [rumor_post("r1"), rumor_post("r2")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["r1", "r2"])]
    leads = [Lead(lead_id="lead-1", title="Rumor-only story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["needs_human_reading"] == 1
    assert result["gemini_batch_items"] == 1
    assert result["gemini_batches"] == 1
    assert len(result["gemini_batch_files"]) == 2  # .json + .md
    for path in result["gemini_batch_files"]:
        assert os.path.exists(path)
        assert "gemini_batches" in path
    texts = _read_batch_files(result)
    assert any("WHY THIS NEEDS HUMAN READING" in t for t in texts)
    assert any("missing" in t.lower() for t in texts)
    # The export is a reading request, not a result: no fabricated output.
    assert not any("Gemini found" in t or "Gemini says" in t for t in texts)


def test_strong_lead_with_full_evidence_needs_no_reading(tmp_path):
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        packet("n1", platform="news", kind="post",
               url="https://example.invalid/n1",
               metrics={"evidence": "screenshot"}),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "n1"])]
    leads = [Lead(lead_id="lead-1", title="Well-evidenced story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["needs_human_reading"] == 0
    assert result["gemini_batch_items"] == 0
    assert result["gemini_batches"] == 0
    assert result["gemini_batch_files"] == []


def test_batch_capped_at_five_items_per_file(tmp_path):
    base = str(tmp_path)
    packets, clusters, leads = [], [], []
    for i in range(7):
        packets.append(rumor_post(f"r{i}"))
        clusters.append(Cluster(cluster_id=f"lead-{i}", packet_ids=[f"r{i}"]))
        leads.append(Lead(lead_id=f"lead-{i}", title=f"Rumor story {i}"))
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["needs_human_reading"] == 7
    assert result["gemini_batch_items"] == 7
    assert result["gemini_batches"] == 2  # 5 + 2
    md_files = [p for p in result["gemini_batch_files"] if p.endswith(".md")]
    assert len(md_files) == 2
    first = open(md_files[0], encoding="utf-8").read()
    assert first.count("## ") == 5  # at most 5 items in one batch file


def test_entity_fallback_links_packets_without_a_cluster(tmp_path):
    base = str(tmp_path)
    packets = [
        packet("c1", kind="clip", url="https://example.invalid/c1",
               metrics={"entities": ["CreatorAlpha"]}),
        rumor_post("r1"),
    ]
    leads = [Lead(lead_id="lead-1", title="Story", entities=["creatoralpha"])]
    _seed(base, leads, packets)  # no clusters.jsonl at all

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    # Only the entity-matching clip is attached (the bare rumor is not).
    latest = _latest_leads(base)
    assert latest["lead-1"]["score"] == 1.0
    assert latest["lead-1"]["signal_to_noise"] == 1.0


def test_lead_with_no_packets_is_scored_zero_and_flagged(tmp_path):
    base = str(tmp_path)
    leads = [Lead(lead_id="lead-1", title="Orphan lead")]
    _seed(base, leads, [])

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["avg_score"] == 0.0
    assert result["leads_with_no_packets"] == 1
    assert result["needs_human_reading"] == 1
    latest = _latest_leads(base)
    assert "[MISSING_EVIDENCE] primary_video" in latest["lead-1"]["missing_evidence"]


def test_rerun_is_stable(tmp_path):
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1"), rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "r1"])]
    leads = [Lead(lead_id="lead-1", title="Story")]
    _seed(base, leads, packets, clusters)

    first = run_scoring_stage(base=base)
    second = run_scoring_stage(base=base)

    assert first["leads_scored"] == second["leads_scored"] == 1
    # snr 1.0 + 0.5 correlation (YouTube clip + X rumor = 2 surfaces,
    # FIX 3 wiring) = 1.5, stable across runs.
    assert first["avg_score"] == second["avg_score"] == 1.5
    latest = _latest_leads(base)
    assert latest["lead-1"]["score"] == 1.5
    # Missing-evidence flags are deduped across runs, not duplicated.
    flags = latest["lead-1"]["missing_evidence"]
    assert len(flags) == len(set(flags))


def test_rescore_upserts_and_collapses_preexisting_duplicates(tmp_path):
    """FIX 6: a store that already holds 2 rows for one lead collapses to 1."""
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1"), rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "r1"])]
    leads = [
        Lead(lead_id="lead-1", title="stale row", score=0.0),
        Lead(lead_id="lead-1", title="newer row", score=9.9),
    ]
    _seed(base, leads, packets, clusters)
    assert len(JsonlStore("leads", base=base).read_all()) == 2

    run_scoring_stage(base=base)

    rows = JsonlStore("leads", base=base).read_all()
    assert len(rows) == 1
    assert rows[0]["lead_id"] == "lead-1"
    assert rows[0]["title"] == "newer row"  # latest row wins, then rescored
    # snr 1.0 + 0.5 correlation (YouTube + X, FIX 3 wiring), not 9.9
    assert rows[0]["score"] == 1.5  # rescored from packets, not 9.9
    # A second run does not grow the store again.
    run_scoring_stage(base=base)
    assert len(JsonlStore("leads", base=base).read_all()) == 1


def test_deterministic_hash_lead_id_upserts_across_rescores(tmp_path):
    """Deterministic ids (second-brain decision, 2026-12-06): a lead
    whose id is lead-<sha256 of earliest primary URL> upserts exactly
    like any other lead_id — the scoring stage needs no change for the
    new id scheme, it just keys on lead_id. Two runs: one row, same
    id, same score, no growth."""
    from s07_gates.clustering import deterministic_cluster_id

    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1"), rumor_post("r1")]
    cluster_id = deterministic_cluster_id(packets)
    lead_id = f"lead-{cluster_id}"
    assert cluster_id.startswith("cluster-")
    assert len(cluster_id) == len("cluster-") + 16
    clusters = [Cluster(cluster_id=cluster_id, packet_ids=["c1", "r1"])]
    leads = [Lead(lead_id=lead_id, title="Hash-id story")]
    _seed(base, leads, packets, clusters)

    first = run_scoring_stage(base=base)
    second = run_scoring_stage(base=base)

    assert first["leads_scored"] == second["leads_scored"] == 1
    assert first["avg_score"] == second["avg_score"] == 1.5
    rows = JsonlStore("leads", base=base).read_all()
    assert len(rows) == 1
    assert rows[0]["lead_id"] == lead_id
    assert rows[0]["score"] == 1.5


def test_reel_only_lead_scores_as_receipt(tmp_path):
    """FIX 1: a lead whose packets are all reels scores receipts, not 0.0."""
    base = str(tmp_path)
    packets = [
        reel("r1", url="https://example.invalid/reel1"),
        reel("r2", url="https://example.invalid/reel2"),
        reel("r3", url="https://example.invalid/reel3"),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["r1", "r2", "r3"])]
    leads = [Lead(lead_id="lead-1", title="Reel-only story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    # receipts 3 / rumors 0 -> snr 3.0, score 3.0 (was 0.0 pre-fix)
    assert result["avg_score"] == 3.0
    latest = _latest_leads(base)
    assert latest["lead-1"]["score"] == 3.0
    assert latest["lead-1"]["signal_to_noise"] == 3.0
    assert "[MISSING_EVIDENCE] primary_video" not in latest["lead-1"]["missing_evidence"]


def test_empty_data_dir_returns_zeros(tmp_path):
    result = run_scoring_stage(base=str(tmp_path))
    assert result == {
        "leads_scored": 0,
        "leads_skipped_quarantined": 0,
        "avg_score": 0.0,
        "gemini_batch_items": 0,
        "needs_human_reading": 0,
        "leads_with_no_packets": 0,
        "gemini_batches": 0,
        "gemini_batch_files": [],
        "bookmark_items": 0,
        "bookmark_batches": 0,
        "bookmark_batch_files": [],
        "bookmarks_skipped_no_url": 0,
        # FIX 4c velocity reporting: no leads, no baseline, no bonus.
        "velocity_baseline": {
            "median_rate_per_hour": 0.0, "mad": 0.0, "leads_measured": 0,
        },
        "view_velocity_baseline": {
            "median_rate_per_hour": 0.0, "mad": 0.0, "leads_measured": 0,
        },
        "leads_with_velocity_bonus": 0,
        "velocity_undated_leads": 0,
        "spillover_boosted_leads": 0,
    }


def test_missing_evidence_flags_stamped_on_scored_lead(tmp_path):
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1"])]
    leads = [Lead(lead_id="lead-1", title="Clip only")]
    _seed(base, leads, packets, clusters)

    run_scoring_stage(base=base)

    latest = _latest_leads(base)
    flags = latest["lead-1"]["missing_evidence"]
    assert "[MISSING_EVIDENCE] screenshot" in flags
    assert "[MISSING_EVIDENCE] news_report" in flags
    assert "[MISSING_EVIDENCE] primary_video" not in flags


def _seed_cluster_rows(base, rows):
    """Seed clusters.jsonl with raw dict rows (production shape: the
    gates stage writes {"cluster_id", "lead_id", "packet_ids"})."""
    for row in rows:
        JsonlStore("clusters", base=base).append(dict(row))


def _seed_gated_rows(base, rows):
    """Seed gated_stories.jsonl audit rows (cluster_id + packet_ids +
    lead_id), the FIX 7 fallback source when clusters.jsonl is absent."""
    for row in rows:
        JsonlStore("gated_stories", base=base).append(dict(row))


# --- FIX 7: lead -> packet linkage via the cluster mapping -------------

def test_production_shape_clusters_jsonl_with_lead_id(tmp_path):
    """clusters.jsonl rows carry lead_id = lead-<cluster_id> (the gates
    stage's production shape). The lead must resolve its packets through
    that row — the pre-fix code keyed the map by cluster_id and looked
    it up by lead_id, so every production lead scored 0.0."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
        rumor_post("r1"),
    ]
    _seed_cluster_rows(base, [
        {"cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
         "packet_ids": ["c1", "c2", "r1"]},
    ])
    leads = [Lead(lead_id="lead-cluster-001", title="Fictional story",
                  entities=["creator_alpha"])]
    _seed(base, leads, packets)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["leads_with_no_packets"] == 0
    latest = _latest_leads(base)
    # snr 2.0 + 0.5 correlation (YouTube + X surfaces, FIX 3 wiring)
    assert latest["lead-cluster-001"]["score"] == 2.5
    assert latest["lead-cluster-001"]["signal_to_noise"] == 2.0


def test_cluster_row_without_lead_id_derives_it(tmp_path):
    """A clusters.jsonl row with no lead_id field still links: the lead
    id is derived as lead-<cluster_id>."""
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1")]
    _seed_cluster_rows(base, [
        {"cluster_id": "cluster-9", "packet_ids": ["c1"]},
    ])
    leads = [Lead(lead_id="lead-cluster-9", title="Story")]
    _seed(base, leads, packets)

    result = run_scoring_stage(base=base)

    assert result["leads_with_no_packets"] == 0
    assert _latest_leads(base)["lead-cluster-9"]["score"] == 1.0


def test_gated_stories_fallback_when_no_clusters_file(tmp_path):
    """No clusters.jsonl at all: the gated_stories.jsonl audit rows
    (cluster_id + packet_ids + lead_id) resolve the lead's packets.
    News-only shape mirrors a multi-outlet news cluster: 3 news posts
    with URLs are 3 corroboration receipts, snr 3.0, plus the 0.5 phase
    bonus (institutional phase, >= 2 packets — FIX 3 wiring) -> 3.5.
    (Single surface, so no correlation bonus.)"""
    base = str(tmp_path)
    packets = [
        packet(f"n{i}", platform="news", kind="post",
               url=f"https://example.invalid/n{i}")
        for i in range(3)
    ]
    _seed_gated_rows(base, [
        {"cluster_id": "cluster-042", "lead_id": "lead-cluster-042",
         "packet_ids": ["n0", "n1", "n2"], "passed": True},
    ])
    leads = [Lead(lead_id="lead-cluster-042", title="News story")]
    _seed(base, leads, packets)

    result = run_scoring_stage(base=base)

    assert result["leads_with_no_packets"] == 0
    latest = _latest_leads(base)
    assert latest["lead-cluster-042"]["signal_to_noise"] == 3.0
    assert latest["lead-cluster-042"]["score"] == 3.5


def test_clusters_jsonl_wins_over_gated_stories(tmp_path):
    """Both sources present for the same lead: clusters.jsonl wins;
    the audit row only fills leads the cluster file did not cover."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
        rumor_post("r1"),
    ]
    _seed_cluster_rows(base, [
        {"cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
         "packet_ids": ["c1"]},
    ])
    _seed_gated_rows(base, [
        {"cluster_id": "cluster-001", "lead_id": "lead-cluster-001",
         "packet_ids": ["c1", "c2", "r1"], "passed": True},
    ])
    leads = [Lead(lead_id="lead-cluster-001", title="Story")]
    _seed(base, leads, packets)

    run_scoring_stage(base=base)

    # Only the cluster file's single clip is attached (score 1.0), not
    # the audit row's three packets (which would score 2.0).
    assert _latest_leads(base)["lead-cluster-001"]["score"] == 1.0


def test_gated_stories_fills_lead_missing_from_clusters(tmp_path):
    """clusters.jsonl covers lead A; the audit row covers lead B, which
    the cluster file missed. Both leads resolve (per-lead fallback)."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
    ]
    _seed_cluster_rows(base, [
        {"cluster_id": "cluster-a", "lead_id": "lead-cluster-a",
         "packet_ids": ["c1"]},
    ])
    _seed_gated_rows(base, [
        {"cluster_id": "cluster-b", "lead_id": "lead-cluster-b",
         "packet_ids": ["c2"], "passed": True},
    ])
    leads = [
        Lead(lead_id="lead-cluster-a", title="A"),
        Lead(lead_id="lead-cluster-b", title="B"),
    ]
    _seed(base, leads, packets)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 2
    assert result["leads_with_no_packets"] == 0
    latest = _latest_leads(base)
    assert latest["lead-cluster-a"]["score"] == 1.0
    assert latest["lead-cluster-b"]["score"] == 1.0


def test_import_path_is_exactly_as_the_runner_expects():
    from s08_scoring.scoring import run_scoring_stage as imported

    assert imported is run_scoring_stage
    assert callable(imported)


def test_batch_json_is_valid_and_item_has_source_url(tmp_path):
    base = str(tmp_path)
    packets = [rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["r1"])]
    leads = [Lead(lead_id="lead-1", title="Rumor story",
                  earliest_receipt_url="https://example.invalid/r1")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    json_files = [p for p in result["gemini_batch_files"] if p.endswith(".json")]
    assert len(json_files) == 1
    with open(json_files[0], encoding="utf-8") as f:
        batch = json.load(f)
    assert batch["kind"] == "transcription"
    assert len(batch["items"]) == 1
    item = batch["items"][0]
    assert item["item_id"] == "lead-1"
    assert item["source_url"] == "https://example.invalid/r1"
    assert "WHY THIS NEEDS HUMAN READING" in item["text"]


# --- Human-side loop: open bookmarks -> Gemini Web bookmark batches ------

def _enqueue_bookmark(base, url, handle, surface, reason="login wall"):
    return BookmarkQueue(base=base).enqueue(url, handle, surface, reason)


def test_open_bookmarks_exported_as_bookmark_batch(tmp_path):
    base = str(tmp_path)
    _enqueue_bookmark(base, "https://www.example.com/reel/alpha001",
                      "creator_alpha", "instagram")
    _enqueue_bookmark(base, "https://www.example.com/post/beta002",
                      "creator_beta", "x")

    result = run_scoring_stage(base=base)

    assert result["bookmark_items"] == 2
    assert result["bookmark_batches"] == 1
    assert len(result["bookmark_batch_files"]) == 2  # .json + .md
    json_files = [p for p in result["bookmark_batch_files"]
                  if p.endswith(".json")]
    assert len(json_files) == 1
    with open(json_files[0], encoding="utf-8") as f:
        batch = json.load(f)
    assert batch["batch_id"] == "gemini-bookmark-001"
    assert batch["kind"] == "bookmark"
    assert len(batch["items"]) == 2
    by_surface = {i["surface"]: i for i in batch["items"]}
    assert by_surface["instagram"]["source_url"] == \
        "https://www.example.com/reel/alpha001"
    assert by_surface["instagram"]["handle"] == "creator_alpha"
    assert by_surface["x"]["source_url"] == \
        "https://www.example.com/post/beta002"
    assert all("WHAT TO CHECK" in i["text"] for i in batch["items"])
    md = open(result["bookmark_batch_files"][1], encoding="utf-8").read()
    assert "https://www.example.com/reel/alpha001" in md


def test_resolved_bookmarks_are_not_exported(tmp_path):
    base = str(tmp_path)
    item = _enqueue_bookmark(base, "https://www.example.com/reel/alpha001",
                             "creator_alpha", "instagram")
    BookmarkQueue(base=base).resolve(item["item_id"], note="read")

    result = run_scoring_stage(base=base)

    assert result["bookmark_items"] == 0
    assert result["bookmark_batches"] == 0
    assert result["bookmark_batch_files"] == []


def test_bookmark_batches_chunk_at_five_alongside_lead_batches(tmp_path):
    base = str(tmp_path)
    for i in range(7):
        _enqueue_bookmark(base, f"https://www.example.com/reel/{i}",
                          f"creator_{i}", "facebook")
    packets = [rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["r1"])]
    leads = [Lead(lead_id="lead-1", title="Rumor story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["bookmark_items"] == 7
    assert result["bookmark_batches"] == 2  # 5 + 2
    # Lead batches are separate files from bookmark batches.
    assert result["gemini_batches"] == 1
    assert result["gemini_batch_items"] == 1
    md_files = [p for p in result["bookmark_batch_files"]
                if p.endswith(".md")]
    assert len(md_files) == 2
    assert open(md_files[0], encoding="utf-8").read().count("## ") == 5


def test_bookmark_rerun_reexports_same_open_items_without_duplicating(tmp_path):
    base = str(tmp_path)
    _enqueue_bookmark(base, "https://www.example.com/reel/alpha001",
                      "creator_alpha", "instagram")

    first = run_scoring_stage(base=base)
    second = run_scoring_stage(base=base)

    assert first["bookmark_items"] == second["bookmark_items"] == 1
    assert first["bookmark_batch_files"] == second["bookmark_batch_files"]
    # The queue itself was not duplicated by the export.
    assert len(BookmarkQueue(base=base).open_items()) == 1


# --- FIX 3: derive_early_signals wired into run_scoring_stage -----------

def test_multi_surface_lead_gains_correlation_and_phase_bonuses(tmp_path):
    """FIX 3: a YouTube clip + a news post is 2 surfaces at the
    institutional phase — the stage must add +0.5 correlation and +0.5
    phase on top of the base SNR. Before the fix both bonuses were 0.0
    because derive_early_signals was never called by the stage."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        packet("n1", platform="news", kind="post",
               url="https://example.invalid/n1",
               metrics={"evidence": "screenshot"}),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "n1"])]
    leads = [Lead(lead_id="lead-1", title="Multi-surface story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    # snr 2.0 (2 receipts / 0 rumors) + 0.5 correlation (2 surfaces)
    # + 0.5 phase (institutional, >= 2 packets) = 3.0
    assert result["avg_score"] == 3.0
    assert _latest_leads(base)["lead-1"]["score"] == 3.0


def test_early_by_lead_override_supplies_velocity(tmp_path):
    """FIX 3: a measured EarlySignals supplied per lead (velocity 4x,
    z 3) flows through the stage — the velocity bonus fires on top of
    the derived correlation bonus."""
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1"), rumor_post("r1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "r1"])]
    leads = [Lead(lead_id="lead-1", title="Accelerating story")]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(
        base=base,
        early_by_lead={"lead-1": EarlySignals(
            velocity_ratio=4.0, velocity_z=3.0,
            surface_count=2, phase="claim")},
    )

    # snr 1.0 + 0.5 correlation (2 surfaces) + 1.0 velocity
    # (0.5 * log2(4), capped) = 2.5
    assert result["avg_score"] == 2.5
    assert _latest_leads(base)["lead-1"]["score"] == 2.5


def test_isolated_single_surface_lead_scores_unchanged(tmp_path):
    """FIX 3 guard: wiring must not inflate an isolated single-surface
    story — one YouTube clip, one surface, claim phase: no bonus."""
    base = str(tmp_path)
    packets = [clip("c1", url="https://example.invalid/c1")]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1"])]
    leads = [Lead(lead_id="lead-1", title="Isolated clip")]
    _seed(base, leads, packets, clusters)

    run_scoring_stage(base=base)

    latest = _latest_leads(base)
    assert latest["lead-1"]["score"] == 1.0
    assert latest["lead-1"]["signal_to_noise"] == 1.0


# --- Spillover boost (second-brain decision, 2026-12-06) --------------------

def _seed_spillover_event(base, event_id="spill-test", packet_ids=("c1", "ig1", "n1")):
    """One spillover event row, as the gates stage writes it."""
    JsonlStore("spillover_events", base=base).append({
        "event_id": event_id,
        "entities": ["Creator Alpha"],
        "origin_platform": "youtube",
        "origin_at": "2026-12-01T10:00:00+00:00",
        "surfaces": {
            "youtube": "2026-12-01T10:00:00+00:00",
            "instagram": "2026-12-01T11:00:00+00:00",
            "news": "2026-12-01T12:00:00+00:00",
        },
        "first_seen_at": "2026-12-01T10:00:00+00:00",
        "last_seen_at": "2026-12-01T12:00:00+00:00",
        "packet_ids": list(packet_ids),
    })


def test_spillover_event_surfaces_boost_correlation(tmp_path):
    """A lead whose own packets sit on one surface earns the
    correlation bonus for the crossover's span: 2 YouTube clips score
    snr 2.0 + 0.0 correlation alone, and snr 2.0 + 1.0 correlation
    once a 3-surface spillover event covers one of its packets."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
        packet("ig1", platform="instagram", kind="post",
               url="https://example.invalid/ig1"),
        packet("n1", platform="news", kind="post",
               url="https://example.invalid/n1"),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "c2"])]
    leads = [Lead(lead_id="lead-1", title="Fictional story",
                  entities=["creator_alpha"])]
    _seed(base, leads, packets, clusters)
    _seed_spillover_event(base)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["spillover_boosted_leads"] == 1
    assert result["avg_score"] == 3.0
    assert _latest_leads(base)["lead-1"]["score"] == 3.0


def test_no_spillover_file_means_no_boost(tmp_path):
    """Without spillover_events.jsonl the stage scores exactly as
    before: the same lead scores 2.0 (snr only, no correlation)."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        clip("c2", url="https://example.invalid/c2"),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "c2"])]
    leads = [Lead(lead_id="lead-1", title="Fictional story",
                  entities=["creator_alpha"])]
    _seed(base, leads, packets, clusters)

    result = run_scoring_stage(base=base)

    assert result["leads_scored"] == 1
    assert result["spillover_boosted_leads"] == 0
    assert result["avg_score"] == 2.0


def test_spillover_span_within_own_surfaces_earns_nothing(tmp_path):
    """The boost is the event span BEYOND the lead's own surfaces: a
    lead already spanning YouTube + Instagram gains nothing from a
    2-surface event covering it."""
    base = str(tmp_path)
    packets = [
        clip("c1", url="https://example.invalid/c1"),
        packet("ig1", platform="instagram", kind="clip",
               url="https://example.invalid/ig1"),
    ]
    clusters = [Cluster(cluster_id="lead-1", packet_ids=["c1", "ig1"])]
    leads = [Lead(lead_id="lead-1", title="Fictional story",
                  entities=["creator_alpha"])]
    _seed(base, leads, packets, clusters)
    _seed_spillover_event(base, packet_ids=("c1", "ig1"))
    # Narrow the seeded event to the lead's own two surfaces.
    store = JsonlStore("spillover_events", base=base)
    rows = store.read_all()
    rows[0]["surfaces"] = {
        "youtube": "2026-12-01T10:00:00+00:00",
        "instagram": "2026-12-01T11:00:00+00:00",
    }
    import os as _os
    _os.remove(store.path)
    for row in rows:
        store.append(row)

    result = run_scoring_stage(base=base)

    assert result["spillover_boosted_leads"] == 0
    # snr 2.0 (2 receipts, 0 rumors) + 0.5 correlation for the lead's
    # own 2 surfaces — the 2-surface event adds nothing on top.
    assert result["avg_score"] == 2.5
