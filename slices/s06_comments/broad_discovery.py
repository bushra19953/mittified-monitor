"""Broad discovery for non-creator public controversies (SOP task 60).

Discovery must stay broad enough to catch public controversies that
are NOT creator drama — cricket/PSL, civic incidents, tech/scam exposés
— when they match historical Mittified winners. This module classifies
a packet/lead into a non-creator topic from public text only.

Topic lexicons are plain module data with an optional JSON override
(``load_lexicons``) so an operator can tune them without editing code.
Weights are placeholders calibrated to the SOP's own winner examples
(cricket/PSL, civic/FIR, scam exposés); the corpus-derived weights
from the 1,368-entity / 78-transcript history are NOT available in this
workspace, so no weight here claims corpus provenance — see the report.
"""

from __future__ import annotations

import json
import os
import re

from .comment_models import TopicMatch
from .privacy import check_public_source

# topic -> (terms, base_weight). A match needs >= 2 distinct terms, or
# 1 strong term + high engagement (likes+replies >= 50).
TOPIC_LEXICONS: dict[str, tuple[list[str], float]] = {
    "cricket_psl": (
        ["psl", "cricket", "pcb", "shaheen", "babar", "world cup", "asia cup",
         "t20", "odi", "test match", "umpire", "match fixing", "hbl psl",
         "pakistan cricket", "india cricket"],
        1.0,
    ),
    "civic": (
        ["fir", "police", "court", "protest", "dharna", "arrest",
         "investigation", "election", "government", "govt", "parliament",
         "supreme court", "high court", "pti", "pmln", "ppp", "pm", "cm",
         "scandal", "corruption"],
        1.0,
    ),
    "tech_scam": (
        ["scam", "fraud", "hack", "hacked", "data leak", "leaked data",
         "crypto", "ponzi", "fake app", "phishing", "exposed", "expose",
         "online fraud", "investment scam"],
        1.2,
    ),
}

# Terms that on their own are strong enough to count as a topic hit.
STRONG_TERMS = {"psl", "fir", "match fixing", "ponzi", "data leak", "phishing"}


def load_lexicons(path: str) -> dict:
    """Load operator overrides: JSON mapping topic -> [terms]."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    out = {}
    for topic, terms in raw.items():
        if isinstance(terms, list) and terms:
            out[topic] = ([t.lower() for t in terms], 1.0)
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").lower())


def classify_topic(text: str, entities=None, *, engagement: int = 0,
                   lexicons: dict | None = None,
                   platform: str = "news", source_url: str = "",
                   source_kind: str = "public") -> TopicMatch | None:
    """Classify public text into a non-creator topic.

    Returns None when no topic clears the bar. ``engagement`` is
    likes+replies on the source post; it lets one strong term + real
    audience heat count as a match.

    Task 59 gate: the text's provenance (``platform`` / ``source_url`` /
    ``source_kind``) must pass :func:`privacy.check_public_source` first
    — text from a WhatsApp chat / DM / closed group is refused with a
    named ``blocked_reason`` (``PrivacyViolation``) and is never
    classified. Callers that know the text came from a private surface
    must pass that provenance in; the defaults describe public text.
    """
    check_public_source(platform=platform, source_url=source_url,
                        source_kind=source_kind)
    normed = " " + _norm(text) + " "
    lex = lexicons or TOPIC_LEXICONS
    best: TopicMatch | None = None
    for topic, (terms, weight) in lex.items():
        # Plain substring match; terms are lower-cased, text is padded
        # with spaces so "fir" does not match inside "first".
        matched = [t for t in terms if f" {t} " in normed or normed.startswith(t + " ")]
        if not matched:
            continue
        strong_hit = any(t in STRONG_TERMS for t in matched)
        if len(matched) < 2 and not (strong_hit and engagement >= 50):
            continue
        score = round(weight * (len(matched) + (0.5 if strong_hit else 0.0)), 2)
        if best is None or score > best.score:
            best = TopicMatch(
                topic=topic, matched_terms=matched, score=score,
                is_non_creator=True,
                reason=f"{len(matched)} topic term(s) matched: "
                       f"{', '.join(matched[:5])}",
            )
    if best is None:
        return None
    # Non-creator check: if creator entities dominate the text, this is
    # creator drama wearing a topic's clothes, not a public controversy.
    ents = [e for e in (entities or []) if e]
    if ents:
        entity_hits = sum(1 for e in ents if e.lower() in normed)
        if entity_hits >= 3 and entity_hits > len(best.matched_terms):
            best.is_non_creator = False
            best.reason += ("; creator entities dominate the text, "
                            "so this reads as creator drama, not a "
                            "standalone public controversy.")
    return best


def is_public_controversy(text: str, entities=None, *, engagement: int = 0,
                          lexicons: dict | None = None,
                          platform: str = "news", source_url: str = "",
                          source_kind: str = "public") -> bool:
    """True only for a non-creator public controversy that clears the bar.

    Provenance (``platform`` / ``source_url`` / ``source_kind``) is
    passed through to :func:`classify_topic`'s task 59 gate — private
    text raises ``PrivacyViolation`` instead of returning False, so a
    refusal is never mistaken for "not a controversy".
    """
    match = classify_topic(text, entities, engagement=engagement,
                           lexicons=lexicons, platform=platform,
                           source_url=source_url, source_kind=source_kind)
    return bool(match and match.is_non_creator)
