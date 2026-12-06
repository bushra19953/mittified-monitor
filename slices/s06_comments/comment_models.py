"""Slice-local dataclasses for s06_comments (tasks 51-60).

These extend the parent-owned core models (``core.models``) with the
comment-level records this slice needs. Core models are never edited; any
field the core lacks lives here and is noted in the slice report.

All timestamps are ISO-8601 UTC strings. All handles/URLs in fixtures are
fictional stand-ins — never real creators, phones, or personal data.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mittified_monitor.core.models import utcnow


@dataclass
class Comment:
    """One public comment on a post/video (tasks 49-55 input)."""

    comment_id: str
    platform: str  # youtube | instagram | x | facebook | tiktok | news
    post_url: str  # public URL of the post/video the comment sits on
    post_id: str  # platform post id
    author_handle: str
    text: str
    likes: int = 0
    reply_count: int = 0
    is_pinned: bool = False
    created_at: str = ""
    is_creator_reply: bool = False  # reply posted by the post owner
    # Provenance: "public" (default, automated collection) or "manual_tip"
    # (human-forwarded, see privacy.submit_manual_tip). Any other value is
    # rejected by privacy.check_public_source.
    source: str = "public"


@dataclass
class CommentThread:
    """A comment section snapshot for one public post (task 52)."""

    thread_id: str
    platform: str
    post_url: str
    post_id: str
    creator_handle: str
    comments: list = field(default_factory=list)  # list[Comment]
    captured_at: str = ""


@dataclass
class ProofRequestGroup:
    """Repeated proof requests / unanswered questions, grouped (task 51)."""

    signature: str  # normalized question signature
    representative_text: str
    count: int = 0
    platforms: list = field(default_factory=list)
    post_urls: list = field(default_factory=list)
    first_seen_at: str = ""
    last_seen_at: str = ""
    unanswered: bool = True
    sample_comment_ids: list = field(default_factory=list)
    brewing_score: float = 0.0


@dataclass
class DeletedEcho:
    """An echo of a deleted post: fan-page screenshot, repost, demand (task 53)."""

    echo_id: str
    platform: str
    source_url: str
    text: str
    references_post_url: str = ""
    references_post_id: str = ""
    # screenshot_repost | comment_demand | fan_page_post | mention
    kind: str = "mention"
    captured_at: str = ""


@dataclass
class DeletedPost:
    """A post confirmed deleted from supplied snapshots + echoes (task 53)."""

    post_id: str
    post_url: str
    last_seen_at: str = ""
    echo_count: int = 0
    demand_count: int = 0
    backlash_score: float = 0.0


@dataclass
class FrictionVerdict:
    """Two-way friction check (task 54). Gate result — read it, never ignore it."""

    verdict: str  # verified | one_sided | unverified
    side_a_score: float = 0.0  # A's section targeting B
    side_b_score: float = 0.0  # B's section targeting A
    side_a_targeting: int = 0
    side_b_targeting: int = 0
    blocked_reason: str = ""  # "" when verified; else the refusal reason

    @property
    def is_beef_real(self) -> bool:
        return self.verdict == "verified"


@dataclass
class StoryEvent:
    """One chatter event inside a living story trail (task 56)."""

    platform: str
    source_url: str
    captured_at: str
    creator_handle: str
    kind: str = "comment"  # comment | post | clip | news | mention
    text: str = ""
    entities: list = field(default_factory=list)
    origin_url: str = ""  # canonical origin when this is a re-upload/mirror


@dataclass
class StoryTrail:
    """Merged chatter about one dispute across all surfaces (task 56)."""

    trail_id: str
    dispute_key: str
    entities: list = field(default_factory=list)
    events: list = field(default_factory=list)  # list[StoryEvent], chronological
    surfaces: list = field(default_factory=list)
    earliest_receipt_at: str = ""
    earliest_receipt_url: str = ""
    status: str = "living"  # living | cold
    updated_at: str = ""


@dataclass
class ConvergenceLock:
    """Cross-platform convergence lock (task 57)."""

    lock_id: str
    dispute_key: str
    surfaces: list = field(default_factory=list)
    first_seen_at: str = ""
    locked_at: str = ""
    independent: bool = False
    blocked_reason: str = ""  # "" when locked; else why it did not lock


@dataclass
class TemperatureTag:
    """Audience temperature tag for one lead (task 58)."""

    tag: str  # outrage | rivalry | curiosity
    outrage_score: float = 0.0
    rivalry_score: float = 0.0
    curiosity_score: float = 0.0
    reason: str = ""
    decided_at: str = field(default_factory=utcnow)


@dataclass
class ManualTip:
    """A human-forwarded tip, recorded as a MANUAL input only (task 59).

    Never fed to automated collectors, never auto-published. A tip whose
    claimed origin is a private DM / WhatsApp chat / closed group is kept
    visible to the human operator but flagged origin_private=True and is
    excluded from every automated path (see privacy.submit_manual_tip).
    """

    tip_id: str
    text: str
    source_url: str = ""
    submitted_by: str = ""
    origin_note: str = ""
    origin_private: bool = False
    blocked_reason: str = ""  # "" unless origin_private
    submitted_at: str = field(default_factory=utcnow)


@dataclass
class TopicMatch:
    """Non-creator public-controversy classification (task 60)."""

    topic: str  # cricket_psl | civic | tech_scam | other
    matched_terms: list = field(default_factory=list)
    score: float = 0.0
    is_non_creator: bool = False
    reason: str = ""
