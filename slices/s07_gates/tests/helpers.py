"""Shared throwaway fixtures for s07_gates tests.

Every handle / URL here is fictional: handles are CreatorAlpha-style
invented names, URLs use the reserved example.test domain. No real
personal data, no real platform data, no network.
"""

from mittified_monitor.core.models import AssetPacket, Lead


def pkt(
    pid: str,
    text: str,
    entities: list | None = None,
    at: str = "2026-12-01T10:00:00+00:00",
    platform: str = "youtube",
    kind: str = "post",
    handle: str = "CreatorAlpha",
    metrics: dict | None = None,
) -> AssetPacket:
    return AssetPacket(
        packet_id=pid,
        source_url=f"https://example.test/watch/{pid}",
        captured_at=at,
        creator_handle=handle,
        platform=platform,
        kind=kind,
        text=text,
        metrics={"entities": list(entities or []), **(metrics or {})},
    )


def lead(
    lid: str = "lead-001",
    title: str = "Fictional creator clash",
    score: float = 80.0,
    entities: list | None = None,
) -> Lead:
    return Lead(
        lead_id=lid,
        title=title,
        entities=list(entities or ["CreatorAlpha"]),
        score=score,
        created_at="2026-12-01T10:00:00+00:00",
    )
