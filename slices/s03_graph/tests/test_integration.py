"""End-to-end slice test: fixture corpus -> graph -> velocity -> probation.

Proves the s03 pieces compose. Everything here is fixture data (invented
handles); nothing is real corpus data.
"""

import json
import os

from mittified_monitor.core.models import GraphNode
from s03_graph.baselines import rolling_baseline
from s03_graph.discovery import DiscoveryBudget, discover_candidates
from s03_graph.graph import LivingGraph
from s03_graph.probation import ProbationWatchlist
from s03_graph.velocity import authenticity, breakout_score
from s03_graph.loaders import load_entities_csv

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "fixtures")
T0 = "2026-12-06T00:00:00+00:00"
T30H = "2026-12-07T06:00:00+00:00"


def _load_videos():
    with open(os.path.join(FIXTURES, "videos_sample.jsonl"), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_slice_end_to_end(tmp_path):
    # 1. Load the fixture corpus into the living graph.
    graph = LivingGraph()
    for node in load_entities_csv(os.path.join(FIXTURES, "entities_sample.csv"),
                                  fixture=True):
        graph.add_node(node)
    assert len(graph.nodes) == 5

    # 2. A captured description credit names a rising creator; the graph
    #    records the co-mention between the two fixture channels.
    found = discover_candidates(
        description_text="New episode ft. @rising_beats_fixture",
        source_url="https://example.invalid/packet/1")
    assert [c.name for c in found] == ["@rising_beats_fixture"]
    graph.bump("fixture_creator_alpha_fixture", "fixture_rising_beats_fixture", "co-mention", T0)
    assert graph.edges[("fixture_creator_alpha_fixture", "fixture_rising_beats_fixture")].weight == 1.0

    # 3. Breakout: Creator Alpha's 120k-view video against its 2k median
    #    scores 6.0, so it earns an active slot on the tick.
    videos = _load_videos()
    alpha_vid = next(v for v in videos if v["video_id"] == "vid_alpha_001")
    score = breakout_score(alpha_vid["views"], alpha_vid["age_min"], 2000)
    assert score == 6.0
    graph.tick(T0, {"fixture_creator_alpha_fixture": score})
    assert graph.nodes["fixture_creator_alpha_fixture"].state == "active"
    # Mega Commentary's 500k video scores 0.25 against its 200k median:
    # big raw views, no breakout — it stays cold.
    mega_vid = next(v for v in videos if v["video_id"] == "vid_mega_001")
    mega_score = breakout_score(mega_vid["views"], mega_vid["age_min"], 200_000)
    assert mega_score == 0.25
    # Slots are re-earned every tick, so Alpha's score must be passed again.
    graph.tick(T0, {"fixture_creator_alpha_fixture": score,
                    "fixture_mega_commentary_fixture": mega_score})
    assert graph.nodes["fixture_creator_alpha_fixture"].state == "active"
    assert graph.nodes["fixture_mega_commentary_fixture"].state == "cold"

    # 4. Authenticity on the breakout video: 2,400 comments / 120k views
    #    with strong early shares reads as a genuine eruption.
    assert authenticity(alpha_vid["views"], alpha_vid["comments"],
                        alpha_vid["shares_first_hour"], 500)["verdict"] == "genuine"

    # 5. Rising Beats (45k subs, 120k views -> ratio 2.67) is an outsider
    #    spiking, so it lands on the 14-day probation watchlist, then
    #    graduates on two independent spikes.
    wl = ProbationWatchlist()
    entry = wl.place("fixture_rising_beats_fixture", views=120_000, subscribers=45_000,
                     in_roster=False, at=T0, region="PK")
    assert entry is not None and entry.status == "probation"
    assert wl.record_spike("fixture_rising_beats_fixture", "vid_beats_001", T0) == "probation"
    assert wl.record_spike("fixture_rising_beats_fixture", "vid_beats_002", T30H) == "graduated"

    # 6. Discovery budget: 10 slots split 6 core / 4 reserved for rising.
    budget = DiscoveryBudget()
    alloc = budget.allocate(10, core_candidates=["c1", "c2"],
                            rising_candidates=["r1", "r2", "r3", "r4", "r5"])
    assert len(alloc.core) == 2 and len(alloc.rising) == 4
    assert alloc.reserved_unused == 0

    # 7. State persists and reloads (graph + probation snapshots).
    graph.save(base=str(tmp_path))
    wl.save(base=str(tmp_path))
    assert LivingGraph.load(base=str(tmp_path)).nodes["fixture_creator_alpha_fixture"].state == "active"
    assert (ProbationWatchlist.load(base=str(tmp_path))
            .entries["fixture_rising_beats_fixture"].status == "graduated")


def test_rolling_baseline_from_fixture_videos():
    videos = _load_videos()
    mega_views = [v["views"] for v in videos if v["channel"] == "Mega Commentary"]
    base = rolling_baseline(mega_views)
    assert base.median_views == 355000.0  # median of 500k and 210k
    assert base.n == 2


def test_graph_node_from_loader_has_expected_shape():
    nodes = load_entities_csv(os.path.join(FIXTURES, "entities_sample.csv"), fixture=True)
    node = next(n for n in nodes if n.node_id == "fixture_quiet_corner_fixture")
    assert isinstance(node, GraphNode)
    assert node.subscribers == 8000
