"""Tests for curated_aliases.py — the human-verified alias table.

These strings ARE the deliverable: the curated groups transcribed from
Table data.csv (second brain decision, 2026-12-06). They are public
creator names/handles from that table, not scraped personal data, and
the tests assert the table verbatim — every alias of every group
resolves to exactly one canonical node, the Maaz family members do NOT
merge into Maaz Safder, and sistrology is a channel link, not a person
merge. No network, no live data.
"""

import pytest

from mittified_monitor.core.models import AssetPacket
from s03_graph.curated_aliases import (
    ALIAS_TO_CANONICAL,
    CHANNEL_LINKS,
    CURATED_GROUPS,
    LINKED_FAMILY,
    channel_links_for,
    curated_groups,
    curated_identities,
    group_for,
    is_curated_alias,
    linked_family_for,
    linked_relations,
    merge_with_machine_identities,
    resolve_alias,
)
from s03_graph.graph import LivingGraph
from s03_graph.identity import attach_aliases, resolve_creators

T0 = "2026-12-06T00:00:00+00:00"


def _packet(pid, handle, platform, url=None):
    return AssetPacket(
        packet_id=pid,
        source_url=url or f"https://example.invalid/{pid}",
        captured_at=T0,
        creator_handle=handle,
        platform=platform,
        kind="clip",
        text="",
        metrics={},
    )


# --- the table, verbatim --------------------------------------------------------

EXPECTED_GROUPS = {
    "rajabbutt": ("@rajabbutt94", "rajab.butt94", "rajabbutt", "rajab"),
    "duckybhai": ("@duckybhai", "duckybhai", "duckybhi", "ducky"),
    "shahmeerabbasshah": ("shahmeer abbas shah", "shahmeer", "shahmer", "shahmeershah"),
    "maazsafder": ("@maazsafderworld", "maazsafderworld", "maazsafder", "maaz"),
    "shehrmaindihat": ("shehr main dihat", "shehr main dehat", "shehrmaindihat"),
    "botajatt": ("bota jatt", "bota jutt"),
    "nadeemnaniwala": ("nadeem nani wala", "nadeem mubarak"),
    "badlabrother": ("badla brother", "@badlaabrother"),
    "iqrakanwal": ("iqra kanwal",),
}


def test_table_is_exactly_the_nine_given_groups():
    """No group added, dropped, or altered beyond the Table data.csv list."""
    assert {g.canonical_id for g in CURATED_GROUPS} == set(EXPECTED_GROUPS)
    assert len(CURATED_GROUPS) == 9
    for group in CURATED_GROUPS:
        assert tuple(group.aliases) == EXPECTED_GROUPS[group.canonical_id]


@pytest.mark.parametrize(
    "canonical_id,aliases",
    sorted(EXPECTED_GROUPS.items()),
)
def test_each_group_resolves_to_exactly_one_canonical_node(canonical_id, aliases):
    """Every listed alias of a group resolves to that group's one id."""
    resolved = {resolve_alias(raw) for raw in aliases}
    assert resolved == {canonical_id}
    # The canonical id itself is a listed alias, so it resolves to itself.
    assert resolve_alias(canonical_id) == canonical_id
    # group_for agrees, and the group carries exactly these aliases.
    assert group_for(canonical_id).aliases == aliases


@pytest.mark.parametrize(
    "variant,canonical_id",
    [
        ("@Rajab.Butt94", "rajabbutt"),   # leading @ + case + separator
        ("RAJAB BUTT", "rajabbutt"),      # case + spaces
        ("RajabButt", "rajabbutt"),       # no separator at all
        ("@DUCKYBHAI", "duckybhai"),
        ("Ducky_Bhai", "duckybhai"),
        ("ducky-bhi", "duckybhai"),       # hyphen separator, spelling variant
        ("Shahmeer Abbas Shah", "shahmeerabbasshah"),
        ("@shahmeer", "shahmeerabbasshah"),
        ("SHAHMER", "shahmeerabbasshah"),
        ("Maaz_Safder", "maazsafder"),
        ("@maazsafderworld", "maazsafder"),
        ("Shehr Main Dihat", "shehrmaindihat"),
        ("shehr-main-dehat", "shehrmaindihat"),
        ("BOTA JUTT", "botajatt"),
        ("Nadeem Mubarak", "nadeemnaniwala"),
        ("@BADLAABROTHER", "badlabrother"),
        ("Iqra Kanwal", "iqrakanwal"),
    ],
)
def test_resolve_uses_normalize_handle_semantics(variant, canonical_id):
    """Case, '@', and separators are ignored — normalize_handle rules."""
    assert resolve_alias(variant) == canonical_id
    assert is_curated_alias(variant)


def test_alias_index_is_disjoint_across_groups():
    """No normalized alias belongs to two groups — one canonical per alias."""
    seen: dict[str, str] = {}
    for group in CURATED_GROUPS:
        for raw in group.aliases:
            from s03_graph.identity import normalize_handle

            normalized = normalize_handle(raw)
            # Two raw spellings may share one normalized key inside ONE
            # group ("@rajabbutt94" and "rajab.butt94" both normalize to
            # "rajabbutt94"); a collision across DIFFERENT groups is the
            # failure. Same-group duplicates are fine.
            assert seen.get(normalized, group.canonical_id) == group.canonical_id, (
                f"{normalized!r} in both {seen.get(normalized)!r} "
                f"and {group.canonical_id!r}"
            )
            seen[normalized] = group.canonical_id
    assert seen == ALIAS_TO_CANONICAL
    # Distinct normalized keys: 26 raw aliases, but 4 pairs share one
    # key inside their group ("@rajabbutt94"/"rajab.butt94",
    # "@duckybhai"/"duckybhai", "@maazsafderworld"/"maazsafderworld",
    # "shehr main dihat"/"shehrmaindihat"), so 22.
    assert len(ALIAS_TO_CANONICAL) == 22


def test_unknown_and_blank_resolve_to_none():
    assert resolve_alias("quixvale") is None
    assert resolve_alias("@raajabbutt1") is None  # spelling variant NOT in the table
    assert resolve_alias("RajabButt.pk") is None  # likewise — machine evidence only
    assert resolve_alias("") is None
    assert resolve_alias("   ") is None
    assert resolve_alias("@") is None
    assert not is_curated_alias("quixvale")


# --- Maaz family: linked, never merged -----------------------------------------

def test_maaz_family_members_do_not_merge():
    """basilmaaz / kamilmaaz / sabamaaz are family, NOT Maaz Safder."""
    for member in ("basilmaaz", "kamilmaaz", "sabamaaz"):
        assert resolve_alias(member) is None
        assert resolve_alias(f"@{member}") is None
        assert resolve_alias(member.upper()) is None
        assert not is_curated_alias(member)
    # ...and they are absent from every person group.
    for group in CURATED_GROUPS:
        for member in ("basilmaaz", "kamilmaaz", "sabamaaz"):
            assert member not in {a.lower() for a in group.aliases}
    # The family itself is still reported, separately.
    assert linked_family_for("maazsafder") == ("basilmaaz", "kamilmaaz", "sabamaaz")
    assert linked_family_for("duckybhai") == ()
    assert {r.target_id for r in LINKED_FAMILY} == {
        "basilmaaz", "kamilmaaz", "sabamaaz",
    }
    assert all(r.kind == "linked_family" for r in LINKED_FAMILY)
    assert all(r.person_canonical_id == "maazsafder" for r in LINKED_FAMILY)
    # "maaz" itself still resolves to Maaz Safder — only the relatives stay out.
    assert resolve_alias("maaz") == "maazsafder"


# --- Sistrology: channel link, not a person merge ------------------------------

def test_sistrology_is_channel_link_not_person_merge():
    """@sistrology is a channel/group — it never resolves as a person."""
    assert resolve_alias("@sistrology") is None
    assert resolve_alias("sistrology") is None
    assert not is_curated_alias("@sistrology")
    # It is absent from every person group and from the alias index.
    for group in CURATED_GROUPS:
        assert "sistrology" not in {
            a.lower().lstrip("@") for a in group.aliases
        }
    assert "sistrology" not in ALIAS_TO_CANONICAL
    # The person side still resolves: Iqra Kanwal is her own group.
    assert resolve_alias("iqra kanwal") == "iqrakanwal"
    assert resolve_alias("@iqrakanwal") == "iqrakanwal"
    # ...and the channel is reported as a link, separately.
    assert channel_links_for("iqrakanwal") == ("sistrology",)
    assert channel_links_for("maazsafder") == ()
    assert len(CHANNEL_LINKS) == 1
    assert CHANNEL_LINKS[0].kind == "channel"
    assert CHANNEL_LINKS[0].person_canonical_id == "iqrakanwal"
    assert CHANNEL_LINKS[0].target_id == "sistrology"


def test_linked_relations_reported_separately_and_never_resolve():
    """Every link target is reported via linked_relations — and none resolves."""
    relations = linked_relations()
    assert len(relations) == 4  # 3 family + 1 channel
    assert {r.kind for r in relations} == {"linked_family", "channel"}
    assert [r.target_id for r in linked_relations("linked_family")] == [
        "basilmaaz", "kamilmaaz", "sabamaaz",
    ]
    assert [r.target_id for r in linked_relations("channel")] == ["sistrology"]
    for relation in relations:
        assert resolve_alias(relation.target_raw) is None
        assert relation.target_id not in ALIAS_TO_CANONICAL


# --- identities + graph wiring surface -----------------------------------------

def test_curated_identities_one_per_group_with_curated_evidence():
    identities = curated_identities()
    assert set(identities) == set(EXPECTED_GROUPS)
    for canonical_id, identity in identities.items():
        assert identity.canonical_id == canonical_id
        assert identity.aliases["curated"] == set(EXPECTED_GROUPS[canonical_id])
        assert identity.evidence == [
            {
                "signal": "curated_alias",
                "detail": (
                    f"curated alias group "
                    f"{group_for(canonical_id).display_name!r}: "
                    f"{sorted(EXPECTED_GROUPS[canonical_id])}"
                ),
            }
        ]


def test_attach_curated_identities_creates_one_node_per_group():
    """One canonical graph node per group — no alias becomes its own node."""
    graph = LivingGraph()
    report = attach_aliases(graph, curated_identities())
    assert report["identities"] == 9
    assert set(graph.nodes) == set(EXPECTED_GROUPS)
    assert len(graph.nodes) == 9
    for canonical_id, node in graph.nodes.items():
        assert node.node_id == canonical_id
        # The curated spellings land as the node's aliases, not as nodes.
        assert node.aliases["curated"] in EXPECTED_GROUPS[canonical_id]


def test_merge_with_machine_identities_folds_spellings_and_keeps_rest():
    """Machine identity 'rajabbutt94' folds into 'rajabbutt'; the
    unlisted spelling '@raajabbutt1' and an unrelated identity pass
    through untouched; curated-only groups are added standalone."""
    packets = [
        _packet("p1", "rajabbutt94", "x"),
        _packet("p2", "@raajabbutt1", "tiktok"),
        _packet("p3", "@duckybhai", "instagram"),
        _packet("p4", "duckybhai", "tiktok"),
        _packet("p5", "Quix Vale", "youtube"),
    ]
    machine = resolve_creators(packets)
    assert set(machine) == {"rajabbutt94", "raajabbutt1", "duckybhai", "quixvale"}

    merged, report = merge_with_machine_identities(machine)

    # rajabbutt94 folded into the curated canonical id; duckybhai (already
    # canonical) absorbed its machine identity; the rest pass through.
    assert report["merged"] == ["duckybhai", "rajabbutt"]
    assert report["passed_through"] == ["quixvale", "raajabbutt1"]
    assert report["conflicts"] == []
    assert report["curated_only"] == [
        "badlabrother",
        "botajatt",
        "iqrakanwal",
        "maazsafder",
        "nadeemnaniwala",
        "shahmeerabbasshah",
        "shehrmaindihat",
    ]
    assert "rajabbutt94" not in merged  # folded, not duplicated
    assert "raajabbutt1" in merged  # unlisted spelling stays its own identity

    rajab = merged["rajabbutt"]
    assert rajab.aliases["x"] == {"rajabbutt94"}  # machine alias kept
    assert rajab.aliases["curated"] == set(EXPECTED_GROUPS["rajabbutt"])
    assert any(
        e["signal"] == "curated_alias" for e in rajab.evidence
    )
    ducky = merged["duckybhai"]
    assert ducky.aliases["instagram"] == {"@duckybhai"}
    assert ducky.aliases["tiktok"] == {"duckybhai"}
    assert ducky.aliases["curated"] == set(EXPECTED_GROUPS["duckybhai"])

    # One canonical node per merged identity, via the existing attach path.
    graph = LivingGraph()
    attach_aliases(graph, merged)
    assert "rajabbutt" in graph.nodes
    assert "rajabbutt94" not in graph.nodes
    assert "raajabbutt1" in graph.nodes  # still its own node, by design
    assert len(graph.nodes) == len(merged)


def test_merge_with_no_machine_identities_is_just_the_table():
    merged, report = merge_with_machine_identities({})
    assert set(merged) == set(EXPECTED_GROUPS)
    assert report == {
        "merged": [],
        "passed_through": [],
        "conflicts": [],
        "curated_only": sorted(EXPECTED_GROUPS),
    }
    merged_none, _ = merge_with_machine_identities(None)
    assert set(merged_none) == set(EXPECTED_GROUPS)


def test_curated_groups_returns_a_copy():
    groups = curated_groups()
    assert len(groups) == 9
    groups.pop()
    assert len(curated_groups()) == 9
