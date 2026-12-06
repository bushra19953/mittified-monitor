"""Early evidence saving (SOP task 52).

Heated comment threads, pinned replies, and story mentions must be saved
while they are still public and free — before creators delete the trail.
This module takes already-collected PUBLIC snapshots (collectors live in
s01/s02; no network calls here), scores their heat, and persists the
heated ones as core ``AssetPacket`` records (kind="comment_thread" /
"caption") plus an untouched raw JSON snapshot file.

Every input passes the task-59 privacy gate first: a private-source
thread is refused with ``PrivacyViolation`` and nothing is stored.
"""

from __future__ import annotations

import hashlib
import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow

from .comment_models import CommentThread
from .noise_pruning import has_accusation
from .privacy import PrivacyViolation, check_thread_public

# Heat thresholds (plain values; s02 owns the plain-text config file, so
# these are defaults an operator can override by passing arguments).
DEFAULT_MIN_REPLIES = 10
DEFAULT_MIN_LIKES = 50
DEFAULT_MIN_ACCUSATION_RATIO = 0.30


def heat_score(thread: CommentThread) -> dict:
    """Score how heated a comment thread is.

    Returns a dict with the component counts and a 0-100 score:
    reply volume + like volume + accusation density + pinned presence.
    """
    comments = list(thread.comments or [])
    total_likes = sum(c.likes for c in comments)
    total_replies = sum(c.reply_count for c in comments)
    pinned = sum(1 for c in comments if c.is_pinned)
    accused = sum(1 for c in comments if has_accusation(c.text))
    ratio = (accused / len(comments)) if comments else 0.0
    score = 0.0
    score += min(40.0, total_replies * 2.0)          # reply volume
    score += min(25.0, total_likes / 10.0)           # like volume
    score += ratio * 25.0                            # accusation density
    score += min(10.0, pinned * 5.0)                 # pinned replies
    return {
        "score": round(min(100.0, score), 1),
        "comment_count": len(comments),
        "total_likes": total_likes,
        "total_replies": total_replies,
        "pinned_count": pinned,
        "accusation_count": accused,
        "accusation_ratio": round(ratio, 2),
    }


def is_heated(thread: CommentThread, *, min_replies: int = DEFAULT_MIN_REPLIES,
              min_likes: int = DEFAULT_MIN_LIKES,
              min_accusation_ratio: float = DEFAULT_MIN_ACCUSATION_RATIO) -> bool:
    """Heated = clears any one of the volume / accusation bars."""
    heat = heat_score(thread)
    return (
        heat["total_replies"] >= min_replies
        or heat["total_likes"] >= min_likes
        or heat["accusation_ratio"] >= min_accusation_ratio
    )


def _packet_id(thread: CommentThread) -> str:
    digest = hashlib.sha256(
        f"{thread.platform}|{thread.post_id}|{thread.captured_at}".encode()
    ).hexdigest()[:16]
    return f"ev-{digest}"


def _write_raw_snapshot(store, packet_id: str, thread: CommentThread) -> str:
    """Write the untouched verbatim thread JSON next to the store.

    Returns the raw file path (stored on the packet as ``raw_path``).
    """
    base = os.path.dirname(store.path)
    raw_dir = os.path.join(base, "raw")
    os.makedirs(raw_dir, exist_ok=True)
    raw_path = os.path.join(raw_dir, f"{packet_id}.json")
    payload = {
        "packet_id": packet_id,
        "platform": thread.platform,
        "post_url": thread.post_url,
        "post_id": thread.post_id,
        "creator_handle": thread.creator_handle,
        "captured_at": thread.captured_at or utcnow(),
        "comments": [
            {
                "comment_id": c.comment_id,
                "author_handle": c.author_handle,
                "text": c.text,
                "likes": c.likes,
                "reply_count": c.reply_count,
                "is_pinned": c.is_pinned,
                "created_at": c.created_at,
                "is_creator_reply": c.is_creator_reply,
            }
            for c in thread.comments or []
        ],
    }
    with open(raw_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return raw_path


def save_evidence(thread: CommentThread, store, *,
                  min_replies: int = DEFAULT_MIN_REPLIES,
                  min_likes: int = DEFAULT_MIN_LIKES,
                  min_accusation_ratio: float = DEFAULT_MIN_ACCUSATION_RATIO
                  ) -> AssetPacket | None:
    """Save a heated thread early. Returns the packet, or None if not heated.

    Raises PrivacyViolation for any private-source thread — nothing is
    stored in that case.
    """
    check_thread_public(thread)  # task 59 gate — first, always
    if not is_heated(thread, min_replies=min_replies, min_likes=min_likes,
                     min_accusation_ratio=min_accusation_ratio):
        return None
    heat = heat_score(thread)
    packet_id = _packet_id(thread)
    raw_path = _write_raw_snapshot(store, packet_id, thread)
    verbatim = "\n".join(
        f"[{c.author_handle}] {c.text}" for c in thread.comments or []
    )
    packet = AssetPacket(
        packet_id=packet_id,
        source_url=thread.post_url,
        captured_at=thread.captured_at or utcnow(),
        creator_handle=thread.creator_handle,
        platform=thread.platform,
        kind="comment_thread",
        text=verbatim,
        metrics={
            "heat_score": heat["score"],
            "comment_count": heat["comment_count"],
            "total_likes": heat["total_likes"],
            "total_replies": heat["total_replies"],
            "pinned_count": heat["pinned_count"],
            "accusation_ratio": heat["accusation_ratio"],
        },
        raw_path=raw_path,
    )
    store.append(to_dict(packet))
    return packet


def save_story_mention(*, platform: str, source_url: str, creator_handle: str,
                       mention_of: str, text: str, store,
                       captured_at: str = "") -> AssetPacket:
    """Save one story mention (ephemeral by nature) as a caption packet.

    Story mentions vanish in 24h, so they are saved unconditionally —
    there is no heat bar for them. Public surfaces only.
    """
    from .privacy import check_public_source

    check_public_source(platform=platform, source_url=source_url,
                        source_kind="public")
    digest = hashlib.sha256(
        f"{platform}|{source_url}|{captured_at or utcnow()}".encode()
    ).hexdigest()[:16]
    packet = AssetPacket(
        packet_id=f"mention-{digest}",
        source_url=source_url,
        captured_at=captured_at or utcnow(),
        creator_handle=creator_handle,
        platform=platform,
        kind="caption",
        text=text,
        metrics={"mention_of": mention_of},
    )
    store.append(to_dict(packet))
    return packet
