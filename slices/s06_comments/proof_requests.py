"""Grouping repeated proof requests / unanswered questions (SOP task 51).

The same proof demand ("suboot dikhao", "full clip kahan hai?") shows up
in many adjacent comment sections while a story is brewing. Grouping them
turns scattered noise into one visible "brewing anger" signal — before
commentary peers react.

A request is *unanswered* when no creator reply (``is_creator_reply``)
appears in the same thread after it, and no receipt (proof link/clip) is
attached to the thread. Groups need >= ``min_count`` occurrences to count
as a pattern (default 2); a single request is recorded but not a group.
"""

from __future__ import annotations

import hashlib
import re

from .comment_models import Comment, ProofRequestGroup
from .noise_pruning import demands_proof, cites_timestamp
from .privacy import check_thread_public

# Roman-Urdu / spelling variants folded to one canonical token so the
# same question in different spellings lands in one group.
_VARIANT_MAP = {
    "suboot": "proof",
    "saboot": "proof",
    "sabot": "proof",
    "dikhao": "show",
    "dikhaao": "show",
    "batao": "tell",
    "batao": "tell",
    "kahan": "where",
    "kahan hai": "where",
    "kab": "when",
    "konsa": "which",
    "kaunsa": "which",
    "poora": "full",
    "pura": "full",
    "video": "video",
    "clip": "clip",
}

_FILLERS = frozenset(
    {"bhai", "yaar", "please", "plz", "sir", "bro", "dear", "na", "to", "bhi",
     "hai", "hain", "ka", "ki", "ke", "ko", "se", "mein", "me", "aur", "ya",
     "the", "a", "an", "is", "it", "this", "that", "do"}
)
# NOTE: "show" / "tell" are deliberately NOT fillers — "dikhao" folds to
# "show", and "proof show" is the canonical signature of "suboot dikhao".
# Stripping it would collapse every proof demand to bare "proof".

_QUESTION_WORDS = frozenset(
    {"proof", "receipt", "clip", "video", "screenshot", "source", "link",
     "where", "when", "which", "evidence", "timestamp"}
)


def normalize_question(text: str) -> str:
    """Fold a proof request / question to a canonical signature string."""
    normed = re.sub(r"[^a-z0-9: ]", " ", (text or "").lower())
    normed = re.sub(r"\s+", " ", normed).strip()
    tokens = []
    for token in normed.split():
        token = _VARIANT_MAP.get(token, token)
        if token in _FILLERS:
            continue
        tokens.append(token)
    # Keep only content-bearing tokens; order-insensitive signature.
    tokens = sorted(set(tokens))
    return " ".join(tokens)


def is_proof_request(comment: Comment) -> bool:
    """A comment counts as a proof request / unanswered question when it
    demands proof, cites a timestamp as a challenge, or asks a question
    containing a proof/question word."""
    text = comment.text or ""
    if demands_proof(text):
        return True
    if cites_timestamp(text) and "?" in text:
        return True
    if "?" in text:
        words = set(re.findall(r"[a-z]+", text.lower()))
        if words & _QUESTION_WORDS:
            return True
    return False


def _signature(comment: Comment) -> str:
    sig = normalize_question(comment.text)
    if not sig:
        return ""
    # Only the bare single-token signature is anchored to its post:
    # a lone "proof?" is too generic to merge across sections. Longer
    # demands ("proof show", "full clip") are exactly the repeated
    # cross-section pattern task 51 wants grouped.
    if sig == "proof":
        return f"{sig} @ {comment.post_id}"
    return sig


def _thread_has_creator_answer(thread_comments, request_at: str) -> bool:
    for c in thread_comments:
        if c.is_creator_reply and (not request_at or c.created_at >= request_at):
            return True
    return False


def group_proof_requests(threads, *, min_count: int = 2) -> list[ProofRequestGroup]:
    """Group proof requests across adjacent comment sections.

    ``threads`` is a list of CommentThread. Returns groups sorted by
    brewing_score (count, then recency) descending. A group is marked
    unanswered when NONE of its threads contains a creator reply after
    the request.

    Task 59 gate: every thread must pass
    :func:`privacy.check_thread_public` first — a WhatsApp DM / private
    / closed-group thread is refused with a named ``blocked_reason``
    (``PrivacyViolation``) and contributes no groups.
    """
    for thread in threads or []:
        check_thread_public(thread)
    buckets: dict[str, dict] = {}
    for thread in threads or []:
        thread_comments = list(thread.comments or [])
        for comment in thread_comments:
            if not is_proof_request(comment):
                continue
            sig = _signature(comment)
            if not sig:
                continue
            bucket = buckets.setdefault(sig, {
                "representative": comment.text,
                "count": 0,
                "platforms": set(),
                "post_urls": set(),
                "first_seen_at": comment.created_at,
                "last_seen_at": comment.created_at,
                "unanswered": True,
                "sample_ids": [],
            })
            bucket["count"] += 1
            bucket["platforms"].add(thread.platform)
            bucket["post_urls"].add(thread.post_url)
            if comment.created_at:
                if not bucket["first_seen_at"] or comment.created_at < bucket["first_seen_at"]:
                    bucket["first_seen_at"] = comment.created_at
                if comment.created_at > bucket["last_seen_at"]:
                    bucket["last_seen_at"] = comment.created_at
            if len(bucket["sample_ids"]) < 3:
                bucket["sample_ids"].append(comment.comment_id)
            if _thread_has_creator_answer(thread_comments, comment.created_at):
                bucket["unanswered"] = False
    groups = []
    for sig, b in buckets.items():
        if b["count"] < min_count:
            continue
        # Brewing anger: repeated unanswered demands across surfaces.
        surface_bonus = 1.0 + 0.25 * (len(b["platforms"]) - 1)
        answer_factor = 1.0 if b["unanswered"] else 0.25
        brewing = round(b["count"] * surface_bonus * answer_factor, 2)
        groups.append(ProofRequestGroup(
            signature=sig,
            representative_text=b["representative"],
            count=b["count"],
            platforms=sorted(b["platforms"]),
            post_urls=sorted(b["post_urls"]),
            first_seen_at=b["first_seen_at"],
            last_seen_at=b["last_seen_at"],
            unanswered=b["unanswered"],
            sample_comment_ids=b["sample_ids"],
            brewing_score=brewing,
        ))
    groups.sort(key=lambda g: (-g.brewing_score, -g.count))
    return groups
