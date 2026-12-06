"""End-to-end tests for pipeline.py — tasks 1–10 wired together.

All network is faked with recorded samples; no real platform is contacted.
"""

import os
import random

from ban_risk import BanRiskCeiling, BookmarkQueue
from change_detection import ChangeDetector
from circuit_breaker import CircuitBreaker
from conftest import FakeClock, RecordingSleeper
from feeds import FeedConfig, PublicFeedClient
from pacing import Pacer
from pipeline import run_surface_once


def _fixture(name):
    with open(os.path.join(os.path.dirname(__file__), "fixtures", name), "rb") as f:
        return f.read()


def _parts(tmp_path, transport):
    clock = FakeClock()
    sleeper = RecordingSleeper(clock)
    return {
        "client": PublicFeedClient(transport=transport),
        "detector": ChangeDetector(str(tmp_path / "seen.json")),
        "breaker": CircuitBreaker("news", cooldown_s=3600.0, clock=clock,
                                  state_path=str(tmp_path / "breaker.json")),
        "pacer": Pacer(clock=clock, sleep=sleeper, rng=random.Random(7)),
        "ceiling": BanRiskCeiling(bookmarks=BookmarkQueue()),
        "config": FeedConfig(name="ex", platform="news",
                             url="https://example.invalid/feed"),
    }


def test_happy_path_then_no_changes_second_run(tmp_path):
    def transport(url):
        return 200, {}, _fixture("sample_feed.xml")

    p = _parts(tmp_path, transport)
    first = run_surface_once(**p)
    assert first.ok is True
    assert (first.fetched, first.changed, first.ingested) == (3, 3, 3)

    p2 = _parts(tmp_path, transport)  # fresh detector/breaker, same state files
    second = run_surface_once(**p2)
    assert second.ok is True
    assert (second.fetched, second.changed, second.ingested) == (3, 0, 0)


def test_429_trips_breaker_and_second_call_is_skipped(tmp_path):
    def transport(url):
        return 429, {}, b"slow down"

    p = _parts(tmp_path, transport)
    first = run_surface_once(**p)
    assert first.ok is False
    assert "rate_limited" in first.blocked_reason
    assert first.ingested == 0

    second = run_surface_once(**p)
    assert second.skipped is True
    assert "rate_limited" in second.blocked_reason


def test_login_wall_drops_surface_and_queues_bookmark(tmp_path):
    def transport(url):
        return 403, {}, b"Please sign in to continue"

    p = _parts(tmp_path, transport)
    drops = []
    result = run_surface_once(on_drop=lambda plat, dec: drops.append((plat, dec)), **p)
    assert result.ok is False
    assert "login_wall" in result.blocked_reason
    assert len(drops) == 1
    assert drops[0][1].fallback == "manual_bookmark_queue"
    assert len(p["ceiling"].bookmarks.pending()) == 1


def test_blank_response_pauses_platform(tmp_path):
    def transport(url):
        return 200, {}, b"   "

    p = _parts(tmp_path, transport)
    result = run_surface_once(**p)
    assert result.ok is False
    assert "blank" in result.blocked_reason
    assert result.ingested == 0
    assert p["breaker"].allow() is False
