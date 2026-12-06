"""Fixtures for s06_comments tests.

All handles, URLs, and names are FICTIONAL stand-ins (alpha/beta
creators, fake video ids). No real platform calls, no real personal data.
"""

import os
import sys

import pytest

# src/ (core models/store) and this slice dir on sys.path.
SLICE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(os.path.dirname(SLICE_DIR))  # mittified_monitor/
SRC_DIR = os.path.join(PROJECT_ROOT, "src")
for _p in (SRC_DIR, SLICE_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Register the slice as the `s06_comments` package so its relative
# imports work (the slice is a proper package, not loose top-level files).
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "s06_comments", os.path.join(SLICE_DIR, "__init__.py"),
    submodule_search_locations=[SLICE_DIR])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["s06_comments"] = _pkg
_spec.loader.exec_module(_pkg)

from s06_comments.comment_models import (  # noqa: E402
    Comment, CommentThread, DeletedEcho, StoryEvent,
)


def make_comment(text, *, comment_id="c1", platform="youtube",
                 post_url="https://www.youtube.com/watch?v=FAKE0001",
                 post_id="FAKE0001", author="@fan_one", likes=0,
                 reply_count=0, is_pinned=False, created_at="2026-12-01T10:00:00+00:00",
                 is_creator_reply=False, source="public"):
    return Comment(
        comment_id=comment_id, platform=platform, post_url=post_url,
        post_id=post_id, author_handle=author, text=text, likes=likes,
        reply_count=reply_count, is_pinned=is_pinned, created_at=created_at,
        is_creator_reply=is_creator_reply, source=source,
    )


def make_thread(comments, *, thread_id="t1", platform="youtube",
                post_url="https://www.youtube.com/watch?v=FAKE0001",
                post_id="FAKE0001", creator="@alpha_creator",
                captured_at="2026-12-01T12:00:00+00:00"):
    return CommentThread(
        thread_id=thread_id, platform=platform, post_url=post_url,
        post_id=post_id, creator_handle=creator, comments=list(comments),
        captured_at=captured_at,
    )


def make_event(entities, *, platform="youtube", url="https://www.youtube.com/watch?v=FAKE0001",
               at="2026-12-01T10:00:00+00:00", creator="@alpha_creator",
               kind="comment", text="", origin_url=""):
    return StoryEvent(
        platform=platform, source_url=url, captured_at=at,
        creator_handle=creator, kind=kind, text=text,
        entities=list(entities), origin_url=origin_url,
    )


@pytest.fixture
def tmp_store(tmp_path):
    """A JsonlStore rooted in a temp dir (no writes to the real data dir)."""
    from mittified_monitor.core.store import JsonlStore

    return JsonlStore("evidence", base=str(tmp_path))
