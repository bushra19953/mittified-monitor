"""Link comment packets to their parent video/post packets (clustering fix 3).

Root cause: comment packets were clustered as standalone leads and
quarantined with ``no_primary_receipt_quarantine``, even though their
parent video is already in the store. A comment carries its parent's id
in ``metrics["video_id"]`` (YouTube / TikTok) or ``metrics["post_id"]``
(Reddit); the parent packet carries the same id in its ``packet_id``
(``tiktok-<video_id>``) or embedded in its ``source_url``
(``watch?v=<id>``, ``/shorts/<id>``, ``/video/<id>``,
``/comments/<post_id>/``).

``attach_comments_to_parents`` records the linkage on the comment as
``metrics["parent_packet_id"]``; ``merge_linked_comments_into_parent_clusters``
folds each linked comment's cluster into its parent's cluster, so a
comment inherits its parent's cluster and is never gated on its own.
Comments whose parent is NOT in the store stay standalone (no link is
recorded, never guessed).

Pure functions over AssetPacket records. No network, no store access.
"""

from __future__ import annotations

import re
from dataclasses import replace

from mittified_monitor.core.models import AssetPacket, Cluster

#: metrics key recording the linkage on a comment packet.
PARENT_LINK_KEY = "parent_packet_id"

#: metrics keys a comment may carry naming its parent (first hit wins).
COMMENT_PARENT_KEYS = ("video_id", "post_id")

# Id extractors for parent source URLs, by platform shape.
_URL_ID_PATTERNS = (
    re.compile(r"[?&]v=([A-Za-z0-9_-]+)"),          # youtube watch?v=
    re.compile(r"/shorts/([A-Za-z0-9_-]+)"),        # youtube shorts
    re.compile(r"/video/(\d+)"),                   # tiktok /video/<id>
    re.compile(r"/comments/([A-Za-z0-9]+)/"),       # reddit /comments/<id>/
    re.compile(r"/p/([A-Za-z0-9_-]+)/"),            # instagram /p/<shortcode>/
)


def parent_lookup_keys(packet: AssetPacket) -> set[str]:
    """Ids a non-comment packet can be found under.

    The packet_id itself, the id suffix after the first ``-``
    (``tiktok-<video_id>``), and any video/post id embedded in its
    ``source_url``.
    """
    keys = {packet.packet_id}
    if "-" in packet.packet_id:
        keys.add(packet.packet_id.split("-", 1)[1])
    for pattern in _URL_ID_PATTERNS:
        keys.update(pattern.findall(packet.source_url or ""))
    return {k for k in keys if k}


def comment_parent_key(packet: AssetPacket) -> str | None:
    """The parent id a comment packet names, or None if it names none."""
    if packet.kind != "comment":
        return None
    for key in COMMENT_PARENT_KEYS:
        value = (packet.metrics or {}).get(key)
        if value:
            return str(value)
    return None


def attach_comments_to_parents(
    packets: list[AssetPacket],
) -> list[AssetPacket]:
    """Link each comment packet to its parent packet in the same list.

    Returns a new list: linked comments are copies whose metrics carry
    ``parent_packet_id`` (the parent's packet_id); every other packet is
    returned unchanged, and comments whose parent is not in the store
    stay standalone with no link recorded. Input packets are not mutated.

    Parent lookup is deterministic: on a key collision the earliest
    captured parent wins (packet_id as tie-break).
    """
    parents: dict[str, AssetPacket] = {}
    for packet in packets:
        if packet.kind == "comment":
            continue
        for key in parent_lookup_keys(packet):
            current = parents.get(key)
            if current is None or (packet.captured_at or "", packet.packet_id) < (
                current.captured_at or "",
                current.packet_id,
            ):
                parents[key] = packet

    linked: list[AssetPacket] = []
    for packet in packets:
        key = comment_parent_key(packet)
        if key is None:
            linked.append(packet)
            continue
        parent = parents.get(key)
        if parent is None:
            linked.append(packet)
            continue
        metrics = dict(packet.metrics or {})
        metrics[PARENT_LINK_KEY] = parent.packet_id
        linked.append(replace(packet, metrics=metrics))
    return linked


def linkage_counts(packets: list[AssetPacket]) -> dict[str, int]:
    """Counts for a packet list after attach_comments_to_parents ran.

    ``linked`` counts comments carrying ``parent_packet_id``;
    ``unlinked_no_key`` counts comments naming no parent id at all;
    ``unlinked_parent_missing`` counts comments naming a parent id that
    is not in the store.
    """
    comments = [p for p in packets if p.kind == "comment"]
    linked = [
        p for p in comments if (p.metrics or {}).get(PARENT_LINK_KEY)
    ]
    unlinked = [p for p in comments if not (p.metrics or {}).get(PARENT_LINK_KEY)]
    no_key = [p for p in unlinked if comment_parent_key(p) is None]
    return {
        "comments": len(comments),
        "linked": len(linked),
        "unlinked": len(unlinked),
        "unlinked_no_key": len(no_key),
        "unlinked_parent_missing": len(unlinked) - len(no_key),
    }


def merge_linked_comments_into_parent_clusters(
    clusters: list[Cluster],
    packets: list[AssetPacket],
) -> list[Cluster]:
    """Fold linked comments' clusters into their parent's cluster.

    A comment inherits its parent's cluster: every cluster holding a
    comment whose ``metrics["parent_packet_id"]`` names a packet in a
    different cluster is merged into that cluster. Merged clusters keep
    the smallest (deterministic) cluster_id of the group, the union of
    entities, the earliest first_seen_at, and packet_ids in input-packet
    order. Clusters with no linked comments pass through unchanged.
    """
    by_id = {p.packet_id: p for p in packets}
    cluster_of: dict[str, int] = {}
    for idx, cluster in enumerate(clusters):
        for pid in cluster.packet_ids:
            cluster_of[pid] = idx

    parent = list(range(len(clusters)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for packet in packets:
        if packet.kind != "comment":
            continue
        parent_id = (packet.metrics or {}).get(PARENT_LINK_KEY)
        if not parent_id or parent_id not in by_id:
            continue
        mine = cluster_of.get(packet.packet_id)
        theirs = cluster_of.get(parent_id)
        if mine is not None and theirs is not None and mine != theirs:
            union(mine, theirs)

    groups: dict[int, list[int]] = {}
    for idx in range(len(clusters)):
        groups.setdefault(find(idx), []).append(idx)

    order = {p.packet_id: i for i, p in enumerate(packets)}
    merged: list[Cluster] = []
    for members in sorted(groups.values(), key=lambda g: min(g)):
        if len(members) == 1:
            merged.append(clusters[members[0]])
            continue
        member_clusters = [clusters[i] for i in members]
        packet_ids = sorted(
            {pid for c in member_clusters for pid in c.packet_ids},
            key=lambda pid: order.get(pid, 1 << 30),
        )
        entities = sorted(
            {e for c in member_clusters for e in c.entities}
        )
        first_seen = min(
            (c.first_seen_at for c in member_clusters if c.first_seen_at),
            default="",
        )
        merged.append(
            Cluster(
                cluster_id=min(c.cluster_id for c in member_clusters),
                packet_ids=packet_ids,
                entities=entities,
                first_seen_at=first_seen,
            )
        )
    return merged
