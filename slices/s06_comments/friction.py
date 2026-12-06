"""Two-way friction verification (SOP task 54) — the beef gate.

A beef is NOT real until comment sections on BOTH sides actively target
each other. One-sided pile-ons, fan wars with no response, and single
creator callouts with silence on the other side are all "not a beef".

This is a GATE: ``verify_two_way_friction`` returns a FrictionVerdict
whose ``blocked_reason`` names the refusal when the beef is not verified.
Downstream code must read ``verdict.is_beef_real`` and must surface
``blocked_reason`` — a computed verdict that is never read is a failed
gate (see gate_enforcement_audit skill).

Scoring: a side "targets" the other when kept (signal) comments in its
section name the rival entity or @-mention them, weighted by accusation
and proof-demand density. A side needs >= ``min_targeting`` signal
comments AND a targeting ratio >= ``min_ratio`` of its kept comments.
"""

from __future__ import annotations

from .comment_models import FrictionVerdict
from .noise_pruning import KEPT_LABELS, classify_comment, names_rival
from .privacy import check_comment_public

DEFAULT_MIN_TARGETING = 3
DEFAULT_MIN_RATIO = 0.25


def _side_targeting(comments, target_entities, *, min_targeting: int,
                    min_ratio: float) -> tuple[int, int, float]:
    """Return (targeting_count, kept_count, ratio) for one side."""
    kept = 0
    targeting = 0
    for comment in comments or []:
        label = classify_comment(comment, target_entities)
        if label not in KEPT_LABELS:
            continue
        kept += 1
        if names_rival(comment.text, target_entities, strict=True):
            targeting += 1
    ratio = (targeting / kept) if kept else 0.0
    return targeting, kept, ratio


def _side_score(targeting: int, kept: int, ratio: float,
                min_targeting: int, min_ratio: float) -> float:
    """0-1 score for one side: volume and ratio both matter."""
    if kept == 0:
        return 0.0
    volume = min(1.0, targeting / max(1, min_targeting))
    ratio_part = min(1.0, ratio / max(0.01, min_ratio))
    return round(0.5 * volume + 0.5 * ratio_part, 2)


def verify_two_way_friction(side_a_comments, side_b_comments,
                            entity_a: str, entity_b: str,
                            *, min_targeting: int = DEFAULT_MIN_TARGETING,
                            min_ratio: float = DEFAULT_MIN_RATIO
                            ) -> FrictionVerdict:
    """Verify a beef between entity A and entity B.

    ``side_a_comments``: comments under A's posts; ``side_b_comments``:
    comments under B's posts. A's side must target B and B's side must
    target A.

    Task 59 gate: every comment on both sides must pass
    :func:`privacy.check_comment_public` first — a WhatsApp DM / private
    / closed-group "beef" is refused with a named ``blocked_reason``
    (``PrivacyViolation``) and can never verify, no matter how heated.
    """
    for comment in list(side_a_comments or []) + list(side_b_comments or []):
        check_comment_public(comment)
    a_t, a_k, a_r = _side_targeting(
        side_a_comments, [entity_b], min_targeting=min_targeting,
        min_ratio=min_ratio)
    b_t, b_k, b_r = _side_targeting(
        side_b_comments, [entity_a], min_targeting=min_targeting,
        min_ratio=min_ratio)
    a_score = _side_score(a_t, a_k, a_r, min_targeting, min_ratio)
    b_score = _side_score(b_t, b_k, b_r, min_targeting, min_ratio)
    a_ok = a_t >= min_targeting and a_r >= min_ratio
    b_ok = b_t >= min_targeting and b_r >= min_ratio
    if a_ok and b_ok:
        return FrictionVerdict(
            verdict="verified", side_a_score=a_score, side_b_score=b_score,
            side_a_targeting=a_t, side_b_targeting=b_t,
            blocked_reason="",
        )
    if a_ok or b_ok:
        one = "A" if a_ok else "B"
        other = "B" if a_ok else "A"
        return FrictionVerdict(
            verdict="one_sided",
            side_a_score=a_score, side_b_score=b_score,
            side_a_targeting=a_t, side_b_targeting=b_t,
            blocked_reason=(
                f"ONE_SIDED_FRICTION: side {one} targets the rival "
                f"({a_t if a_ok else b_t} signal comments) but side "
                f"{other} does not respond "
                f"({b_t if a_ok else a_t} signal comments); "
                "not a verified beef."),
        )
    return FrictionVerdict(
        verdict="unverified",
        side_a_score=a_score, side_b_score=b_score,
        side_a_targeting=a_t, side_b_targeting=b_t,
        blocked_reason=(
            "INSUFFICIENT_EVIDENCE: neither side's comment section "
            f"actively targets the other (A->{entity_b}: {a_t}, "
            f"B->{entity_a}: {b_t} signal comments); not a verified beef."),
    )
