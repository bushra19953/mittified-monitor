"""Curated creator aliases — human-verified alias groups (second brain
decision, 2026-12-06).

SOURCE: Table data.csv, transcribed verbatim. This table is the curated
authority that ``identity.py`` says "does not exist yet": machine evidence
alone cannot merge spelling variants (Rajab Butt's "@raajabbutt1" /
"rajabbutt94" / "RajabButt.pk" share no normalized handle and no
cross-post), so these groups are the ONLY way those spellings become one
person. Do not alter, add, or merge anything beyond the table — a new
alias enters here only by a fresh human decision, never by inference.

WHAT IS A PERSON GROUP (merges) vs A LINK (does not merge):

- Person groups (``CURATED_GROUPS``): every listed alias IS the same
  person. ``resolve_alias`` maps any of them to the one canonical id,
  and ``merge_with_machine_identities`` folds machine-resolved
  identities into that canonical id.
- Linked family (``LINKED_FAMILY``): basilmaaz / kamilmaaz / sabamaaz
  are Maaz Safder's family, NOT Maaz Safder. They resolve to NOTHING
  (``resolve_alias`` returns ``None``) and are reported only through
  ``linked_family_for`` / ``linked_relations`` — never as group members.
- Channel link (``CHANNEL_LINKS``): "@sistrology" is a channel/group,
  NOT a person, so it is NOT an alias of Iqra Kanwal. Iqra Kanwal is a
  one-alias person group ("iqra kanwal"); sistrology is a separate
  channel link reported through ``channel_links_for`` /
  ``linked_relations`` — never a person merge.

Invariants enforced at import (a contradictory table fails loudly
instead of silently merging the wrong people):

- every normalized alias belongs to exactly one group;
- every group's canonical id is itself one of its listed aliases
  (``normalize_handle(display_name)``);
- no linked-family member and no channel target resolves as a person
  alias (they must stay OUT of ``ALIAS_TO_CANONICAL``).

READ-ONLY neighbours: this module reuses ``identity.normalize_handle``
and ``identity.CreatorIdentity`` but never edits ``identity.py``,
``graph.py``, or ``gates.py``. Wiring is the caller's job — see
``merge_with_machine_identities`` and the wiring note at the bottom.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .identity import CreatorIdentity, normalize_handle

# --- data ---------------------------------------------------------------------

@dataclass(frozen=True)
class CuratedGroup:
    """One real person and every curated spelling of their name/handle.

    ``canonical_id`` is ``normalize_handle(display_name)`` and is itself
    one of the listed aliases, so it is stable and resolvable.
    ``aliases`` are the raw strings exactly as given in Table data.csv.
    """
    canonical_id: str
    display_name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class LinkedRelation:
    """A NON-merge relation: reported separately, never a group member.

    ``kind`` is ``"linked_family"`` (a relative, not the same person) or
    ``"channel"`` (a channel/group, not a person). ``target_id`` is the
    normalized id of the related handle; ``target_raw`` is the string as
    given in the table.
    """
    kind: str  # "linked_family" | "channel"
    person_canonical_id: str
    person_display: str
    target_raw: str
    target_id: str
    note: str = ""


CURATED_GROUPS: tuple[CuratedGroup, ...] = (
    CuratedGroup(
        canonical_id="rajabbutt",
        display_name="Rajab Butt",
        aliases=("@rajabbutt94", "rajab.butt94", "rajabbutt", "rajab"),
    ),
    CuratedGroup(
        canonical_id="duckybhai",
        display_name="Ducky Bhai",
        aliases=("@duckybhai", "duckybhai", "duckybhi", "ducky"),
    ),
    CuratedGroup(
        canonical_id="shahmeerabbasshah",
        display_name="Shahmeer Abbas Shah",
        aliases=("shahmeer abbas shah", "shahmeer", "shahmer", "shahmeershah"),
    ),
    CuratedGroup(
        canonical_id="maazsafder",
        display_name="Maaz Safder",
        aliases=("@maazsafderworld", "maazsafderworld", "maazsafder", "maaz"),
    ),
    CuratedGroup(
        canonical_id="shehrmaindihat",
        display_name="Shehr Main Dihat",
        aliases=("shehr main dihat", "shehr main dehat", "shehrmaindihat"),
    ),
    CuratedGroup(
        canonical_id="botajatt",
        display_name="Bota Jatt",
        aliases=("bota jatt", "bota jutt"),
    ),
    CuratedGroup(
        canonical_id="nadeemnaniwala",
        display_name="Nadeem Nani Wala",
        aliases=("nadeem nani wala", "nadeem mubarak"),
    ),
    CuratedGroup(
        canonical_id="badlabrother",
        display_name="Badla Brother",
        aliases=("badla brother", "@badlaabrother"),
    ),
    # Iqra Kanwal is the person; "@sistrology" is her channel, NOT an
    # alias of her — it lives in CHANNEL_LINKS below, not here.
    CuratedGroup(
        canonical_id="iqrakanwal",
        display_name="Iqra Kanwal",
        aliases=("iqra kanwal",),
    ),
)

# Linked family — Maaz Safder's relatives. NOT Maaz Safder: they must
# never merge into his group, so they are relations, not members.
LINKED_FAMILY: tuple[LinkedRelation, ...] = tuple(
    LinkedRelation(
        kind="linked_family",
        person_canonical_id="maazsafder",
        person_display="Maaz Safder",
        target_raw=raw,
        target_id=normalize_handle(raw),
        note="Linked family of Maaz Safder — never the same person.",
    )
    for raw in ("basilmaaz", "kamilmaaz", "sabamaaz")
)

# Channel link — sistrology is a channel/group, NOT a person, so it is
# NOT an alias of Iqra Kanwal. One link, person -> channel.
CHANNEL_LINKS: tuple[LinkedRelation, ...] = (
    LinkedRelation(
        kind="channel",
        person_canonical_id="iqrakanwal",
        person_display="Iqra Kanwal",
        target_raw="@sistrology",
        target_id=normalize_handle("@sistrology"),
        note="Sistrology is a channel/group, not a person — channel link, not a person merge.",
    ),
)


# --- index (built once, validated at import) ----------------------------------

def _build_alias_index() -> dict[str, str]:
    """{normalized alias -> canonical_id} for every listed alias.

    Raises ValueError on a contradictory table: a normalized alias in
    two groups, a blank alias, or a canonical id that is not itself a
    listed alias.
    """
    index: dict[str, str] = {}
    for group in CURATED_GROUPS:
        normalized_aliases = {normalize_handle(raw) for raw in group.aliases}
        if "" in normalized_aliases:
            raise ValueError(f"curated group {group.canonical_id!r} has a blank alias")
        if group.canonical_id not in normalized_aliases:
            raise ValueError(
                f"curated group {group.canonical_id!r}: canonical id is not "
                f"one of its listed aliases {sorted(group.aliases)!r}"
            )
        if normalize_handle(group.display_name) != group.canonical_id:
            raise ValueError(
                f"curated group {group.canonical_id!r}: canonical id is not "
                f"normalize_handle({group.display_name!r})"
            )
        for normalized in normalized_aliases:
            owner = index.setdefault(normalized, group.canonical_id)
            if owner != group.canonical_id:
                raise ValueError(
                    f"curated alias {normalized!r} belongs to both "
                    f"{owner!r} and {group.canonical_id!r}"
                )
    # Non-merge invariant: no linked-family member and no channel target
    # may resolve as a person alias.
    for relation in LINKED_FAMILY + CHANNEL_LINKS:
        if relation.target_id in index:
            raise ValueError(
                f"linked {relation.kind} target {relation.target_id!r} "
                f"collides with person group {index[relation.target_id]!r} — "
                "a link must never also be a person alias"
            )
    return index


ALIAS_TO_CANONICAL: dict[str, str] = _build_alias_index()


# --- resolution ---------------------------------------------------------------

def resolve_alias(handle: str) -> str | None:
    """Canonical id for a listed alias, or ``None`` when it is not one.

    Matching uses ``identity.normalize_handle`` semantics, so case,
    a leading '@', and separators (space, '_', '.', '-') are all
    ignored: "@Rajab.Butt94", "RAJAB BUTT" and "rajabbutt94" all resolve
    to ``"rajabbutt"``. Linked-family members (basilmaaz, kamilmaaz,
    sabamaaz) and the sistrology channel resolve to ``None`` by design —
    they are links, not aliases; see ``linked_relations``.
    """
    if not handle:
        return None
    return ALIAS_TO_CANONICAL.get(normalize_handle(handle))


def is_curated_alias(handle: str) -> bool:
    """True when ``handle`` is a listed alias of some curated group."""
    return resolve_alias(handle) is not None


def curated_groups() -> list[CuratedGroup]:
    """All person groups, in table order (a copy — the table is fixed)."""
    return list(CURATED_GROUPS)


def group_for(canonical_id: str) -> CuratedGroup | None:
    """The person group for a canonical id, or ``None`` when unknown."""
    for group in CURATED_GROUPS:
        if group.canonical_id == canonical_id:
            return group
    return None


# --- linked relations (reported separately — never merges) --------------------

def linked_relations(kind: str | None = None) -> list[LinkedRelation]:
    """Every non-merge relation, optionally filtered by kind.

    ``kind`` is ``"linked_family"``, ``"channel"``, or ``None`` for both.
    These are the ONLY place linked-family members and the sistrology
    channel appear — they are absent from ``ALIAS_TO_CANONICAL`` and
    from every person group.
    """
    relations = list(LINKED_FAMILY + CHANNEL_LINKS)
    if kind is not None:
        relations = [r for r in relations if r.kind == kind]
    return relations


def linked_family_for(canonical_id: str) -> tuple[str, ...]:
    """Normalized ids of the linked-family members of one person.

    ``linked_family_for("maazsafder")`` is
    ``("basilmaaz", "kamilmaaz", "sabamaaz")``; anyone else is ``()``.
    Family members are relatives, not the same person — none of them
    resolves through ``resolve_alias``.
    """
    return tuple(
        r.target_id for r in LINKED_FAMILY
        if r.person_canonical_id == canonical_id
    )


def channel_links_for(canonical_id: str) -> tuple[str, ...]:
    """Normalized ids of the channels/groups linked to one person.

    ``channel_links_for("iqrakanwal")`` is ``("sistrology",)``; anyone
    else is ``()``. A channel is a group, not a person — it never
    resolves through ``resolve_alias`` and never merges.
    """
    return tuple(
        r.target_id for r in CHANNEL_LINKS
        if r.person_canonical_id == canonical_id
    )


# --- identities (wiring surface) ----------------------------------------------

def curated_identities() -> dict[str, CreatorIdentity]:
    """One ``CreatorIdentity`` per curated group, keyed by canonical id.

    Evidence is a single ``{"signal": "curated_alias", ...}`` entry
    naming the group — the human-table provenance for the merge, as
    opposed to identity.py's machine signals (``same_normalized_handle``,
    ``cross_post``). Aliases are recorded under the pseudo-platform
    ``"curated"``: that key is provenance, not a real platform — it
    records which spellings the table vouches for, and no packet ever
    carries platform ``"curated"``, so it can never mis-route a packet
    lookup in ``group_to_canonical_map``.
    """
    identities: dict[str, CreatorIdentity] = {}
    for group in CURATED_GROUPS:
        identities[group.canonical_id] = CreatorIdentity(
            canonical_id=group.canonical_id,
            aliases={"curated": set(group.aliases)},
            evidence=[{
                "signal": "curated_alias",
                "detail": (
                    f"curated alias group {group.display_name!r}: "
                    f"{sorted(group.aliases)}"
                ),
            }],
            platforms={"curated"},
        )
    return identities


def merge_with_machine_identities(
    identities: dict[str, CreatorIdentity] | None,
    materialize_curated_only: bool = True,
) -> tuple[dict[str, CreatorIdentity], dict]:
    """Fold machine-resolved identities into the curated groups.

    A machine identity merges into a curated group when its canonical
    id, or any raw handle in its aliases, normalizes to one of the
    group's listed aliases (e.g. machine identity ``"rajabbutt94"``
    folds into curated ``"rajabbutt"``; machine identity ``"duckybhai"``
    is already the curated canonical id). The merged identity keeps
    the curated canonical id, the union of the machine aliases and the
    full curated alias set (under ``"curated"``), and the machine
    evidence plus a ``curated_alias`` entry. Curated groups with no
    machine identity are added as standalone identities (from
    ``curated_identities``), so the canonical node exists even before
    any packet carries that spelling. Machine identities matching no
    group pass through unchanged.

    ``materialize_curated_only`` (default True) controls that last
    step. Pass False when the caller must only ever see identities
    backed by real packets — the graph stage does, or an empty store
    would sprout one node per curated group with no packets behind
    them. Merging of identities that DO exist is unaffected either
    way.

    A machine identity matching TWO groups (possible only if machine
    evidence already merged two curated spellings, e.g. via a
    cross-post) is a data anomaly: it is left unmerged and listed in
    ``report["conflicts"]`` rather than guessed — a human decides.

    Returns ``(merged_identities, report)`` where report is
    ``{"merged": [...], "passed_through": [...], "conflicts": [...],
    "curated_only": [...]}`` (all sorted canonical ids).
    """
    merged: dict[str, CreatorIdentity] = {}
    report: dict[str, list[str]] = {
        "merged": [],
        "passed_through": [],
        "conflicts": [],
        "curated_only": [],
    }
    absorbed: set[str] = set()

    for canonical_id, identity in (identities or {}).items():
        targets: set[str] = set()
        if resolve_alias(canonical_id) is not None:
            targets.add(resolve_alias(canonical_id))  # type: ignore[arg-type]
        for handles in (identity.aliases or {}).values():
            for raw in handles:
                target = resolve_alias(str(raw))
                if target is not None:
                    targets.add(target)
        if not targets:
            merged[canonical_id] = identity
            report["passed_through"].append(canonical_id)
        elif len(targets) > 1:
            merged[canonical_id] = identity
            report["conflicts"].append(canonical_id)
        else:
            target = next(iter(targets))
            group = group_for(target)
            assert group is not None  # resolve_alias only returns group ids
            aliases: dict[str, set[str]] = {
                platform: set(handles)
                for platform, handles in (identity.aliases or {}).items()
            }
            aliases.setdefault("curated", set()).update(group.aliases)
            platforms = set(identity.platforms or set()) | {"curated"}
            evidence = [dict(entry) for entry in (identity.evidence or [])]
            evidence.append({
                "signal": "curated_alias",
                "detail": (
                    f"machine identity {canonical_id!r} folded into curated "
                    f"group {group.display_name!r} ({target!r})"
                ),
            })
            merged[target] = CreatorIdentity(
                canonical_id=target,
                aliases=aliases,
                evidence=evidence,
                platforms=platforms,
            )
            absorbed.add(target)
            report["merged"].append(target)

    if materialize_curated_only:
        for group in CURATED_GROUPS:
            if group.canonical_id not in merged:
                merged[group.canonical_id] = curated_identities()[group.canonical_id]
                report["curated_only"].append(group.canonical_id)

    for key in report:
        report[key] = sorted(report[key])
    return merged, report


# --- wiring note (for the parent / s03 coordinator) ---------------------------
# READY-TO-WIRE — no production file was touched by this module. The
# wiring call belongs in graph.run_graph_stage, right after the existing
#     identities = resolve_creators(parsed)
# line, BEFORE attach_aliases / migrate_nodes_to_identities:
#
#     from s03_graph.curated_aliases import merge_with_machine_identities
#     identities, curated_report = merge_with_machine_identities(identities)
#
# Everything downstream is unchanged: attach_aliases(graph, identities)
# creates one canonical node per merged identity, group_to_canonical_map
# routes packets to it, and migrate_nodes_to_identities folds stored
# raw-handle nodes into it. The merged identity's evidence carries the
# "curated_alias" entry, so the snapshot's identity_evidence records
# the human-table provenance. Linked-family members and the sistrology
# channel need NO wiring: they resolve to None and appear only in
# linked_relations(), which downstream stages (s04 recruitment) can
# read when they want "related but not the same person" edges.
