"""Ban-risk ceiling — SOP task 4.

Hard ceiling: if a surface demands a login-wall bypass, a paid proxy, a
paid tool / paid API key, or presents a captcha wall, scraping there is
DROPPED — never worked around. The surface falls back to the human-assisted
manual bookmark queue or a cross-platform mirror. Every drop names its
refusal reason (contract: blocked_reason, no silent bypass).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from mittified_monitor.core.models import data_dir, utcnow
from mittified_monitor.core.store import JsonlStore

# Demands that trip the ceiling, in evaluation order.
DEMAND_LOGIN_WALL = "login_wall"
DEMAND_PAID_PROXY = "paid_proxy"
DEMAND_PAID_TOOL = "paid_tool"
DEMAND_CAPTCHA = "captcha"
DEMAND_OK = "ok"

DROP_DEMANDS = (DEMAND_LOGIN_WALL, DEMAND_PAID_PROXY, DEMAND_PAID_TOOL, DEMAND_CAPTCHA)


def classify_demand(
    *,
    requires_login: bool = False,
    requires_paid_proxy: bool = False,
    requires_paid_tool: bool = False,
    requires_api_key: bool = False,
    captcha: bool = False,
    response_class: str | None = None,
) -> str:
    """Classify what a surface is demanding. Anything but 'ok' trips the ceiling."""
    if requires_login or response_class == "login_wall":
        return DEMAND_LOGIN_WALL
    if requires_paid_proxy:
        return DEMAND_PAID_PROXY
    if requires_paid_tool or requires_api_key:
        return DEMAND_PAID_TOOL
    if captcha or response_class == "captcha":
        return DEMAND_CAPTCHA
    return DEMAND_OK


@dataclass
class CeilingDecision:
    platform: str
    demand: str
    allowed: bool
    blocked_reason: str = ""
    fallback: str = ""  # manual_bookmark_queue | cross_platform_mirror


class BanRiskCeiling:
    """Enforce the hard ban-risk ceiling for one platform at a time."""

    def __init__(self, bookmarks: "BookmarkQueue | None" = None):
        self.bookmarks = bookmarks

    def evaluate(self, platform: str, demand: str) -> CeilingDecision:
        if demand == DEMAND_OK:
            return CeilingDecision(platform=platform, demand=demand, allowed=True)
        if demand == DEMAND_CAPTCHA:
            fallback = "cross_platform_mirror"
        else:
            fallback = "manual_bookmark_queue"
        return CeilingDecision(
            platform=platform,
            demand=demand,
            allowed=False,
            blocked_reason=(
                f"{demand}: surface demands {demand.replace('_', ' ')} — "
                "dropped per ban-risk ceiling (task 4); no bypass, no proxy, no payment"
            ),
            fallback=fallback,
        )

    def drop_surface(self, platform: str, demand: str, source_url: str = "") -> CeilingDecision:
        """Drop the surface and queue the URL for human-assisted bookmarking."""
        decision = self.evaluate(platform, demand)
        if not decision.allowed and self.bookmarks is not None and source_url:
            self.bookmarks.add(source_url, platform, decision.blocked_reason)
        return decision


class BookmarkQueue:
    """Human-assisted manual bookmark queue (append-only JSONL, task 4/12).

    A human pastes/bookmarks the URL later; the queue never fetches it
    automatically, so a dropped surface stays dropped.
    """

    def __init__(self, base: str | None = None):
        self.store = JsonlStore("bookmarks", base=base or data_dir())

    def add(self, url: str, platform: str, reason: str) -> dict:
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"bookmark URL must be http(s): {url!r}")
        record = {
            "url": url,
            "platform": platform,
            "reason": reason,
            "status": "pending",
            "created_at": utcnow(),
            "note": "",
        }
        self.store.append(record)
        return record

    def pending(self) -> list[dict]:
        """Pending bookmarks, latest status per URL wins (append-only store)."""
        latest: dict[str, dict] = {}
        for rec in self.store.read_all():
            latest[rec["url"]] = rec
        return [r for r in latest.values() if r.get("status") == "pending"]

    def resolve(self, url: str, note: str = "") -> dict:
        record = {
            "url": url,
            "platform": "",
            "reason": "",
            "status": "resolved",
            "created_at": utcnow(),
            "note": note,
        }
        self.store.append(record)
        return record


def mirror_candidates(platform: str) -> list[str]:
    """Cross-platform mirrors to check instead of a dropped surface."""
    return {
        "tiktok": ["youtube_shorts_reposts", "instagram_reels_reposts", "x_clip_accounts"],
        "instagram": ["youtube_shorts_reposts", "x_clip_accounts", "facebook_reposts"],
        "x": ["news_desk_rss", "youtube_commentary", "instagram_reposts"],
        "facebook": ["news_desk_rss", "youtube_commentary"],
        "youtube": ["news_desk_rss", "x_clip_accounts"],
        "news": ["youtube_commentary", "x_clip_accounts"],
    }.get(platform, ["news_desk_rss"])
