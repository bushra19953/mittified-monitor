"""Task 46 — Long-form podcasts and media talks as high-yield sources.

Unscripted claims in long-form podcasts spill into Reels, TikTok and X
outrage loops within hours, so a podcast packet is treated as a source to
mine, not as background noise. This module identifies podcast packets and
extracts claim sentences: a sentence counts as a claim when it carries a
claim verb AND names a roster entity. A claim that names a rival entity or
an accusation phrase is flagged ``spillover_expected`` with the three
surfaces the SOP names (instagram, tiktok, x).

Claim verbs are a plain-text constant the operator can extend; they are
deliberately narrow — a sentence with no claim verb is not a claim, and
the extractor never invents entities.
"""

from __future__ import annotations

import re

from mittified_monitor.core.models import AssetPacket

from .models import PodcastClaim
from .textutil import contains_phrase, normalize_text

# Claim verbs: the speaker asserts something checkable happened.
CLAIM_VERBS = (
    "revealed", "admitted", "claimed", "said", "exposed", "leaked",
    "confessed", "confirmed", "announced", "accused", "alleged",
    "disclosed", "told",
)

# Accusation phrases that mark a claim as spillover-prone (task 49 set).
ACCUSATION_PHRASES = (
    "views k liye", "suboot", "fake", "scripted", "fraud", "scam",
    "exposed", "proof",
)

SPILLOVER_SURFACES = ("instagram", "tiktok", "x")

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def is_podcast_packet(packet: AssetPacket) -> bool:
    """True when the packet is a long-form podcast / media talk.

    The sweep's RSS adapter tags podcast-surface packets ``kind="podcast"``
    with ``platform="podcasts"``; other sources may use the singular
    ``platform="podcast"``. Both spellings count.
    """
    metrics = packet.metrics or {}
    return (
        packet.platform in ("podcast", "podcasts")
        or packet.kind == "podcast"
        or bool(metrics.get("long_form"))
        or bool(metrics.get("podcast"))
    )


def podcast_adapter(feed_url: str, **kwargs):
    """One public podcast RSS feed as a sweep adapter (surface="podcasts").

    Thin factory over the s02 RSS adapter: the CLI sweep path builds the
    same adapter from the ``[mirrors] podcasts`` config line, so this is
    the podcast-specific entry point for s05 consumers and tests.
    """
    from s02_sweep.rss import RssAdapter

    return RssAdapter(feed_url, surface="podcasts", **kwargs)


def identify_podcast_packets(packets: list[AssetPacket]) -> list[AssetPacket]:
    """Filter a feed down to long-form podcast / media-talk packets."""
    return [p for p in packets if is_podcast_packet(p)]


def _entities_in(text: str, roster: list[str]) -> list[str]:
    n_text = normalize_text(text)
    return [e for e in roster if normalize_text(e) in n_text]


def extract_claims(
    packet: AssetPacket,
    entity_roster: list[str],
    claim_verbs: tuple[str, ...] = CLAIM_VERBS,
) -> list[PodcastClaim]:
    """Split a podcast packet's text into claim sentences.

    A sentence is a claim iff it contains a claim verb and at least one
    roster entity. Spillover is expected when the claim names 2+ entities
    (a clash) or carries an accusation phrase.
    """
    claims: list[PodcastClaim] = []
    sentences = [s.strip() for s in _SENTENCE_SPLIT.split(packet.text) if s.strip()]
    for idx, sentence in enumerate(sentences):
        n_sentence = normalize_text(sentence)
        if not any(normalize_text(v) in n_sentence for v in claim_verbs):
            continue
        entities = _entities_in(sentence, entity_roster)
        if not entities:
            continue
        accusation = any(contains_phrase(sentence, p) for p in ACCUSATION_PHRASES)
        spillover = len(entities) >= 2 or accusation
        claims.append(
            PodcastClaim(
                claim_id=f"{packet.packet_id}-claim-{idx}",
                podcast_url=packet.source_url,
                claim_text=sentence,
                entities=entities,
                recorded_at=packet.captured_at,
                spillover_expected=spillover,
                spillover_surfaces=list(SPILLOVER_SURFACES) if spillover else [],
            )
        )
    return claims
