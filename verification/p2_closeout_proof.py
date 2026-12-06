#!/usr/bin/env python3
"""Pillar 2 closeout proof — SOP tasks 24, 26, 29, 31, 32, 33, 35, 36, 38.

Every item is proven on a REAL run over scratch data dirs (tempfile), never
on data_live and never on mocks: a live SweepRunner pass, the real gates
stage, the real histories stage, the real recruitment engine. Run with the
project venv: `.venv/bin/python verification/p2_closeout_proof.py`.
Exits non-zero if any item fails. All handles/names are invented fixtures.
"""

import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "slices"),
           os.path.join(ROOT, "slices", "s04_recruitment"),
           os.path.join(ROOT, "slices", "s04_recruitment", "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from mittified_monitor.core.models import GraphNode, Lead, to_dict  # noqa: E402
from mittified_monitor.core.store import JsonlStore  # noqa: E402

NOW = "2026-12-06T08:00:00+00:00"
PASS = []
FAIL = []


def check(task, name, cond, detail=""):
    (PASS if cond else FAIL).append(task)
    print(f"[{'PASS' if cond else 'FAIL'}] task {task}: {name}"
          + (f" — {detail}" if detail else ""))
    return cond


def pkt(packet_id, handle, platform, text, metrics=None, at=NOW):
    return {
        "packet_id": packet_id,
        "source_url": f"https://example.invalid/{packet_id}",
        "captured_at": at,
        "creator_handle": handle,
        "platform": platform,
        "kind": "post",
        "text": text,
        "metrics": metrics or {},
        "raw_path": "",
        "blocked_reason": "",
    }


def write_fixture(path, packets):
    with open(path, "w", encoding="utf-8") as f:
        for row in packets:
            f.write(json.dumps(row) + "\n")


# --- task 24: 40% reservation honoured in a real sweep cycle -----------------
def task_24():
    from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner

    base = tempfile.mkdtemp(prefix="p2_t24_")
    fixture = os.path.join(base, "fixture.jsonl")
    packets = []
    for i in range(6):
        packets.append(pkt(f"p{i}", f"@stale_{i}", "youtube",
                           f"Shoutout to @stale_{(i + 1) % 6} and @rising_star",
                           {"subscribers": 5_000_000}))
    packets.append(pkt("p6", "@rising_star", "youtube",
                       "Thanks @stale_0 for the feature", {"subscribers": 50_000}))
    write_fixture(fixture, packets)
    report = SweepRunner(base=base).run(
        [RecordedSampleAdapter("youtube", fixture)], now=NOW)
    rows = JsonlStore("discovery_candidates", base=base).read_all()
    check(24, "sweep run: core got exactly its 6 slots (not 6+3)",
          report.discovery_core == 6, f"core={report.discovery_core}")
    check(24, "sweep run: rising queued, 3 reserved slots held back",
          report.discovery_rising == 1 and report.discovery_reserved_unused == 3,
          f"rising={report.discovery_rising} "
          f"reserved_unused={report.discovery_reserved_unused}")
    check(24, "discovery_candidates.jsonl holds the 7 allocated rows",
          len(rows) == 7 and
          [r["name"] for r in rows if r["slot"] == "rising"] == ["@rising_star"],
          f"rows={len(rows)}")


# --- task 26: MAD changes the probation demotion decision --------------------
def task_26():
    from s03_graph.baselines import Baseline
    from s03_graph.probation import ProbationWatchlist
    from recruitment.histories import build_creator_histories
    from recruitment.models import CreatorHistory

    # (a) s03 record_upload: same median, same upload — tight MAD demotes
    # after 3 uploads, wide MAD needs 5.
    wl = ProbationWatchlist()
    wl.place("rising", views=120_000, subscribers=15_000, in_roster=False,
             at=NOW, region="PK")
    tight = Baseline(median_views=2000.0, mad_views=100.0, n=20)
    for _ in range(2):
        wl.record_upload("rising", 1500, 2000, baseline=tight)
    check(26, "tight MAD (z=-5): severe flops count double -> demoted in 3",
          wl.record_upload("rising", 1500, 2000, baseline=tight) == "demoted",
          f"streak={wl.entries['rising'].sub_median_streak}")
    wl2 = ProbationWatchlist()
    wl2.place("rising", views=120_000, subscribers=15_000, in_roster=False,
              at=NOW, region="PK")
    wide = Baseline(median_views=2000.0, mad_views=1000.0, n=20)
    wl2.record_upload("rising", 1500, 2000, baseline=wide)
    check(26, "wide MAD (z=-0.5): same upload counts single",
          wl2.entries["rising"].sub_median_streak == 1, "streak=1")

    # (b) real histories decision: tight-MAD creator demotes, wide-MAD stays.
    def _history_packets(counts):
        from fixtures import ts
        out = [{
            "packet_id": "pkt-fixture_x-0.0",
            "source_url": "https://example.invalid/item",
            "captured_at": ts(0), "creator_handle": "fixture_x",
            "platform": "youtube", "kind": "post", "text": "",
            "metrics": {"published": ts(0.0)},
            "raw_path": "", "blocked_reason": "",
        }]
        for week, count in enumerate(counts, start=1):
            for j in range(count):
                days_ago = 7.0 * week + 1.0 + 0.5 * j
                out.append({
                    "packet_id": f"pkt-fixture_x-{days_ago}",
                    "source_url": "https://example.invalid/item",
                    "captured_at": ts(0), "creator_handle": "fixture_x",
                    "platform": "youtube", "kind": "post", "text": "",
                    "metrics": {"published": ts(days_ago)},
                    "raw_path": "", "blocked_reason": "",
                })
        return out

    def _prev(streak):
        from datetime import datetime, timedelta, timezone
        now = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
        return CreatorHistory(
            creator_key="youtube:fixture_x", display_handle="fixture_x",
            probation_state="probation", below_median_streak=streak,
            probation_started_at=(now - timedelta(days=1)).isoformat(),
            probation_expires_at=(now + timedelta(days=13)).isoformat())

    from datetime import datetime, timezone
    moment = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
    tight_h, _ = build_creator_histories(
        _history_packets([5, 5, 5, 5, 5]), now=moment,
        previous={"youtube:fixture_x": _prev(3)})
    check(26, "histories: tight MAD (z=-4.0) demotes a probationer",
          tight_h[0].probation_state == "demoted"
          and tight_h[0].own_baseline_z == -4.0,
          f"z={tight_h[0].own_baseline_z} state={tight_h[0].probation_state}")
    wide_h, _ = build_creator_histories(
        _history_packets([9, 1, 9, 1, 9]), now=moment,
        previous={"youtube:fixture_x": _prev(3)})
    check(26, "histories: wide MAD (z=-1.0) keeps the same creator on probation",
          wide_h[0].probation_state == "probation"
          and wide_h[0].own_baseline_z == -1.0,
          f"z={wide_h[0].own_baseline_z} state={wide_h[0].probation_state}")


# --- task 29: Desi qualifier enforced both directions ------------------------
def task_29():
    from s03_graph.probation import ProbationWatchlist

    wl = ProbationWatchlist()
    placed = wl.place("desi_pk", views=120_000, subscribers=15_000,
                      in_roster=False, at=NOW, region="PK")
    check(29, "Desi creator (region PK) is placed",
          placed is not None and placed.region == "PK")
    placed_in = wl.place("desi_in", views=120_000, subscribers=15_000,
                         in_roster=False, at=NOW, region="India")
    check(29, "Desi creator (region India) is placed", placed_in is not None)
    for region in ("US", "UK", "BD", "", None):
        check(29, f"non-Desi/unknown region {region!r} is NOT placed",
              wl.place(f"outsider_{region}", views=120_000, subscribers=15_000,
                       in_roster=False, at=NOW, region=region) is None)
    check(29, "watchlist holds only the 2 Desi entries",
          len(wl.entries) == 2, f"entries={len(wl.entries)}")


# --- task 31: list windows work AND widened terms reach the sweep -----------
def task_31():
    from recruitment.pipeline import RecruitmentEngine
    from recruitment.turnover import assess_discovery_health
    from s02_sweep.config import load_config
    from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner

    days = [[f"h{i}" for i in range(12)] + [f"d{d}_x{i}" for i in range(8)]
            for d in range(7)]
    health = assess_discovery_health(days, ["drama"])
    check(31, "ordered-list daily windows no longer crash (was TypeError)",
          health.dominated is True and health.turnover == 0.5714,
          f"dominated={health.dominated} turnover={health.turnover}")
    base = tempfile.mkdtemp(prefix="p2_t31_")
    cfg_path = os.path.join(base, "config.ini")
    engine = RecruitmentEngine(store_base=base)
    run = engine.daily_maintenance(days, ["drama"], [], {}, now=None,
                                   config_path=cfg_path)
    terms = load_config(cfg_path).get("search", "terms")
    check(31, "dominated window publishes widened terms to config.ini",
          "diss track" in run.health.widened_terms
          and "diss track" in terms,
          f"terms={terms}")
    fixture = os.path.join(base, "fixture.jsonl")
    write_fixture(fixture, [pkt("s1", "plain_fixture", "youtube", "Hello")])
    cfg = load_config(cfg_path)
    report = SweepRunner(base=base, config=cfg).run(
        [RecordedSampleAdapter("youtube", fixture)], now=NOW)
    check(31, "the next sweep's searches use the widened terms",
          "diss track" in report.search_terms,
          f"search_terms={report.search_terms}")


# --- task 32: admitted gates leads recruit ------------------------------------
def task_32():
    from s07_gates.gates import run_gates_stage
    from recruitment.pipeline import recruit_from_gates_leads

    base = tempfile.mkdtemp(prefix="p2_t32_")
    store = JsonlStore("packets", base=base)
    store.append(pkt("g1", "creator_alpha", "youtube",
                     "Fixture story breaks: rivals clash at the event tonight",
                     {"entities": ["fixture_story"], "views": 120_000}))
    clip = pkt("g2", "creator_beta", "instagram",
               "Beta reacts to the fixture story fallout with a response clip",
               {"entities": ["fixture_story"]})
    clip["kind"] = "clip"
    store.append(clip)
    gates = run_gates_stage(base)
    check(32, "real gates stage admits the 2-packet cluster",
          gates["admitted"] == 1 and gates["quarantined"] == 0,
          f"admitted={gates['admitted']}")
    leads = JsonlStore("leads", base=base).read_all()
    lead_id = leads[0]["lead_id"]
    report = recruit_from_gates_leads(
        base, tagged_people_by_lead={
            lead_id: [{"handle": "fixture_editor", "role": "editor"}]}, now=NOW)
    check(32, "admitted lead feeds process_verified_lead",
          report["admitted"] == 1 and report["recruited"] == 2,
          f"recruited={report['recruited']} handles={report['handles']}")
    saved = JsonlStore("recruitment_candidates", base=base).read_all()
    check(32, "recruited candidates persisted",
          len(saved) == 2 and
          {r["handle"] for r in saved} == {"fixture_editor", "fixturestory"},
          f"saved={len(saved)}")


# --- task 33: callout packet recruits the instant it arrives -----------------
def task_33():
    from recruitment.pipeline import run_collision_ingest

    base = tempfile.mkdtemp(prefix="p2_t33_")
    JsonlStore("graph_state", base=base).append({
        "type": "snapshot", "at": NOW,
        "nodes": [to_dict(GraphNode(
            node_id="big_01", canonical_name="Big Fixture",
            subscribers=500_000, baseline_median_views=200_000,
            state="active"))], "edges": []})
    store = JsonlStore("packets", base=base)
    store.append(pkt("c1", "small_fixture", "youtube",
                     "CALLOUT: @big_01 you cannot hide this",
                     {"views": 120_000}))
    first = run_collision_ingest(base, now=NOW)
    check(33, "callout packet triggers an urgent candidate on ingest",
          first["collisions"] == 1 and first["urgent_candidates"] == 1,
          f"collisions={first['collisions']} urgent={first['urgent_candidates']}")
    saved = JsonlStore("recruitment_candidates", base=base).read_all()
    check(33, "urgent candidate persisted with priority=urgent",
          len(saved) >= 1 and saved[0]["priority"] == "urgent"
          and saved[0]["handle"] == "small_fixture",
          f"saved={len(saved)}")
    second = run_collision_ingest(base, now=NOW)
    check(33, "re-run ingests nothing twice (idempotent)",
          second["packets_ingested"] == 0 and second["collisions"] == 0,
          f"ingested={second['packets_ingested']}")


# --- task 35: spike on X re-prioritises linked YouTube/Instagram ------------
def task_35():
    from s02_sweep.sweep import RecordedSampleAdapter, SweepRunner

    base = tempfile.mkdtemp(prefix="p2_t35_")
    JsonlStore("graph_state", base=base).append({
        "type": "snapshot", "at": NOW,
        "nodes": [to_dict(GraphNode(
            node_id="multi_fixture", canonical_name="multi_fixture",
            aliases={"x": "multi_fixture", "youtube": "multi_fixture",
                     "instagram": "multi_fixture"},
            subscribers=120_000, state="active"))], "edges": []})
    fixture = os.path.join(base, "fixture.jsonl")
    write_fixture(fixture, [
        pkt("x1", "multi_fixture", "x", "New clip out now",
            {"views": 300_000, "baseline_median_views": 50_000}),
        pkt("fb1", "fb_fixture", "facebook", "Hello"),
        pkt("tt1", "tt_fixture", "tiktok", "Hello"),
        pkt("yt1", "multi_fixture", "youtube", "New video"),
        pkt("ig1", "multi_fixture", "instagram", "New reel"),
    ])
    report = SweepRunner(base=base).run(
        [RecordedSampleAdapter(s, fixture) for s in
         ("x", "facebook", "tiktok", "youtube", "instagram")], now=NOW)
    order = [o.surface for o in report.outcomes]
    check(35, "spike on X moves linked YT/IG ahead of FB/TikTok mid-pass",
          order == ["x", "instagram", "youtube", "facebook", "tiktok"],
          f"order={order}")
    check(35, "re-prioritisation recorded with the fan-out",
          len(report.spike_reprioritisations) == 1
          and report.spike_reprioritisations[0]["fan_out"] == [
              "x", "instagram", "youtube"],
          f"fan_out={report.spike_reprioritisations[0]['fan_out']}")


# --- task 36: daily below-median poster decays on yield -----------------------
def task_36():
    from recruitment.pipeline import RecruitmentEngine
    from fixtures import NOW as _NOW, node, ts  # noqa: F401

    base = tempfile.mkdtemp(prefix="p2_t36_")
    engine = RecruitmentEngine(store_base=base)
    nodes = [node("n1", state="active", last_seen_days_ago=0)]
    history = [2000] * 13 + [100] * 7
    run = engine.daily_maintenance(
        [], ["drama"], nodes, activity={"n1": ts(0)},
        now=_NOW, view_histories={"n1": history})
    check(36, "daily poster, active yesterday, decays on yield 0.0",
          ("n1", "active", "demoted") in run.decayed,
          f"decayed={run.decayed}")
    engine2 = RecruitmentEngine(store_base=base)
    steady = [node("n2", state="active", last_seen_days_ago=0)]
    run2 = engine2.daily_maintenance(
        [], ["drama"], steady, activity={"n2": ts(0)},
        now=_NOW, view_histories={"n2": [2000] * 20})
    check(36, "steady poster (yield 1.0) is untouched",
          run2.decayed == [], f"decayed={run2.decayed}")


# --- task 38: risers ranked during a live clash -------------------------------
def task_38():
    from recruitment.models import CollisionEvent
    from recruitment.pipeline import RecruitmentEngine
    from fixtures import node, ts

    base = tempfile.mkdtemp(prefix="p2_t38_")
    engine = RecruitmentEngine(store_base=base)
    nodes = [
        node("rising_01", "Rising Fixture", subscribers=15_000, baseline=2_000),
        node("big_01", "Big Fixture", subscribers=500_000, state="active",
             baseline=200_000),
    ]
    event = CollisionEvent("rising_01", "big_01", "callout",
                           evidence_url="https://example.invalid/v1")
    result = engine.handle_live_clash(
        event, nodes,
        views_by_handle={"rising_01": 120_000, "big_01": 300_000}, now=ts(0))
    ranked = result["ranked_risers"]
    check(38, "15k-sub creator at 120k views (surge 8.0) ranks 1st",
          ranked[0]["handle"] == "rising_01" and ranked[0]["rank"] == 1
          and ranked[0]["surge_ratio"] == 8.0,
          f"rank1={ranked[0]['handle']} surge={ranked[0]['surge_ratio']}")
    check(38, "stale mega (surge 0.6) ranks 2nd despite 300k views",
          ranked[1]["handle"] == "big_01" and ranked[1]["surge_ratio"] == 0.6,
          f"rank2 surge={ranked[1]['surge_ratio']}")
    check(38, "rank-1 riser recruited as a candidate",
          [c.handle for c in result["recruited_risers"]] == ["rising_01"],
          f"risers={[c.handle for c in result['recruited_risers']]}")


def main():
    for fn in (task_24, task_26, task_29, task_31, task_32, task_33,
               task_35, task_36, task_38):
        fn()
    print(f"\n{len(PASS)} checks passed, {len(FAIL)} failed"
          + (f" (tasks: {sorted(set(FAIL))})" if FAIL else ""))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
