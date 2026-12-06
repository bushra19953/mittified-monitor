"""STRICT privacy-boundary enforcement (SOP task 59 + CONTRACT hard rules).

This module is the single enforcement point for the privacy boundary.
Every automated entry point in this slice MUST call
:func:`check_public_source` before accepting data, and every test that
proves a gate must go through it — a gate that is computed but never read
is a failed gate.

Rules enforced here:
- NEVER automate scraping of private DMs, WhatsApp chats, or closed groups.
- Human-forwarded tips are MANUAL inputs only (``submit_manual_tip``).
  They are recorded for the human operator and are never fed to automated
  collectors, never auto-published, and never used by automated scoring.
- Any input claiming a private origin is REJECTED by the collectors
  (``PrivacyViolation`` carrying a ``blocked_reason``).
- Public data only: youtube | instagram | x | facebook | tiktok | news
  public surfaces, RSS, official embeds, public search.

No network calls are made here; this is pure validation of supplied data.
"""

from __future__ import annotations

from .comment_models import ManualTip

PUBLIC_PLATFORMS = frozenset(
    {"youtube", "instagram", "x", "facebook", "tiktok", "news"}
)

# Source kinds the automated collectors refuse outright.
PRIVATE_SOURCE_KINDS = frozenset(
    {
        "dm",
        "direct_message",
        "private_message",
        "whatsapp_chat",
        "whatsapp",
        "closed_group",
        "private_group",
        "secret_group",
        "private_channel",
    }
)

# URL/host markers that indicate a private surface. A match means the
# input did not come from a public feed and must be refused.
PRIVATE_URL_MARKERS = (
    "wa.me/",
    "whatsapp.com",
    "api.whatsapp.com",
    "instagram.com/direct",
    "facebook.com/messages",
    "m.me/",
    "messenger.com/t/",
    "discord.com/channels/@me",
    "t.me/c/",  # Telegram private group/channel numeric id
    "signal.org",
    "messages.google.com",
)

# Words in a free-text origin note that mark a private origin.
PRIVATE_ORIGIN_WORDS = (
    "whatsapp",
    "private dm",
    "direct message",
    "closed group",
    "private group",
    "secret group",
    "personal chat",
    "inbox screenshot",
)


class PrivacyViolation(ValueError):
    """Raised when data violates the task-59 privacy boundary.

    Carries ``blocked_reason`` so every refusal names its reason in code
    (CONTRACT: every gate that blocks must name its refusal reason).
    """

    def __init__(self, blocked_reason: str, detail: str = ""):
        self.blocked_reason = blocked_reason
        self.detail = detail
        super().__init__(f"{blocked_reason}: {detail}" if detail else blocked_reason)


def _looks_private_url(source_url: str) -> bool:
    url = (source_url or "").lower()
    return any(marker in url for marker in PRIVATE_URL_MARKERS)


def _looks_private_origin(origin_note: str) -> bool:
    note = (origin_note or "").lower()
    return any(word in note for word in PRIVATE_ORIGIN_WORDS)


def check_public_source(
    *,
    platform: str,
    source_url: str = "",
    source_kind: str = "public",
    origin_note: str = "",
) -> None:
    """Gate: allow only public-surface data into automated collection.

    Raises :class:`PrivacyViolation` (with ``blocked_reason``) when the
    input is from a private DM, WhatsApp chat, closed group, or any other
    non-public surface. Returns ``None`` on pass.

    Call this at EVERY automated entry point before the data is stored,
    scored, or merged. A caller that skips it is a bypass and must be
    treated as a failed gate.
    """
    kind = (source_kind or "").strip().lower()
    if kind in PRIVATE_SOURCE_KINDS:
        raise PrivacyViolation(
            "PRIVATE_SOURCE",
            f"source_kind={kind!r} is a private surface; "
            "automated collection is forbidden (task 59).",
        )
    if kind not in ("public", "manual_tip"):
        raise PrivacyViolation(
            "UNKNOWN_SOURCE_KIND",
            f"source_kind={kind!r} is not a recognised public source; "
            "refusing rather than guessing.",
        )
    plat = (platform or "").strip().lower()
    if plat not in PUBLIC_PLATFORMS:
        raise PrivacyViolation(
            "NOT_PUBLIC_PLATFORM",
            f"platform={platform!r} is not a public collection surface.",
        )
    if _looks_private_url(source_url):
        raise PrivacyViolation(
            "PRIVATE_URL",
            f"source_url={source_url!r} points at a private surface "
            "(DM / WhatsApp / closed group); refusing.",
        )
    if _looks_private_origin(origin_note):
        raise PrivacyViolation(
            "PRIVATE_ORIGIN",
            "origin note describes a private DM / WhatsApp chat / "
            "closed group; refusing.",
        )


def check_comment_public(comment) -> None:
    """Gate a single Comment record before it enters any pipeline."""
    check_public_source(
        platform=comment.platform,
        source_url=comment.post_url,
        source_kind=comment.source,
    )


def check_thread_public(thread) -> None:
    """Gate a whole CommentThread (and every comment in it)."""
    check_public_source(
        platform=thread.platform,
        source_url=thread.post_url,
        source_kind="public",
    )
    for comment in thread.comments:
        check_comment_public(comment)


def submit_manual_tip(
    *,
    tip_id: str,
    text: str,
    source_url: str = "",
    submitted_by: str = "",
    origin_note: str = "",
) -> ManualTip:
    """Record a HUMAN-forwarded tip as a manual input only (task 59).

    This is the ONLY path by which human-forwarded material enters the
    system, and it never touches automated collectors: the returned tip
    is flagged manual, is never auto-published, and must be excluded
    from automated scoring/merging by every downstream consumer.

    A tip whose claimed origin is a private DM / WhatsApp chat / closed
    group is still recorded (the human already holds it) but flagged
    ``origin_private=True`` with ``blocked_reason="PRIVATE_ORIGIN_MANUAL_ONLY"``
    so no automated path can ever use it. Provenance is mandatory:
    ``submitted_by`` and ``origin_note`` must both be non-empty, otherwise
    the tip is refused — unattributed material is not taken in.
    """
    if not (submitted_by or "").strip():
        raise PrivacyViolation(
            "MISSING_TIP_PROVENANCE",
            "manual tips require a named submitter; refusing unattributed tip.",
        )
    if not (origin_note or "").strip():
        raise PrivacyViolation(
            "MISSING_TIP_PROVENANCE",
            "manual tips require an origin note (where the human got it); "
            "refusing unattributed tip.",
        )
    origin_private = _looks_private_origin(origin_note) or _looks_private_url(
        source_url
    )
    return ManualTip(
        tip_id=tip_id,
        text=text,
        source_url=source_url,
        submitted_by=submitted_by,
        origin_note=origin_note,
        origin_private=origin_private,
        blocked_reason="PRIVATE_ORIGIN_MANUAL_ONLY" if origin_private else "",
    )
