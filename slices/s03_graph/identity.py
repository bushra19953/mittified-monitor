"""Creator-identity resolution — cross-platform alias merging (task 35).

THE GAP: graph nodes are keyed by raw handle string, so the same person
is split — YouTube "Mitti Fied" and Instagram "@mittified" land as
different nodes, and only an exact string match ever links two platforms.

BASELINE (read-only audit, snapshot 2026-12-06 10:14 PKT, 2,820 packets):
the store's normalized cross-platform groups are exactly three —
duckybhai (IG + TikTok "@duckybhai", X "duckybhai"), mittified (IG
"@mittified" + YT "Mitti Fied") and soomrosays (IG "@soomrosays" + YT
"Soomro Says"). There is NO packet with creator_handle "Ducky Bhai" on
YouTube: the "Ducky Bhai" graph node is mention-derived (194 packets
mention it in text), as are "@DUCKYBHAI" and "Rajab Butt". Mention-derived
nodes are NOT packets, so ``resolve_creators`` cannot merge them — folding
mention nodes into identities is the s07 wiring worker's call, not this
module's. Spelling variants that do not normalize together (Rajab Butt:
"@raajabbutt1" TikTok vs "rajabbutt94" X vs "RajabButt.pk" FB — double-a
vs single-a) need entity/title evidence to merge; normalization alone
must not merge them.

This module resolves packets into one ``CreatorIdentity`` per real person
and populates ``GraphNode.aliases`` through the existing ``add_alias``
path, so a second worker can wire it into s07 against this interface.

Merge rule: two handle-groups merge ONLY on a concrete identity
signal — something that says WHO the creator is, not what the packets
are about:

  (a) same_normalized_handle — the same normalized handle on 2+ platforms.
  (d) cross_post — the same video id (or identical source URL) on both
      handles' packets, across platforms.

Shared entities, title overlap, and comment overlap are NOT merge
signals. Live-data proof (2026-12-06): with entities attached, those
topic signals collapsed the whole store into ONE 8-platform identity
("thepakistanexperience", ~200 handles — Ducky, Mittified, Soomro,
Dawn, random Reddit users). Two different creators covering the same
story share entities ("duckybhai" is an entity in news packets ABOUT
Ducky), share title words, and share commenters; union-find is
transitive, so one bad merge swallows the store. Spelling variants
with no handle equality and no cross-post (Rajab Butt's @raajabbutt1 /
rajabbutt94 / RajabButt.pk) stay separate identities on machine
evidence alone; merging them needs a human-curated alias list, which
does not exist yet.

An identity with no cross-platform merge is still returned
(single-platform, ``evidence`` empty).

metrics["comments"] shape: adapters also write it as an INT comment
count (instaloader ``post.comments``) — a count carries no author or
text, so it is ignored, never iterated (it crashed the gates stage on
the live store, 2026-12-06: all 30 IG packets carry an int count).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

from mittified_monitor.core.models import GraphNode

# --- normalization -----------------------------------------------------------

_SEPARATORS = re.compile(r"[\s_.\-]+")
_TOKEN = re.compile(r"[a-z0-9]+")


def normalize_handle(handle: str) -> str:
    """Canonical handle key: strip a leading '@', case-fold, remove every
    separator (space, '_', '.', '-').

    "Ducky Bhai", "@duckybhai" and "DuckyBhai" all become "duckybhai".
    Empty / blank input normalizes to "".
    """
    if not handle:
        return ""
    cleaned = handle.strip().lstrip("@").strip()
    return _SEPARATORS.sub("", cleaned.casefold())


def _video_ref(source_url: str) -> str | None:
    """A platform-namespaced video reference for one source URL, e.g.
    ``"youtube:abc123"`` or ``"tiktok:7482910"`` — or ``None`` when the
    URL carries no recognizable video id.

    Ids are namespaced by host family, so a YouTube ``v=`` id can never
    equal a TikTok numeric id; the same video linked from two packets
    (same id, same family) is what signal (d) matches on. An identical
    full URL also matches, via ``_same_url``.
    """
    if not source_url:
        return None
    try:
        parsed = urlparse(source_url.strip())
    except ValueError:
        return None
    host = (parsed.netloc or "").lower().lstrip("www.")
    path = parsed.path or ""
    if "youtube.com" in host or "youtu.be" in host:
        query = parse_qs(parsed.query or "")
        vid = (query.get("v") or [None])[0]
        if not vid:
            m = re.search(r"/(?:shorts|embed|live)/([^/?#]+)", path)
            vid = m.group(1) if m else path.strip("/").split("/")[0] or None
        return f"youtube:{vid}" if vid else None
    if "tiktok.com" in host:
        m = re.search(r"/video/(\d+)", path)
        return f"tiktok:{m.group(1)}" if m else None
    if "instagram.com" in host:
        m = re.search(r"/(?:reel|p|tv)/([^/?#]+)", path)
        return f"instagram:{m.group(1)}" if m else None
    return None


def _same_url(a: str, b: str) -> bool:
    """Identical source URLs (trailing slash ignored) — a cross-post
    even when no video id could be extracted."""
    if not a or not b:
        return False
    return a.strip().rstrip("/") == b.strip().rstrip("/")


# --- identity -----------------------------------------------------------------


@dataclass
class CreatorIdentity:
    """One real person, resolved from packets across platforms.

    ``canonical_id`` is the normalized key (most-packeted handle group,
    ties broken by smallest normalized handle, so it is deterministic).
    ``aliases`` maps platform -> raw handles exactly as seen in packets.
    ``evidence`` holds one ``{"signal": ..., "detail": ...}`` entry per
    merge that built this identity; a single-platform identity has
    ``evidence == []``.
    """
    canonical_id: str
    aliases: dict[str, set[str]] = field(default_factory=dict)
    evidence: list[dict] = field(default_factory=list)
    platforms: set[str] = field(default_factory=set)


class _HandleGroup:
    """Packets sharing one (platform, normalized handle) — the unit that
    merges into an identity. A group never merges with itself."""

    def __init__(self, platform: str, normalized: str) -> None:
        self.platform = platform
        self.normalized = normalized
        self.raw_handles: set[str] = set()
        self.packets: list = []
        # Lazily computed, invalidated by add(): _merge_signal reads these
        # once per pair, so recomputing them per call made resolve_creators
        # O(groups^2 * packets) (~10s on the live store). Same values,
        # computed once per group.
        self._video_refs: set[str] | None = None
        self._urls: set[str] | None = None

    def add(self, packet) -> None:
        self.packets.append(packet)
        self.raw_handles.add((packet.creator_handle or "").strip())
        self._video_refs = None
        self._urls = None

    @property
    def video_refs(self) -> set[str]:
        if self._video_refs is None:
            out: set[str] = set()
            for packet in self.packets:
                ref = _video_ref(packet.source_url or "")
                if ref:
                    out.add(ref)
            self._video_refs = out
        return self._video_refs

    @property
    def urls(self) -> set[str]:
        if self._urls is None:
            self._urls = {(p.source_url or "").strip().rstrip("/") for p in self.packets
                          if (p.source_url or "").strip()}
        return self._urls

def _merge_signal(a: _HandleGroup, b: _HandleGroup) -> dict | None:
    """The strongest merge signal between two handle-groups, or None.

    Only TWO signals merge identities — both are about WHO the creator
    is, not what the packets are about:

    (a) same normalized handle on 2+ platforms — the Ducky case.
    (d) cross-post: the same video id or identical source URL on both
        handles — the same asset published under two spellings.

    Deliberately NOT merge signals (live-data proof, 2026-12-06):
    shared entities, title overlap, and comment overlap are STORY
    signals, not identity signals. Two different creators covering the
    same story share entities ("duckybhai" is an entity in news packets
    ABOUT Ducky), share title words, and share commenters — and
    union-find is transitive, so those signals collapsed the whole
    store into ONE 8-platform identity ("thepakistanexperience",
    ~200 handles: Ducky, Mittified, Soomro, Dawn, random Reddit users).
    A shared topic must never merge two creators. Spelling variants
    with no handle equality and no cross-post (e.g. Rajab Butt's
    @raajabbutt1 / rajabbutt94 / RajabButt.pk) stay separate identities
    on machine evidence alone; merging them needs a human-curated alias
    list, which does not exist yet.

    Checked in strength order; the first hit wins and is recorded as
    the merge's evidence. Same-platform groups never merge here —
    within one platform, one normalized handle is already one group.
    """
    if a.platform == b.platform:
        return None
    # (a) same normalized handle on 2+ platforms — the Ducky case.
    if a.normalized and a.normalized == b.normalized:
        return {
            "signal": "same_normalized_handle",
            "detail": (
                f"normalized handle {a.normalized!r} on "
                f"{a.platform} ({sorted(a.raw_handles)}) and "
                f"{b.platform} ({sorted(b.raw_handles)})"
            ),
        }
    # (d) cross-post URL / same video id across platforms.
    shared_refs = a.video_refs & b.video_refs
    if shared_refs:
        return {
            "signal": "cross_post",
            "detail": (
                f"video {sorted(shared_refs)[0]!r} on handles "
                f"{a.normalized!r} ({a.platform}) and {b.normalized!r} "
                f"({b.platform})"
            ),
        }
    if a.urls & b.urls:
        return {
            "signal": "cross_post",
            "detail": (
                f"identical source URL {sorted(a.urls & b.urls)[0]!r} on "
                f"handles {a.normalized!r} ({a.platform}) and "
                f"{b.normalized!r} ({b.platform})"
            ),
        }
    return None


def resolve_creators(packets) -> dict[str, CreatorIdentity]:
    """Group packets into one CreatorIdentity per real person.

    Packets are grouped by (platform, normalized handle), then groups
    merge when ``_merge_signal`` finds at least one concrete shared
    signal between them. Merges are transitive (union-find): if A merges
    with B on a shared entity and B merges with C on a cross-post, A, B
    and C are one identity, with both merges recorded in evidence.
    Every merge records its signal; an identity with no cross-platform
    merge is still returned, with empty evidence.

    Packets with a blank handle are skipped (no handle, no identity).
    Returns ``{canonical_id: CreatorIdentity}``.
    """
    groups: dict[tuple[str, str], _HandleGroup] = {}
    order: list[tuple[str, str]] = []
    for packet in packets or []:
        handle = (packet.creator_handle or "").strip()
        if not handle:
            continue
        platform = (packet.platform or "").strip().lower() or "unknown"
        key = (platform, normalize_handle(handle))
        group = groups.get(key)
        if group is None:
            group = _HandleGroup(platform, key[1])
            groups[key] = group
            order.append(key)
        group.add(packet)

    # Union-find over handle-groups; each successful union records the
    # signal that caused it as evidence on the merged identity.
    parent: dict[tuple[str, str], tuple[str, str]] = {k: k for k in order}
    merge_evidence: dict[tuple[str, str], list[dict]] = {k: [] for k in order}

    def find(key: tuple[str, str]) -> tuple[str, str]:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for i, key_a in enumerate(order):
        for key_b in order[i + 1:]:
            root_a, root_b = find(key_a), find(key_b)
            if root_a == root_b:
                continue
            signal = _merge_signal(groups[key_a], groups[key_b])
            if signal is None:
                continue
            # Union by group size (packet count), deterministic on ties.
            size_a = sum(len(groups[k].packets) for k in order if find(k) == root_a)
            size_b = sum(len(groups[k].packets) for k in order if find(k) == root_b)
            if (size_a, root_a) < (size_b, root_b):
                root_a, root_b = root_b, root_a
            parent[root_b] = root_a
            merge_evidence[root_a].append(signal)
            merge_evidence[root_a].extend(merge_evidence.pop(root_b))

    identities: dict[str, CreatorIdentity] = {}
    members: dict[tuple[str, str], list[_HandleGroup]] = {}
    for key in order:
        members.setdefault(find(key), []).append(groups[key])
    for root, member_groups in members.items():
        # Canonical id: normalized handle of the biggest group; ties
        # broken by smallest normalized handle (deterministic).
        top = max(len(g.packets) for g in member_groups)
        candidates = sorted(
            g.normalized for g in member_groups if len(g.packets) == top
        )
        canonical_id = candidates[0]
        aliases: dict[str, set[str]] = {}
        platforms: set[str] = set()
        for group in member_groups:
            platforms.add(group.platform)
            aliases.setdefault(group.platform, set()).update(group.raw_handles)
        identities[canonical_id] = CreatorIdentity(
            canonical_id=canonical_id,
            aliases=aliases,
            evidence=merge_evidence.get(root, []),
            platforms=platforms,
        )
    return identities


def attach_aliases(graph, identities: dict[str, CreatorIdentity]) -> dict:
    """Populate ``GraphNode.aliases`` from resolved identities, through
    the existing ``LivingGraph.add_alias`` path (production code calls it
    here — not just tests).

    One canonical node per identity (``node_id == canonical_id``); a
    missing node is created with ``canonical_name`` set to the most-seen
    raw handle (or the canonical id when nothing was seen). Each
    platform gets its most-seen raw handle — ``GraphNode.aliases`` holds
    one handle per platform, while the identity keeps the full set.

    Returns a report: ``{"identities": n, "nodes": n,
    "aliases_attached": n}``. Nodes that already existed under a raw
    handle are NOT migrated here — that is a graph-keying change for the
    s07 wiring worker, not an alias write.
    """
    attached = 0
    for canonical_id, identity in identities.items():
        node = graph.nodes.get(canonical_id)
        if node is None:
            # Display name: a raw handle that normalizes to the canonical
            # id when one exists, else the smallest raw handle seen.
            all_raw = sorted(
                raw for handles in identity.aliases.values() for raw in handles
            )
            best_name = next(
                (raw for raw in all_raw if normalize_handle(raw) == canonical_id),
                all_raw[0] if all_raw else canonical_id,
            )
            node = GraphNode(node_id=canonical_id, canonical_name=best_name)
            graph.add_node(node)
        for platform, handles in sorted(identity.aliases.items()):
            # GraphNode.aliases holds one handle per platform while the
            # identity keeps the full set; pick the smallest raw handle
            # so the choice is deterministic.
            graph.add_alias(canonical_id, platform, sorted(handles)[0])
            attached += 1
    return {
        "identities": len(identities),
        "nodes": len(graph.nodes),
        "aliases_attached": attached,
    }
