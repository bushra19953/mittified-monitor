"""Text-first lightweight ingestion — SOP tasks 5 and 10.

Daily storage is plain flat JSONL via core.store (task 5: $0 forever, no
paid database). Ingestion is text-first: only the item's text plus
lightweight public metrics are kept — no media downloads, no full pages.
Every packet carries source_url / captured_at / creator_handle (task 17
attribution, enforced here at the point of capture).
"""

from __future__ import annotations

import hashlib

from mittified_monitor.core.models import AssetPacket, data_dir, utcnow
from mittified_monitor.core.store import JsonlStore
from feeds import FeedItem

MAX_TEXT_CHARS = 4000  # text-first cap: keep ingestion light on modest hardware


def packet_id_for(platform: str, guid: str, url: str) -> str:
    """Stable, content-derived packet id (no invented identifiers)."""
    seed = f"{platform}|{guid or url}".encode("utf-8")
    return f"{platform}-{hashlib.sha1(seed).hexdigest()[:16]}"


def ingest_items(
    items: list[FeedItem],
    platform: str,
    store: JsonlStore | None = None,
    max_text_chars: int = MAX_TEXT_CHARS,
    now: str | None = None,
) -> list[AssetPacket]:
    """Turn feed items into attributed AssetPackets and append them flat.

    Returns the packets written. Items without a URL are skipped (no
    attribution possible) and counted by the caller via the return length.
    """
    store = store or JsonlStore("packets", base=data_dir())
    captured = now or utcnow()
    packets: list[AssetPacket] = []
    for item in items:
        if not item.url:
            continue  # attribution (task 17) requires a source URL
        metrics: dict = {}
        if item.reply_count is not None:
            metrics["reply_count"] = item.reply_count
        packet = AssetPacket(
            packet_id=packet_id_for(platform, item.guid, item.url),
            source_url=item.url,
            captured_at=captured,
            creator_handle=item.creator_handle or "",
            platform=platform,
            kind="post",
            text=(item.text or "")[:max_text_chars],
            metrics=metrics,
        )
        store.append(packet.__dict__)
        packets.append(packet)
    return packets
