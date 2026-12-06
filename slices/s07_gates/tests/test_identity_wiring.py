"""Tests for the creator-identity wiring in run_gates_stage.

The wired path resolves the run's packets into CreatorIdentity objects
(s03_graph.identity.resolve_creators) ONCE, folds mention-derived graph
nodes into those identities on normalized-handle equality only, and runs
clustering + probation on canonical creator ids — so one person split
across platforms is ONE creator, not one per spelling.

Fixtures are fictional throughout (CreatorAlpha-style invented handles,
example.test URLs, word-salad texts with no shared bigrams unless the
test needs a merge signal) — no real handles, no network. The shapes
mirror the live split the 2026-12-06 audit measured (snapshot 2,820
packets), with fictional names standing in for the real ones:

  * duckybhai shape: IG "@handle" + TikTok "@handle" + X "handle" (no @)
    — same normalized handle, three raw spellings.
  * mittified / soomrosays shape: IG "@handle" + YouTube "Handle Name"
    (display name with a space) — same normalized handle.
  * vlogs-variant shape: FB "handlevlogs" — a DIFFERENT normalized
    handle for the same person, merged only on a concrete signal
    (here: the same video cross-posted, identical source URL).
  * clusters 022/472 shape: an IG creator and a YouTube creator who
    share only a mention of a third person — the merge must NOT force
    them into one identity.
"""

from mittified_monitor.core.models import to_dict
from mittified_monitor.core.store import JsonlStore
from s03_graph.identity import resolve_creators
from s07_gates.clustering import deterministic_cluster_id
from s07_gates.gates import (
    _fold_mention_nodes,
    _handle_to_canonical,
    run_gates_stage,
)
from tests.helpers import pkt


def _seed_packets(base: str, packets) -> None:
    store = JsonlStore("packets", base)
    for p in packets:
        store.append(to_dict(p))


def _read(base: str, name: str) -> list[dict]:
    return JsonlStore(name, base).read_all()


def _seed_graph_snapshot(base: str, node_ids: list[str]) -> None:
    JsonlStore("graph_state", base).append({
        "type": "snapshot",
        "at": "2026-12-06T00:00:00+00:00",
        "nodes": [{"node_id": nid, "canonical_name": nid,
                   "last_seen_at": "2026-12-06T00:00:00+00:00"}
                  for nid in node_ids],
        "edges": [],
    })


# ---------------------------------------------------------------------------
# Fixture shapes. Texts are word salads with no shared bigram/trigram
# across packets unless the test needs a signal: the entity backfill
# mines nothing from them, so each packet carries no entity beyond its
# own creator-handle key and stays fallback-eligible.
# ---------------------------------------------------------------------------

def _duckybhai_shape_packets():
    """IG "@creatoralpha" + TikTok "@creatoralpha" + X "creatoralpha":
    one person, three raw spellings, one shared token ("quilt")."""
    return [
        pkt("a1", "midnight lantern quilt harbor festival", [],
            platform="instagram", handle="@creatoralpha"),
        pkt("a2", "velvet quilt meadow river garden", [],
            at="2026-12-01T11:00:00+00:00", platform="tiktok",
            handle="@creatoralpha"),
        pkt("a3", "copper quilt valley orchard window", [],
            at="2026-12-01T12:00:00+00:00", platform="x",
            handle="creatoralpha"),
    ]


def _mittified_shape_packets():
    """IG "@creatorbeta" + YouTube "Creator Beta" (display name):
    one person, two raw spellings, shared tokens below the text bar."""
    return [
        pkt("b1", "silver canyon marble echo summit", [],
            platform="youtube", handle="Creator Beta"),
        pkt("b2", "marble canyon willow summit breeze", [],
            at="2026-12-01T11:00:00+00:00", platform="instagram",
            handle="@creatorbeta"),
    ]


def _vlogs_variant_pair():
    """FB "creatoralphavlogs" + IG "@creatoralpha": DIFFERENT normalized
    handles for the same person. The only merge signal is the
    cross-post — the same video (identical source URL) on both
    handles. Texts share exactly one distinctive token ("quilt"), so
    the text fallback alone (needs >= 4 shared tokens) cannot merge
    them and neither can the raw-handle same-creator rule."""
    fb = pkt("v1", "midnight lantern quilt harbor festival", [],
             platform="facebook", handle="creatoralphavlogs")
    ig = pkt("v2", "velvet quilt meadow river garden", [],
             at="2026-12-01T11:00:00+00:00", platform="instagram",
             handle="@creatoralpha")
    shared_url = "https://example.test/watch/shared-clip"
    fb.source_url = shared_url
    ig.source_url = shared_url
    return [fb, ig]


# ---------------------------------------------------------------------------
# The wired path: one creator, not one per spelling
# ---------------------------------------------------------------------------

def test_split_creator_across_platforms_is_one_identity(tmp_path):
    """duckybhai shape (IG/TT/X) + mittified shape (IG/YT): two people,
    five raw spellings -> two resolved identities, two clusters, two
    probation decisions with one canonical creator each."""
    base = str(tmp_path)
    _seed_packets(base, _duckybhai_shape_packets()
                  + _mittified_shape_packets())
    # An unrelated graph node, so known_creators is not None and the
    # probation check can run — neither creator is in the graph.
    _seed_graph_snapshot(base, ["Daily Chronicle"])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 2
    assert result["clusters"] == 2
    assert result["probation_candidates"] == 2
    alpha_id = deterministic_cluster_id(_duckybhai_shape_packets())
    beta_id = deterministic_cluster_id(_mittified_shape_packets())
    assert result["probation_candidate_clusters"] == sorted(
        [alpha_id, beta_id])
    rows = _read(base, "gated_stories")
    by_cluster = {r["cluster_id"]: r for r in rows}
    assert by_cluster[alpha_id]["probation_creators"] == ["creatoralpha"]
    assert by_cluster[beta_id]["probation_creators"] == ["creatorbeta"]
    # The IG/TikTok/X trio clustered on the canonical id, not on three
    # raw handles.
    assert by_cluster[alpha_id]["packet_ids"] == ["a1", "a2", "a3"]
    assert by_cluster[beta_id]["packet_ids"] == ["b1", "b2"]


def test_vlogs_variant_merges_only_via_resolved_identity(tmp_path):
    """FB "creatoralphavlogs" vs IG "@creatoralpha": raw handles differ,
    so the old path sees two creators and the pair stays split (the
    text fallback needs >= 4 shared tokens, the same-creator rule needs
    equal handles). The wired path resolves them into one identity on
    the cross-post signal, the same-creator rule fires on the canonical
    id, and the pair clusters — with ONE probation decision."""
    base = str(tmp_path)
    _seed_packets(base, _vlogs_variant_pair())
    _seed_graph_snapshot(base, ["Daily Chronicle"])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 1
    assert result["clusters"] == 1
    assert result["probation_candidates"] == 1
    rows = _read(base, "gated_stories")
    assert rows[0]["probation_candidate"] is True
    assert rows[0]["probation_creators"] == ["creatoralpha"]


def test_handle_to_canonical_maps_every_alias(tmp_path):
    """The wiring map: every alias spelling of the resolved identity
    maps to its canonical id; a handle no identity claims is absent
    (callers fall back to the raw normalized handle)."""
    identities = resolve_creators(_vlogs_variant_pair())
    assert list(identities) == ["creatoralpha"]
    mapping = _handle_to_canonical(identities)
    assert mapping["creatoralphavlogs"] == "creatoralpha"
    assert mapping["creatoralpha"] == "creatoralpha"
    assert "creatorbeta" not in mapping


def test_two_genuinely_different_creators_stay_two(tmp_path):
    """Control: two creators with no shared signal stay two identities
    and two clusters — the wiring merges, it never collapses."""
    base = str(tmp_path)
    _seed_packets(base, [
        pkt("a1", "midnight lantern quilt harbor festival", [],
            platform="instagram", handle="@creatoralpha"),
        pkt("b1", "silver canyon marble echo summit", [],
            platform="youtube", handle="Creator Beta"),
    ])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 2
    assert result["clusters"] == 2


def test_mention_does_not_merge_creators(tmp_path):
    """Clusters 022/472 shape: an IG creator and a YouTube creator who
    share only a mention of a third person ("creatoralpha" as an entity
    on both packets — the IG packet's own handle, the YouTube packet's
    mention of them) must NOT be forced into one identity. The live
    022/472 clusters cohere on that shared entity in the store; the
    wiring invariant is that identity resolution never collapses the
    two creators behind them."""
    base = str(tmp_path)
    _seed_packets(base, [
        pkt("a1", "midnight lantern quilt harbor festival",
            ["creatoralpha"], platform="instagram", handle="@creatoralpha"),
        pkt("b1", "silver canyon marble echo summit",
            ["creatoralpha"], platform="youtube", handle="Creator Beta"),
    ])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 2
    assert result["clusters"] == 2


# ---------------------------------------------------------------------------
# Known creators: canonical ids in the known set
# ---------------------------------------------------------------------------

def test_known_creator_variant_is_not_probation_candidate(tmp_path):
    """The graph knows "creatoralpha" (one snapshot node). The FB
    "creatoralphavlogs" + IG "@creatoralpha" pair still resolves to
    ONE identity whose canonical id is known — so the fallback does
    not fire for a known creator (the pair stays split by design) and
    nothing is flagged for probation."""
    base = str(tmp_path)
    _seed_packets(base, _vlogs_variant_pair())
    _seed_graph_snapshot(base, ["creatoralpha"])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 1
    assert result["known_creators"] == 1
    assert result["clusters"] == 2
    assert result["probation_candidates"] == 0
    assert result["probation_candidate_clusters"] == []


def test_three_snapshot_spellings_are_one_known_creator(tmp_path):
    """Three raw spellings of one creator in the graph snapshot
    ("Creator Alpha", "@creatoralpha", "creatoralpha") are ONE known
    creator after canonicalization — not three entries."""
    base = str(tmp_path)
    _seed_packets(base, [
        pkt("a1", "midnight lantern quilt harbor festival", [],
            platform="instagram", handle="@creatoralpha"),
    ])
    _seed_graph_snapshot(base, ["Creator Alpha", "@creatoralpha",
                                "creatoralpha"])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 1
    assert result["known_creators"] == 1
    # Both graph-only spellings folded into the identity (see
    # test_mention_node_folds_into_identity for the rule).
    assert result["mention_nodes_folded"] == 2


# ---------------------------------------------------------------------------
# Mention-node folding (decision 2026-12-06)
# ---------------------------------------------------------------------------

def test_mention_node_folds_into_identity():
    """A graph node whose normalized handle equals an identity's
    canonical id folds in as an alias, with the prescribed evidence —
    e.g. mention node "Creator Alpha" folds into the "creatoralpha"
    identity. A node sharing only an entity ("RiverFest": the packets
    carry a "riverfest" entity, but the node's normalized handle is
    "riverfest", not "creatoralpha") never merges: entity-sharing
    alone is not identity. A node whose spelling is already an alias
    is left alone, never double-counted."""
    packets = [
        pkt("a1", "midnight lantern quilt harbor festival",
            ["creatoralpha", "riverfest"], platform="instagram",
            handle="@creatoralpha"),
        pkt("a2", "velvet quilt meadow river garden",
            ["creatoralpha", "riverfest"],
            at="2026-12-01T11:00:00+00:00", platform="tiktok",
            handle="@creatoralpha"),
    ]
    identities = resolve_creators(packets)
    assert list(identities) == ["creatoralpha"]
    nodes = [
        {"node_id": "Creator Alpha", "aliases": {}},
        {"node_id": "RiverFest", "aliases": {}},
        {"node_id": "@creatoralpha", "aliases": {}},
    ]
    folded = _fold_mention_nodes(identities, nodes)

    assert folded == 1
    identity = identities["creatoralpha"]
    assert identity.aliases["mention"] == {"Creator Alpha"}
    # resolve_creators already recorded the IG<->TikTok merge; the fold
    # appends its own entry after it.
    assert len(identity.evidence) == 2
    assert identity.evidence[-1] == {
        "signal": "same_normalized_handle",
        "detail": "mention node 'Creator Alpha' folds into canonical "
                  "'creatoralpha'",
    }
    # The entity-sharing node left no trace on the identity.
    assert "RiverFest" not in {
        h for handles in identity.aliases.values() for h in handles
    }


def test_mention_node_folded_in_stage_result(tmp_path):
    """The fold runs inside run_gates_stage: a mention-derived snapshot
    node ("Creator Alpha") is counted in the result, and the identity
    behind it stays one creator."""
    base = str(tmp_path)
    _seed_packets(base, _duckybhai_shape_packets())
    _seed_graph_snapshot(base, ["Creator Alpha", "Daily Chronicle"])
    result = run_gates_stage(base)

    assert result["creator_identities"] == 1
    assert result["mention_nodes_folded"] == 1
    # The mention node does not create a second known creator: the
    # snapshot's two nodes are two known creators (creatoralpha via the
    # folded mention spelling, dailychronicle).
    assert result["known_creators"] == 2
