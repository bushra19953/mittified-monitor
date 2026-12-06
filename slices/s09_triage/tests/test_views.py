"""Tests for the detail-view data layer (src/mittified_monitor/ui/views.py).

Fixture data only (the shared s09 ``data_dir`` fixture + small tmp
dirs built here). No network, no real handles, no writes to data_live.
"""

from __future__ import annotations

import os

from mittified_monitor.core.store import JsonlStore
from mittified_monitor.ui import views


def test_surface_rows_counts_fixture_packets(data_dir):
    rows = views.surface_rows(data_dir)
    assert [r["surface"] for r in rows] == list(views.SURFACES)
    by_name = {r["surface"]: r for r in rows}
    # Fixture packets: youtube 4, instagram 1, x 1, tiktok 1; the rest 0.
    assert by_name["youtube"]["packets"] == 4
    assert by_name["instagram"]["packets"] == 1
    assert by_name["x"]["packets"] == 1
    assert by_name["tiktok"]["packets"] == 1
    assert by_name["news"]["packets"] == 0
    # No config.ini in the fixture dir: nothing is "configured".
    assert by_name["youtube"]["configured_count"] == 0
    assert by_name["youtube"]["status"] == "live"
    assert by_name["news"]["status"] == "not configured"
    assert by_name["youtube"]["latest_captured_at"].startswith("2026-12-06")


def test_surface_rows_configured_but_empty_is_no_packets(tmp_path):
    base = str(tmp_path)
    with open(os.path.join(base, "config.ini"), "w", encoding="utf-8") as f:
        f.write("[mirrors]\nyoutube = https://example.invalid/feed.xml\n")
        f.write("[x]\nhandles = fixture_handle\n")
    rows = {r["surface"]: r for r in views.surface_rows(base)}
    assert rows["youtube"]["status"] == "no packets in store"
    assert rows["youtube"]["configured_count"] == 1
    assert rows["x"]["status"] == "no packets in store"
    assert rows["x"]["configured"] == ["fixture_handle"]
    assert rows["news"]["status"] == "not configured"


def test_surface_summary_totals(data_dir):
    summary = views.surface_summary(data_dir)
    assert summary["total_packets"] == 7
    assert summary["live_surfaces"] == 4
    assert summary["surfaces"] == 8


def test_surface_rows_carry_kind_breakdown(tmp_path):
    """Kinds (clip/comment/story/...) ride on each surface row so the
    Surfaces tab shows comments and stories, not just a total."""
    base = str(tmp_path)
    store = JsonlStore("packets", base=base)
    for i, (platform, kind) in enumerate([
        ("youtube", "clip"), ("youtube", "clip"),
        ("youtube", "comment"), ("youtube", "story"),
        ("tiktok", "story"),
    ]):
        store.append({
            "packet_id": f"pkt-kind-{i}",
            "source_url": f"https://example.invalid/{i}",
            "captured_at": "2026-12-06T08:00:00+00:00",
            "creator_handle": "@fixture",
            "platform": platform,
            "kind": kind,
            "text": "x",
            "metrics": {},
        })
    rows = {r["surface"]: r for r in views.surface_rows(base)}
    assert rows["youtube"]["kinds"] == {
        "clip": 2, "comment": 1, "story": 1}
    assert rows["tiktok"]["kinds"] == {"story": 1}
    assert rows["news"]["kinds"] == {}
    rendered = views.format_surfaces(base)
    assert "kinds: clip=2 comment=1 story=1" in rendered
    assert "kinds: story=1" in rendered


def test_lead_data_shows_admitted_and_quarantined(data_dir):
    data = views.lead_data(data_dir)
    assert data["total"] == 9
    assert data["quarantined"] == 1  # lead-005 only
    assert data["scored"] == 9  # every fixture lead has score > 0
    assert data["status_counts"]["new"] == 6
    assert data["status_counts"]["covered"] == 2
    assert data["blocked_counts"] == {"khabri_published_no_gap": 1}
    # No gated_stories.jsonl in the fixture dir: no gate verdict, no
    # receipts, velocity honestly "—".
    top = data["rows"][0]
    assert top["lead_id"] == "lead-004"  # highest score, blocked included
    assert top["gate_passed"] is None
    assert top["receipts"] == 0
    assert all(r["velocity"] == "—" for r in data["rows"])


def test_lead_data_receipts_from_gated_story(data_dir):
    gated = [
        {
            "cluster_id": "cl-001",
            "packet_ids": ["pkt-001", "pkt-002"],
            "gate_verdicts": {},
            "verdict_gate": "",
            "passed": True,
            "blocked_reason": "",
            "lead_id": "lead-001",
        }
    ]
    store = JsonlStore("gated_stories", base=data_dir)
    for row in gated:
        store.append(row)
    data = views.lead_data(data_dir)
    lead_001 = next(r for r in data["rows"] if r["lead_id"] == "lead-001")
    # pkt-001 is a clip with a URL (primary), pkt-002 a comment thread
    # (rumor) — evidence_counts classifies them that way.
    assert lead_001["gate_passed"] is True
    assert lead_001["primary"] == 1
    assert lead_001["rumor"] == 1
    assert lead_001["receipts"] == 1
    assert data["admitted"] == 1


def test_creator_data_computed_from_packets(data_dir, now):
    data = views.creator_data(data_dir, now=now)
    assert data["total"] > 0
    assert data["note"].startswith("Histories are computed from stored packets")
    handles = {r["display_handle"] for r in data["rows"]}
    assert "@fixture_creator_a" in handles
    creator_a = next(
        r for r in data["rows"] if r["display_handle"] == "@fixture_creator_a"
    )
    assert creator_a["packet_count"] == 2  # pkt-001 + pkt-006
    assert creator_a["creator_kind"] == "creator"
    # Fixture packets carry no published dates: no dated history, thin
    # baseline, and nothing can be called rising from this fixture.
    assert creator_a["dated_count"] == 0
    assert creator_a["baseline_status"] == "thin"
    assert data["rising"] == []


def test_comment_data_zero_kind_comment_but_heated_threads(data_dir):
    data = views.comment_data(data_dir)
    assert data["comment_count"] == 0  # no kind="comment" fixture packet
    assert "not yet wired into the sweep" in data["empty_note"]
    # lead-001 has two comment_thread packets (heat 9 and 4). The same
    # threads also match lead-004 and lead-008, which share the entity
    # @fixture_creator_a — package_lead matches by entity, so all three
    # leads surface them.
    assert {h["lead_id"] for h in data["heated_by_lead"]} == {
        "lead-001",
        "lead-004",
        "lead-008",
    }
    heated = next(
        h for h in data["heated_by_lead"] if h["lead_id"] == "lead-001"
    )
    assert heated["lead_id"] == "lead-001"
    assert heated["temperature"] == "outrage"
    assert len(heated["comments"]) == 2
    assert heated["comments"][0]["heat"] == 9
    assert "Suboot dikhao" in heated["comments"][0]["text"]


def test_trend_data_empty_without_graph_roster(data_dir):
    data = views.trend_data(data_dir)
    # No graph_state.jsonl in the fixture dir: empty roster, no series.
    assert data["rows"] == []
    assert data["spiking"] == []
    assert data["graph_nodes"] == 0
    assert data["coverage"]["packets"] == 7
    assert data["coverage"]["dated_packets"] == 0


def test_learning_data_absent_files_are_zero(data_dir):
    data = views.learning_data(data_dir)
    assert data["runs"] == 0
    assert data["state_present"] is False
    assert data["gap_count"] == 0
    assert data["decision_count"] == 0
    assert data["applied_decision_ids"] == []


def test_learning_data_reads_state_and_gaps(tmp_path):
    base = str(tmp_path)
    with open(os.path.join(base, "learning_state.json"), "w", encoding="utf-8") as f:
        f.write(
            '{"applied_decision_ids": ["dec-1"], '
            '"last_run_at": "2026-12-06T02:00:00+00:00", "runs": 3}'
        )
    store = JsonlStore("gap_candidates", base=base)
    store.append(
        {
            "video_id": "https://example.invalid/watch?v=gap1",
            "channel": "Fixture Channel",
            "title": "Fixture gap story",
            "uploaded_at": "2026-12-05T10:00:00+00:00",
            "found_at": "2026-12-06T01:00:00+00:00",
            "source": "learning-stage",
        }
    )
    data = views.learning_data(base)
    assert data["runs"] == 3
    assert data["applied_count"] == 1
    assert data["gap_count"] == 1
    assert data["gap_candidates"][0]["channel"] == "Fixture Channel"


def test_empty_dir_views_are_honest_empty_states(tmp_path):
    base = str(tmp_path)
    assert views.surface_summary(base)["total_packets"] == 0
    assert views.lead_data(base)["total"] == 0
    assert views.creator_data(base)["total"] == 0
    assert views.comment_data(base)["comment_count"] == 0
    assert views.trend_data(base)["rows"] == []
    assert views.learning_data(base)["runs"] == 0
    # Formatters must not crash on an empty dir either.
    for fmt in (
        views.format_surfaces,
        views.format_leads,
        views.format_comments,
        views.format_trends,
        views.format_learning,
    ):
        assert fmt(base).strip()
    assert views.format_creators(base).strip()
