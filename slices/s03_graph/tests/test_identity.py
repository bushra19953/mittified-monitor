"""Tests for identity.py — cross-platform creator-identity resolution.

Fixtures only: every handle here is invented ("Quix Vale", "Marn Teller",
"Bex Loran", ...) and exercises the same logic as the real Ducky /
@mittified / @soomrosays cases. No network, no real handles.
"""

from mittified_monitor.core.models import AssetPacket, GraphNode
from s03_graph.graph import LivingGraph
from s03_graph.identity import (
    CreatorIdentity,
    attach_aliases,
    normalize_handle,
    resolve_creators,
)

T0 = "2026-12-06T00:00:00+00:00"


def _packet(pid, handle, platform, text="", source_url="",
            metrics=None):
    return AssetPacket(
        packet_id=pid,
        source_url=source_url,
        captured_at=T0,
        creator_handle=handle,
        platform=platform,
        kind="clip",
        text=text,
        metrics=metrics or {},
    )


# --- normalize_handle ---------------------------------------------------------

def test_normalize_handle_variants():
    # Synthetic stand-ins for the audited shapes: "Mitti Fied" (YT) vs
    # "@mittified" (IG), "24 News HD" vs "24NewsHD" (outlet spacing).
    assert normalize_handle("Mitti Fied") == "mittified"
    assert normalize_handle("@mittified") == "mittified"
    assert normalize_handle("QuixVale") == "quixvale"
    assert normalize_handle("@Quix_Vale") == "quixvale"
    assert normalize_handle("Some.Creator-Name") == "somecreatorname"
    assert normalize_handle("24 Zor HD") == "24zorhd"
    assert normalize_handle("24ZorHD") == "24zorhd"
    assert normalize_handle("  @Foo Bar  ") == "foobar"


def test_normalize_handle_empty_and_case():
    assert normalize_handle("") == ""
    assert normalize_handle("   ") == ""
    assert normalize_handle("@QUiX-Vale") == "quixvale"


# --- signal (a): same normalized handle across platforms ---------------------

def test_ducky_style_merge_instagram_tiktok_x():
    """Synthetic stand-in for the Ducky case, per the corrected baseline
    (audit 2026-12-06 10:14 PKT): Ducky's real packet-creators are
    "@duckybhai" (IG 10 + TikTok 10) and "duckybhai" without '@' (X 17).
    There is NO YouTube packet with creator_handle "Ducky Bhai" — that
    graph node is mention-derived, not a packet creator. So the merge is
    IG + TikTok + X, all one normalized handle."""
    packets = [
        _packet("p1", "@quixvale", "instagram", text="Quix Vale behind the scenes"),
        _packet("p2", "@quixvale", "tiktok", text="Quix Vale replies to fans"),
        _packet("p3", "quixvale", "x", text="Quix Vale posts on X"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 1
    identity = identities["quixvale"]
    assert identity.canonical_id == "quixvale"
    assert identity.platforms == {"instagram", "tiktok", "x"}
    assert identity.aliases == {
        "instagram": {"@quixvale"},
        "tiktok": {"@quixvale"},
        "x": {"quixvale"},
    }
    # Two merges (3 groups -> 1 identity), each with recorded evidence.
    assert len(identity.evidence) == 2
    assert all(e["signal"] == "same_normalized_handle" for e in identity.evidence)
    assert all(e["detail"] for e in identity.evidence)


def test_mention_only_handle_creates_no_identity():
    """A handle that appears only in packet TEXT (a mention) is not a
    packet creator and gets no identity: 194 packets mention "Ducky Bhai"
    in text, but no packet is CREATED by that handle on YouTube, so
    resolve_creators must not invent a "duckybhai" identity from mentions
    alone. Folding mention-derived nodes in is the s07 wiring worker's
    call, not this module's."""
    packets = [
        _packet("p1", "Bex Loran", "youtube",
                text="Bex reacts to Quix Vale roasting Zorptown"),
        _packet("p2", "Marn Teller", "tiktok",
                text="Marn duets Quix Vale on the river festival"),
    ]
    identities = resolve_creators(packets)
    assert set(identities) == {"bexloran", "marnteller"}
    assert "quixvale" not in identities


def test_mittified_style_merge_two_platforms():
    """Synthetic stand-in for the @mittified case: same handle, two
    platforms, one merge, evidence recorded."""
    packets = [
        _packet("p1", "@northpeak", "instagram", text="North Peak morning clip"),
        _packet("p2", "North Peak", "youtube", text="North Peak evening clip"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 1
    identity = identities["northpeak"]
    assert identity.aliases == {
        "instagram": {"@northpeak"},
        "youtube": {"North Peak"},
    }
    assert len(identity.evidence) == 1
    assert identity.evidence[0]["signal"] == "same_normalized_handle"


def test_soomrosays_style_merge_two_platforms():
    """Synthetic stand-in for the @soomrosays case, per the corrected
    baseline: 2-way, IG + YT ("Soomro Says" on YouTube, "@soomrosays" on
    Instagram) — no TikTok packet creator."""
    packets = [
        _packet("p1", "Cedar Says", "youtube", text="Cedar Says on Zorptown"),
        _packet("p2", "@cedarsays", "instagram", text="Cedar Says reacts"),
    ]
    identities = resolve_creators(packets)
    assert list(identities) == ["cedarsays"]
    assert identities["cedarsays"].platforms == {"youtube", "instagram"}
    assert identities["cedarsays"].aliases == {
        "youtube": {"Cedar Says"},
        "instagram": {"@cedarsays"},
    }
    assert len(identities["cedarsays"].evidence) == 1
    assert identities["cedarsays"].evidence[0]["signal"] == "same_normalized_handle"


def test_rajab_style_spelling_variants_need_evidence():
    """Synthetic stand-in for the Rajab Butt 4-way (audit 2026-12-06):
    "@raajabbutt1" (TikTok, double-a), "rajabbutt94" (X, single-a) and
    "RajabButt.pk" (FB) do NOT normalize together, so normalization alone
    must leave them as three identities — and no topic signal (shared
    entity, title overlap, comment overlap) merges them either: those
    are story signals, not identity. (The fourth leg, the mention
    "Rajab Butt", is a mention-derived node, not a packet creator: see
    test_mention_only_handle_creates_no_identity.)"""
    packets = [
        _packet("p1", "@zaalibutt1", "tiktok", text="Zaalibutt clip one"),
        _packet("p2", "zaalbutt94", "x", text="Zaalbutt post one"),
        _packet("p3", "ZaalButt.pk", "facebook", text="Zaalbutt reel one"),
    ]
    identities = resolve_creators(packets)
    assert set(identities) == {"zaalibutt1", "zaalbutt94", "zaalbuttpk"}
    assert all(i.evidence == [] for i in identities.values())

    # Same three creators, now sharing a non-generic entity: STILL three
    # identities. A shared entity is a topic, not identity — two creators
    # covering the same story share entities, and (live-data proof,
    # 2026-12-06) that signal collapsed the whole store into one
    # 8-platform blob. Merging these three needs a human-curated alias
    # list, which does not exist yet.
    packets_with_entity = [
        _packet("p1", "@zaalibutt1", "tiktok", text="Zaalibutt on Zorptown",
                metrics={"entities": ["zorptown"]}),
        _packet("p2", "zaalbutt94", "x", text="Zaalbutt on Zorptown",
                metrics={"entities": ["zorptown"]}),
        _packet("p3", "ZaalButt.pk", "facebook", text="Zaalbutt on Zorptown",
                metrics={"entities": ["zorptown"]}),
    ]
    merged = resolve_creators(packets_with_entity)
    assert set(merged) == {"zaalibutt1", "zaalbutt94", "zaalbuttpk"}
    assert all(i.evidence == [] for i in merged.values())


# --- signal (b): shared entity is NOT identity -------------------------------

def test_shared_entity_does_not_merge_different_handles():
    """Two different creators covering the same story share an entity —
    that is a story signal, not identity, and must NOT merge them.
    (Live-data proof 2026-12-06: this signal collapsed the whole store
    into one 8-platform identity.)"""
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn on Zorptown",
                metrics={"entities": ["zorptown", "marnteller"]}),
        _packet("p2", "@marnt", "tiktok", text="Marn short on Zorptown",
                metrics={"entities": ["zorptown"]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2
    assert set(identities) == {"marnteller", "marnt"}
    assert all(i.evidence == [] for i in identities.values())


def test_own_handle_entity_is_not_shared_entity_evidence():
    """An entity that is just one side's own handle must not merge two
    different creators — a mention of Marn by Bex is not identity."""
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn Teller clip",
                metrics={"entities": ["marnteller"]}),
        _packet("p2", "Bex Loran", "tiktok", text="Bex reacts to Marn Teller",
                metrics={"entities": ["marnteller"]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2
    assert "marnteller" in identities and "bexloran" in identities


# --- signal (c): title overlap is NOT identity ---------------------------------

def test_title_overlap_does_not_merge_different_handles():
    """Two different creators covering the same story share title words —
    a story signal, not identity, and must NOT merge them."""
    packets = [
        _packet("p1", "Marn Teller", "youtube",
                text="Zorptown river festival fireworks crowd gathers tonight"),
        _packet("p2", "Marn Shorts", "tiktok",
                text="Zorptown river festival fireworks crowd gathers live"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2
    assert set(identities) == {"marnteller", "marnshorts"}


def test_title_overlap_needs_four_shared_tokens():
    packets = [
        _packet("p1", "Marn Teller", "youtube",
                text="Zorptown river festival tonight"),
        _packet("p2", "Bex Loran", "tiktok",
                text="Zorptown river festival tomorrow"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2


# --- signal (d): cross-post -----------------------------------------------------

def test_cross_post_same_youtube_video_id():
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn clip one",
                source_url="https://www.youtube.com/watch?v=QwixZor99"),
        _packet("p2", "Marn Shorts", "tiktok", text="Marn clip one repost",
                source_url="https://www.youtube.com/watch?v=QwixZor99"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 1
    assert next(iter(identities.values())).evidence[0]["signal"] == "cross_post"


def test_cross_post_same_shorts_id():
    packets = [
        _packet("p1", "Bex Loran", "youtube", text="Bex short",
                source_url="https://www.youtube.com/shorts/ZorShort7"),
        _packet("p2", "Bex Daily", "instagram", text="Bex short repost",
                source_url="https://www.youtube.com/shorts/ZorShort7"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 1


def test_different_video_ids_do_not_cross_post():
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn clip alpha",
                source_url="https://www.youtube.com/watch?v=Alpha11111"),
        _packet("p2", "Bex Loran", "tiktok", text="Bex clip beta",
                source_url="https://www.youtube.com/watch?v=Beta222222"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2


# --- signal (e): comment overlap is NOT identity -------------------------------

def test_comment_overlap_does_not_merge_same_commenter():
    """The same fan commenting on two creators' posts is normal — it
    says nothing about who the creators are, and must NOT merge them."""
    comments = {"comments": [{"author": "@fanofzor", "text": "loved this bit"}]}
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn clip one",
                metrics=comments),
        _packet("p2", "Marn Shorts", "tiktok", text="Marn clip one repost",
                metrics={"comments": [{"author_handle": "fanofzor",
                                       "text": "great stuff here"}]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2
    assert set(identities) == {"marnteller", "marnshorts"}


def test_comment_overlap_does_not_merge_identical_text():
    long_text = "this zorptown festival moment lives rent free in my head now"
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn clip one",
                metrics={"comments": [{"author": "aaa", "text": long_text}]}),
        _packet("p2", "Marn Shorts", "tiktok", text="Marn clip one repost",
                metrics={"comments": [{"author": "bbb", "text": long_text}]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2


def test_short_comment_text_does_not_merge():
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn clip one",
                metrics={"comments": [{"author": "aaa", "text": "lol"}]}),
        _packet("p2", "Bex Loran", "tiktok", text="Bex clip two",
                metrics={"comments": [{"author": "bbb", "text": "lol"}]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2


# --- no-merge control ------------------------------------------------------------

def test_no_merge_on_generic_word_pakistan_only():
    """Two different creators sharing only the word "pakistan" — in text
    AND in entities — must NOT merge."""
    packets = [
        _packet("p1", "Marn Teller", "youtube",
                text="Pakistan news update today",
                metrics={"entities": ["pakistan", "news"]}),
        _packet("p2", "Bex Loran", "tiktok",
                text="Pakistan news update today",
                metrics={"entities": ["pakistan", "news"]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2
    assert set(identities) == {"marnteller", "bexloran"}
    assert identities["marnteller"].evidence == []
    assert identities["bexloran"].evidence == []


def test_no_merge_on_generic_entity_alone():
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn on the river",
                metrics={"entities": ["viral"]}),
        _packet("p2", "Bex Loran", "tiktok", text="Bex on the river",
                metrics={"entities": ["viral"]}),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 2


# --- single-platform identities + transitive merges ----------------------------

def test_single_platform_identity_returned_with_empty_evidence():
    packets = [_packet("p1", "Quix Vale", "youtube", text="Quix solo clip")]
    identities = resolve_creators(packets)
    assert len(identities) == 1
    identity = identities["quixvale"]
    assert identity.evidence == []
    assert identity.aliases == {"youtube": {"Quix Vale"}}
    assert identity.platforms == {"youtube"}


def test_transitive_merge_records_both_signals():
    """A merges with B on the same normalized handle; B merges with C
    on a cross-post — A, B and C are one identity with both merges in
    evidence. (A shared entity would NOT merge them: topic, not
    identity.)"""
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn on Zorptown",
                metrics={"entities": ["zorptown"]}),
        _packet("p2", "@marnteller", "tiktok", text="Marn short on Zorptown",
                metrics={"entities": ["zorptown"]},
                source_url="https://www.youtube.com/watch?v=Tranz12345"),
        _packet("p3", "Marn Daily", "instagram", text="Marn daily repost",
                source_url="https://www.youtube.com/watch?v=Tranz12345"),
    ]
    identities = resolve_creators(packets)
    assert len(identities) == 1
    identity = next(iter(identities.values()))
    assert len(identity.evidence) == 2
    signals = {e["signal"] for e in identity.evidence}
    assert signals == {"same_normalized_handle", "cross_post"}


def test_blank_handle_packets_skipped():
    packets = [
        _packet("p1", "", "youtube", text="no handle here"),
        _packet("p2", "Quix Vale", "youtube", text="Quix solo clip"),
    ]
    identities = resolve_creators(packets)
    assert list(identities) == ["quixvale"]


def test_canonical_id_is_biggest_group():
    """Two groups merge on a cross-post; the group with more packets
    wins the canonical id."""
    packets = [
        _packet("p1", "Marn Teller", "youtube", text="Marn one",
                source_url="https://www.youtube.com/watch?v=BigGroup1"),
        _packet("p2", "Marn Teller", "youtube", text="Marn two",
                source_url="https://www.youtube.com/watch?v=BigGroup1"),
        _packet("p3", "Marn Shorts", "tiktok", text="Marn short",
                source_url="https://www.youtube.com/watch?v=BigGroup1"),
    ]
    identities = resolve_creators(packets)
    assert list(identities) == ["marnteller"]


# --- attach_aliases --------------------------------------------------------------

def test_attach_aliases_populates_nodes_via_add_alias():
    packets = [
        _packet("p1", "Quix Vale", "youtube", text="Quix Vale roasts Zorptown"),
        _packet("p2", "@quixvale", "tiktok", text="Quix Vale replies"),
        _packet("p3", "QuixVale", "instagram", text="Quix Vale scenes"),
        _packet("p4", "Bex Loran", "youtube", text="Bex solo clip"),
    ]
    identities = resolve_creators(packets)
    graph = LivingGraph()
    report = attach_aliases(graph, identities)
    assert report == {"identities": 2, "nodes": 2, "aliases_attached": 4}
    quix = graph.nodes["quixvale"]
    assert isinstance(quix, GraphNode)
    assert quix.aliases == {
        "youtube": "Quix Vale",
        "tiktok": "@quixvale",
        "instagram": "QuixVale",
    }
    assert graph.nodes["bexloran"].aliases == {"youtube": "Bex Loran"}


def test_attach_aliases_keeps_existing_node_state():
    """attach_aliases reuses a node that already exists under the
    canonical id instead of replacing it."""
    graph = LivingGraph()
    graph.add_node(GraphNode(node_id="quixvale", canonical_name="Quix Vale",
                             state="active", last_seen_at=T0))
    identities = {
        "quixvale": CreatorIdentity(
            canonical_id="quixvale",
            aliases={"youtube": {"Quix Vale"}, "tiktok": {"@quixvale"}},
            evidence=[{"signal": "same_normalized_handle", "detail": "x"}],
            platforms={"youtube", "tiktok"},
        )
    }
    attach_aliases(graph, identities)
    node = graph.nodes["quixvale"]
    assert node.state == "active"
    assert node.aliases == {"youtube": "Quix Vale", "tiktok": "@quixvale"}


# --- regression: non-list metrics shapes (live-store crash 2026-12-06) ---------

def test_int_comment_count_and_int_entities_do_not_crash():
    """Live store: all 30 IG packets carry metrics["comments"] as an INT
    comment count (instaloader post.comments), which crashed
    run_gates_stage with TypeError: 'int' object is not iterable.
    A count carries no author/text, so it must be ignored — and must
    never merge two creators. Same guard for a non-list entities value."""
    packets = [
        _packet("p1", "@quixvale", "instagram", "Quix Vale vlog",
                metrics={"comments": 58, "entities": 5}),
        _packet("p2", "@quixvale", "tiktok", "Quix Vale clip",
                metrics={"comments": 104}),
        _packet("p3", "Marn Teller", "youtube", "Marn Teller reacts",
                metrics={"comments": 58}),
    ]
    identities = resolve_creators(packets)
    assert set(identities) == {"quixvale", "marnteller"}
    assert identities["quixvale"].platforms == {"instagram", "tiktok"}
    assert identities["marnteller"].platforms == {"youtube"}
    assert identities["marnteller"].evidence == []
