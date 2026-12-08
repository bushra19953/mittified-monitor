"""Tests for the source-account relevance gate (Bushra, 2026-12-08).

The monitor watches the SOURCE ACCOUNTS (roster creators), not the
generic internet. Fixtures are throwaway records only — fictional
handles, reserved example.test URLs, no real personal data, no
network — except the roster itself, which is the project's real
verified roster (config mirrors + curated aliases + verified YouTube
channel names) because the gate's whole job is matching against it.
"""

import configparser

from mittified_monitor.core.models import Cluster
from s07_gates.gates import (
    GateContext,
    admit_cluster,
    relevance_gate,
    run_gates_stage,
)
from s07_gates.normalize import normalize_entity
from s07_gates.relevance import (
    RELEVANCE_BLOCKED_REASON,
    build_roster_entities,
    lead_roster_match,
    roster_from_data_dir,
)
from mittified_monitor.core.store import JsonlStore
from tests.helpers import pkt

TEST_CONFIG = """\
[mirrors]
instagram = duckybhai, soomrosays, mittified
[x]
handles = duckybhai, AroobJatoi, rajabbutt94
[tiktok]
handles = duckybhai, raajabbutt1
[facebook]
pages = duckybhaivlogs, ThePakistanConnect, RajabButt.pk
"""


def _roster():
    cfg = configparser.ConfigParser()
    cfg.read_string(TEST_CONFIG)
    return build_roster_entities(cfg)


# ---------------------------------------------------------------------------
# Roster construction
# ---------------------------------------------------------------------------

def test_roster_contains_mirrors_aliases_and_channel_names():
    roster = _roster()
    # config mirrors
    assert "duckybhai" in roster
    assert "soomrosays" in roster
    assert "mittified" in roster
    assert "aroobjatoi" in roster  # X handle
    assert "raajabbutt1" in roster  # TikTok handle
    assert "thepakistanconnect" in roster  # FB page
    # FB page RajabButt.pk normalizes to "rajabbutt" — the trailing
    # ".pk" is a suffix token the entity normalizer strips.
    assert normalize_entity("RajabButt.pk") == "rajabbutt"
    assert "rajabbutt" in roster
    # curated aliases: keys AND canonical values
    assert "rajabbutt94" in roster
    assert "rajabbutt" in roster
    assert "rajab" in roster
    assert "ducky" in roster
    assert "maazsafder" in roster
    assert "maaz" in roster
    assert "iqrakanwal" in roster
    # verified YouTube channel display names
    assert "khabri20" in roster  # KHABRI 2.0
    assert "khabri" in roster  # bare first token
    assert "awesamofamily" in roster
    assert "razasamo" in roster
    assert "aligulpir" in roster
    assert "thugsofpakistan" in roster


def test_roster_excludes_linked_family_and_junk():
    roster = _roster()
    # linked family of Maaz Safder — relatives, NOT Maaz Safder
    assert "basilmaaz" not in roster
    assert "kamilmaaz" not in roster
    assert "sabamaaz" not in roster
    # off-brief names that must never match
    assert "jyotimalhotra" not in roster
    assert "hiv" not in roster
    assert "" not in roster


def test_roster_from_data_dir_missing_config_returns_none(tmp_path):
    assert roster_from_data_dir(str(tmp_path)) is None
    assert roster_from_data_dir(None) is None


def test_roster_from_data_dir_reads_config_file(tmp_path):
    (tmp_path / "config.ini").write_text(TEST_CONFIG, encoding="utf-8")
    roster = roster_from_data_dir(str(tmp_path))
    assert roster is not None
    assert "duckybhai" in roster
    assert "aroobjatoi" in roster


# ---------------------------------------------------------------------------
# The three-way tie check
# ---------------------------------------------------------------------------

def test_match_via_entities():
    roster = _roster()
    assert lead_roster_match(
        title="Something random happened", entities=["duckybhai"],
        roster=roster).startswith("entity:")
    assert lead_roster_match(
        title="Who is Jyoti Malhotra, Travel YouTuber arrested",
        entities=["jyotimalhotra"], roster=roster) == ""


def test_match_via_title_with_empty_entities():
    # lead-cluster-022 shape: entities=[] but the title names Ducky.
    roster = _roster()
    assert lead_roster_match(
        title="Ducky Bhai's Father VERY ANGRY On GTA 6 Streamers",
        entities=[], roster=roster).startswith("title:")
    assert lead_roster_match(
        title="Real Reason Behind the US Iran War: Energy, Pipelines",
        entities=[], roster=roster) == ""


def test_match_via_packet_creator_handle():
    roster = _roster()
    khabri_clip = pkt("p1", "Gujjar community ANGRY On Dar e Nijaat",
                      ["dareenijaat"], handle="KHABRI 2.0", kind="clip")
    assert lead_roster_match(
        title="Gujjar community ANGRY On Dar e Nijaat",
        entities=["dareenijaat"], packets=[khabri_clip],
        roster=roster).startswith("handle:")
    bbc_news = pkt("p2", "Who is Jyoti Malhotra, Travel YouTuber arrested",
                   ["jyotimalhotra"], platform="news", handle="BBC")
    assert lead_roster_match(
        title="Who is Jyoti Malhotra, Travel YouTuber arrested",
        entities=["jyotimalhotra"], packets=[bbc_news],
        roster=roster) == ""


def test_match_with_no_roster_never_matches():
    assert lead_roster_match(
        title="Ducky Bhai's Father VERY ANGRY", entities=["duckybhai"],
        roster=None) == ""


# ---------------------------------------------------------------------------
# The gate itself
# ---------------------------------------------------------------------------

def test_relevance_gate_verdicts():
    assert relevance_gate(GateContext(roster_tie=True)).passed
    blocked = relevance_gate(GateContext(roster_tie=False))
    assert not blocked.passed
    assert blocked.gate == "relevance_gate"
    assert blocked.blocked_reason == RELEVANCE_BLOCKED_REASON
    # no roster supplied -> not evaluated -> passes (fixture dirs)
    assert relevance_gate(GateContext(roster_tie=None)).passed
    assert relevance_gate(GateContext()).passed


def _cluster(cid, pids, entities):
    return Cluster(cluster_id=cid, packet_ids=pids, entities=list(entities))


def test_admit_cluster_passes_on_brief_ducky():
    roster = _roster()
    packets = [
        pkt("p1", "Ducky Bhai apologises to DHA maid",
            ["duckybhai", "dhamaid"], kind="clip"),
        pkt("p2", "Ducky Bhai apologises to DHA maid",
            ["duckybhai", "dhamaid"], platform="instagram",
            handle="@duckybhai", kind="clip"),
    ]
    cluster = _cluster("c-ducky", ["p1", "p2"], ["duckybhai", "dhamaid"])
    verdict = admit_cluster(cluster, packets, roster=roster)
    assert verdict.passed


def test_admit_cluster_quarantines_jyoti_and_fwice():
    roster = _roster()
    for title, entities in (
        ("Who is Jyoti Malhotra, Travel YouTuber arrested for spying",
         ["jyotimalhotra", "arrest"]),
        ("FWICE flags 70 Pakistani shows on YouTube, challenges safe harbour",
         ["fwice", "pakistanishows"]),
    ):
        packets = [
            pkt("p1", title, entities, platform="news", handle="BBC"),
            pkt("p2", title, entities, platform="news", handle="Dawn",
                at="2026-12-01T11:00:00+00:00"),
        ]
        cluster = _cluster("c-off", ["p1", "p2"], entities)
        verdict = admit_cluster(cluster, packets, roster=roster)
        assert not verdict.passed, title
        assert verdict.gate == "relevance_gate", title
        assert verdict.blocked_reason == RELEVANCE_BLOCKED_REASON, title


def test_admit_cluster_passes_empty_entity_title_match():
    # lead-cluster-022 shape: no entities at all, title names Ducky.
    roster = _roster()
    packets = [
        pkt("p1", "Ducky Bhai's Father VERY ANGRY On GTA 6 Streamers",
            [], platform="news", handle="Dawn"),
        pkt("p2", "Ducky Bhai's Father VERY ANGRY On GTA 6 Streamers",
            [], platform="news", handle="Minute Mirror",
            at="2026-12-01T11:00:00+00:00"),
    ]
    cluster = _cluster("c-title", ["p1", "p2"], [])
    assert admit_cluster(cluster, packets, roster=roster).passed


def test_admit_cluster_without_roster_keeps_old_behaviour():
    # No roster supplied -> relevance not evaluated (fixture dirs).
    packets = [
        pkt("p1", "CreatorAlpha responds to CreatorBeta",
            ["CreatorAlpha", "CreatorBeta"], kind="clip"),
        pkt("p2", "CreatorBeta replies to CreatorAlpha",
            ["CreatorAlpha", "CreatorBeta"], platform="instagram",
            handle="CreatorBeta", kind="clip"),
    ]
    cluster = _cluster("c-fiction", ["p1", "p2"],
                       ["CreatorAlpha", "CreatorBeta"])
    assert admit_cluster(cluster, packets).passed


# ---------------------------------------------------------------------------
# Stage-level: the gate fires inside run_gates_stage only with a config
# ---------------------------------------------------------------------------

def _seed(base, packets):
    store = JsonlStore("packets", base)
    for p in packets:
        from mittified_monitor.core.models import to_dict
        store.append(to_dict(p))


def _ducky_packets():
    # Distinct texts: identical or near-identical text pairs are
    # collapsed by the stage's Fix-6 dedupe (Jaccard >= 0.6 on content
    # tokens) before the gates ever see them — same rule as the
    # existing _multi_packet_cluster fixture. d2 shares the two
    # entities but only 2 of d1's 5 content tokens (Jaccard 0.2).
    return [
        pkt("d1", "Ducky Bhai apologises to DHA maid",
            ["duckybhai", "dhamaid"], kind="clip"),
        pkt("d2", "Ducky Bhai's apology draws mixed reactions from fans",
            ["duckybhai", "dhamaid"], platform="instagram",
            handle="@duckybhai", kind="clip"),
    ]


def _jyoti_packets():
    return [
        pkt("j1", "Who is Jyoti Malhotra, Travel YouTuber arrested",
            ["jyotimalhotra", "arrest"], platform="news", handle="BBC"),
        pkt("j2", "Jyoti Malhotra arrested: what we know about the "
            "travel YouTuber",
            ["jyotimalhotra", "arrest"], platform="news", handle="Dawn",
            at="2026-12-01T11:00:00+00:00"),
    ]


def test_stage_quarantines_off_brief_when_config_present(tmp_path):
    base = str(tmp_path)
    (tmp_path / "config.ini").write_text(TEST_CONFIG, encoding="utf-8")
    _seed(base, _ducky_packets() + _jyoti_packets())
    result = run_gates_stage(base)

    assert result["relevance_roster"] is not None
    assert result["relevance_roster"] > 0
    assert result["relevance_quarantined"] == 1

    leads = {r["lead_id"]: r for r in JsonlStore("leads", base).read_all()}
    ducky = [r for r in leads.values() if "Ducky Bhai" in r["title"]]
    assert len(ducky) == 1
    assert ducky[0]["status"] == "new"
    assert ducky[0]["blocked_reason"] == ""
    jyoti = [r for r in leads.values() if "Jyoti" in r["title"]]
    assert len(jyoti) == 1
    assert jyoti[0]["status"] == "quarantined"
    assert jyoti[0]["blocked_reason"] == RELEVANCE_BLOCKED_REASON


def test_stage_keeps_old_behaviour_without_config(tmp_path):
    base = str(tmp_path)
    _seed(base, _ducky_packets() + _jyoti_packets())
    result = run_gates_stage(base)

    assert result["relevance_roster"] is None
    assert result["relevance_quarantined"] == 0
    leads = JsonlStore("leads", base).read_all()
    assert len(leads) == 2
    assert all(r["status"] == "new" for r in leads)
