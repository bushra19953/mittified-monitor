"""Audience temperature tag (SOP task 58).

Every lead carries one quick tag so hook strength is clear before
opening the thread:

- "outrage"   — accusation + proof-demand dominance ("fake", "suboot
  dikhao", deleted-post anger). The audience wants a verdict.
- "rivalry"   — two-way friction is verified and rival-naming dominates.
  The audience wants the next round of the fight.
- "curiosity" — questions without accusation ("what happened?", "full
  story?"). The audience wants context, not blood.

Scores are shares of the KEPT (signal) comments, so generic praise and
bot spam never set the temperature — run ``noise_pruning.prune_comments``
first and pass only the kept comments in. A verified two-way friction
verdict outranks outrage on a tie: a live fight is a stronger hook
than one-sided anger.
"""

from __future__ import annotations

from .comment_models import TemperatureTag
from .noise_pruning import (
    KEPT_LABELS, classify_comment, demands_proof, has_accusation, names_rival,
)
from .privacy import check_comment_public

QUESTION_MARKERS = (
    "what happened", "kya hua", "kya huwa", "full story", "poori kahani",
    "puri kahani", "context", "kya scene", "kya chal raha",
    "explain", "what is this", "yeh kya", "ye kya",
)


def _is_curious(text: str) -> bool:
    low = (text or "").lower()
    if "?" not in text:
        return False
    if demands_proof(text) or has_accusation(text):
        return False
    return any(m in low for m in QUESTION_MARKERS)


def tag_temperature(kept_comments, entities=None, friction_verdict=None,
                    *, min_signal: int = 3) -> TemperatureTag:
    """Tag one lead's audience temperature from its kept comments.

    ``kept_comments``: list of (comment, label) pairs from
    ``noise_pruning.prune_comments``. ``friction_verdict``: an optional
    FrictionVerdict (task 54) — when it verifies a beef, rivalry wins
    ties. With fewer than ``min_signal`` kept comments the tag falls
    back to "curiosity" with reason LOW_SIGNAL rather than guessing.

    Task 59 gate: every kept comment must pass
    :func:`privacy.check_comment_public` first — a WhatsApp DM / private
    / closed-group comment is refused with a named ``blocked_reason``
    (``PrivacyViolation``) and can never set the temperature. The gate
    runs before the LOW_SIGNAL fallback so even 1–2 private comments
    are refused, not defaulted to "curiosity".
    """
    for comment, _label in list(kept_comments or []):
        check_comment_public(comment)
    kept = list(kept_comments or [])
    ents = entities or []
    if len(kept) < min_signal:
        return TemperatureTag(
            tag="curiosity", curiosity_score=0.0,
            reason="LOW_SIGNAL: fewer than "
            f"{min_signal} signal comments; defaulting to curiosity, "
            "not guessing a hotter tag.",
        )
    total = len(kept)
    outrage_n = 0
    rivalry_n = 0
    curiosity_n = 0
    for comment, _label in kept:
        text = comment.text or ""
        if names_rival(text, ents) and (
                has_accusation(text) or demands_proof(text)):
            rivalry_n += 1
        elif has_accusation(text) or demands_proof(text):
            outrage_n += 1
        elif _is_curious(text):
            curiosity_n += 1
    outrage = round(outrage_n / total, 2)
    rivalry = round(rivalry_n / total, 2)
    curiosity = round(curiosity_n / total, 2)
    friction_verified = bool(
        friction_verdict is not None and friction_verdict.is_beef_real)
    scores = {"outrage": outrage, "rivalry": rivalry, "curiosity": curiosity}
    if friction_verified:
        # A verified live fight is the strongest hook; rivalry wins ties.
        rivalry = round(min(1.0, rivalry + 0.15), 2)
        scores["rivalry"] = rivalry
    best = max(scores, key=lambda k: (scores[k], k == "rivalry"))
    reasons = {
        "outrage": f"{outrage_n}/{total} kept comments accuse or demand proof.",
        "rivalry": f"{rivalry_n}/{total} kept comments name the rival with "
                   "accusation/proof pressure"
                   + ("; two-way friction verified." if friction_verified
                      else "."),
        "curiosity": f"{curiosity_n}/{total} kept comments ask what happened "
                     "without accusation.",
    }
    return TemperatureTag(
        tag=best, outrage_score=outrage, rivalry_score=rivalry,
        curiosity_score=curiosity, reason=reasons[best],
    )
