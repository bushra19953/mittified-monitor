"""Deleted-post echo monitoring (SOP task 53).

Creators delete the post; the backlash lives on in fan-page screenshots,
reposts, and comment demands ("video delete kar di", "post delete ho
gaya"). This module works from SUPPLIED snapshots — a prior capture set,
a current visible set, and echo records — and identifies which posts
vanished and how hard the echo backlash is building.

It performs no network calls and cannot itself check whether a live post
is deleted; that liveness check belongs to the collectors (s01/s02).
What it proves from data already in hand: a post that was captured,
is gone from the current set, and is being echoed about is a deleted
post with measurable backlash. A post with no echoes is just "absent",
not "deleted" — the module never claims a deletion on silence alone.
"""

from __future__ import annotations

import re

from .comment_models import DeletedEcho, DeletedPost
from .privacy import PrivacyViolation, check_public_source

DELETE_MARKERS = (
    "delete kar di", "delete kardi", "delete ho gaya", "delete hogaya",
    "post delete", "video delete", "delete kar diya", "delete kardiya",
    "removed", "gayab", "ghaib", "deleted", "delete", "hata di",
    "hata diya", "take down", "takedown", "remove kar di",
)

SCREENSHOT_MARKERS = (
    "screenshot", "ss ", " ss", "screenshots", "screen shot",
    "repost", "reposted", "archive", "archived", "saved before",
    "pehle save", "recorded", "recording hai",
)

DEMAND_MARKERS = (
    "wapis", "dobara", "reupload", "re-upload", "wapas lao",
    "kahan gaya", "kahan gayi", "bring back", "explain",
)


def classify_echo(echo: DeletedEcho) -> str:
    """Classify one echo record from its text (and declared kind)."""
    text = (echo.text or "").lower()
    if echo.kind in ("screenshot_repost", "fan_page_post"):
        if any(m in text for m in SCREENSHOT_MARKERS) or echo.kind == "screenshot_repost":
            return "screenshot_repost"
        return "fan_page_post"
    if any(m in text for m in DELETE_MARKERS):
        if any(m in text for m in DEMAND_MARKERS):
            return "comment_demand"
        return "mention"
    if any(m in text for m in DEMAND_MARKERS):
        return "comment_demand"
    return "mention"


def echo_signals(echoes) -> dict:
    """Aggregate signal counts over a list of echoes."""
    counts = {"screenshot_repost": 0, "comment_demand": 0,
              "fan_page_post": 0, "mention": 0}
    for echo in echoes or []:
        counts[classify_echo(echo)] += 1
    counts["total"] = sum(counts.values())
    return counts


def detect_deleted_posts(prior_posts, current_posts, echoes,
                         *, min_echoes: int = 1) -> list[DeletedPost]:
    """Find posts that vanished between two supplied snapshots.

    ``prior_posts`` / ``current_posts``: iterables of dicts (or objects)
    with ``post_id`` and ``post_url``. ``echoes``: list[DeletedEcho].

    A post counts as deleted only when it is in ``prior`` but not in
    ``current`` AND at least ``min_echoes`` echoes reference it. Echoes
    whose referenced post was never captured are reported separately as
    orphan echoes (they may reference something outside our capture, so
    they are not claimed as deletions).

    Returns DeletedPost list sorted by backlash_score descending.
    """
    def _pid(p):
        return p["post_id"] if isinstance(p, dict) else p.post_id

    def _purl(p):
        return p["post_url"] if isinstance(p, dict) else p.post_url

    def _seen(p):
        return p.get("last_seen_at", "") if isinstance(p, dict) else getattr(p, "last_seen_at", "")

    current_ids = {_pid(p) for p in current_posts or []}
    echoes_by_post: dict[str, list] = {}
    for echo in echoes or []:
        check_public_source(platform=echo.platform, source_url=echo.source_url,
                            source_kind="public")
        key = echo.references_post_id or echo.references_post_url
        if key:
            echoes_by_post.setdefault(key, []).append(echo)
    results = []
    for post in prior_posts or []:
        pid, url = _pid(post), _purl(post)
        if pid in current_ids:
            continue
        refs = echoes_by_post.get(pid, []) + echoes_by_post.get(url, [])
        if len(refs) < min_echoes:
            continue
        signals = echo_signals(refs)
        demands = signals["comment_demand"]
        screenshots = signals["screenshot_repost"]
        # Backlash: echoes + demands weigh double, screenshots 1.5x.
        backlash = round(len(refs) + demands * 1.0 + screenshots * 0.5, 2)
        results.append(DeletedPost(
            post_id=pid,
            post_url=url,
            last_seen_at=_seen(post),
            echo_count=len(refs),
            demand_count=demands,
            backlash_score=backlash,
        ))
    results.sort(key=lambda d: (-d.backlash_score, -d.echo_count))
    return results


def orphan_echoes(prior_posts, echoes) -> list[DeletedEcho]:
    """Echoes referencing posts we never captured — not claimed as
    deletions, but returned so an operator can decide whether to add
    the post to the manual bookmark queue."""
    known = set()
    for post in prior_posts or []:
        pid = post["post_id"] if isinstance(post, dict) else post.post_id
        url = post["post_url"] if isinstance(post, dict) else post.post_url
        known.add(pid)
        known.add(url)
    orphans = []
    for echo in echoes or []:
        key = echo.references_post_id or echo.references_post_url
        if key and key not in known:
            orphans.append(echo)
    return orphans
