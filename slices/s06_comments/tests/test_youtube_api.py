"""Tests for the YouTube Data API v3 comment adapter.

Fixtures only: hand-built API-response dicts in the documented shape,
a fake transport, a fake clock. No network, no real key, no real
personal data. A test that needs a key must FAIL — the adapter ships
with the key slot empty (see MissingApiKeyError test).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from s06_comments.youtube_api import (
    DEFAULT_BUDGET_UNITS,
    ApiError,
    ApiPausedError,
    MissingApiKeyError,
    QuotaExhaustedError,
    QuotaLedger,
    YoutubeCommentClient,
    estimate_comments,
    estimate_units,
    load_api_key,
    parse_comment_thread_page,
    video_id_from_url,
)

FAKE_VIDEO = "FAKE0001AAA"  # 11 chars, fictional stand-in id


def _page_payload(*, next_token=None):
    return {
        "kind": "youtube#commentThreadListResponse",
        "pageInfo": {"totalResults": 2, "resultsPerPage": 2},
        "nextPageToken": next_token,
        "items": [
            {
                "id": "thread-1",
                "snippet": {
                    "videoId": FAKE_VIDEO,
                    "topLevelComment": {
                        "id": "c1",
                        "snippet": {
                            "authorDisplayName": "@fan_one",
                            "textOriginal": "suboot dikhao bhai, full clip kahan hai?",
                            "textDisplay": "suboot dikhao bhai",
                            "likeCount": 12,
                            "publishedAt": "2026-12-01T10:00:00Z",
                            "totalReplyCount": 1,
                        },
                    },
                    "totalReplyCount": 1,
                },
                "replies": {
                    "comments": [
                        {
                            "id": "c1r1",
                            "snippet": {
                                "authorDisplayName": "@alpha_creator",
                                "textOriginal": "coming soon",
                                "likeCount": 3,
                                "publishedAt": "2026-12-01T11:00:00Z",
                            },
                        }
                    ]
                },
            },
            {
                "id": "thread-2",
                "snippet": {
                    "videoId": FAKE_VIDEO,
                    "topLevelComment": {
                        "id": "c2",
                        "snippet": {
                            "authorDisplayName": "@fan_two",
                            "textOriginal": "fake drama, views k liye",
                            "likeCount": 5,
                            "publishedAt": "2026-12-01T10:05:00Z",
                            "totalReplyCount": 0,
                        },
                    },
                },
            },
        ],
    }


def _pt_noon(day="2026-12-06"):
    """Fixed Pacific-time clock for the ledger (UTC 20:00 = PT 12:00)."""
    return datetime(2026, 12, 6, 20, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# URL parsing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/watch?v=FAKE0001AAA", FAKE_VIDEO),
    ("https://www.youtube.com/watch?v=FAKE0001AAA&t=42s", FAKE_VIDEO),
    ("https://www.youtube.com/shorts/FAKE0001AAA", FAKE_VIDEO),
    ("https://youtu.be/FAKE0001AAA", FAKE_VIDEO),
    ("https://www.youtube.com/live/FAKE0001AAA?feature=share", FAKE_VIDEO),
])
def test_video_id_from_url(url, expected):
    assert video_id_from_url(url) == expected


def test_video_id_from_url_rejects_garbage():
    with pytest.raises(ValueError, match="no YouTube video id"):
        video_id_from_url("https://www.youtube.com/")
    with pytest.raises(ValueError, match="no YouTube video id"):
        video_id_from_url("not a url")


# ---------------------------------------------------------------------------
# Response parsing (pure — no network)
# ---------------------------------------------------------------------------

def test_parse_page_yields_thread_and_replies():
    thread, nxt = parse_comment_thread_page(
        _page_payload(), video_id=FAKE_VIDEO, creator_handle="@alpha_creator")
    assert thread.platform == "youtube"
    assert thread.post_id == FAKE_VIDEO
    assert thread.post_url == f"https://www.youtube.com/watch?v={FAKE_VIDEO}"
    assert nxt is None
    assert [c.comment_id for c in thread.comments] == ["c1", "c1r1", "c2"]
    top = thread.comments[0]
    assert top.text == "suboot dikhao bhai, full clip kahan hai?"
    assert top.likes == 12 and top.reply_count == 1
    assert top.source == "public"
    reply = thread.comments[1]
    assert reply.reply_count == 0  # replies carry no reply count
    assert reply.created_at == "2026-12-01T11:00:00Z"


def test_parse_page_returns_next_token():
    _, nxt = parse_comment_thread_page(
        _page_payload(next_token="PAGE2"), video_id=FAKE_VIDEO)
    assert nxt == "PAGE2"


def test_parse_page_tolerates_missing_fields():
    thread, _ = parse_comment_thread_page({"items": [{"snippet": {}}]},
                                          video_id=FAKE_VIDEO)
    assert thread.comments == []
    thread, _ = parse_comment_thread_page({}, video_id=FAKE_VIDEO)
    assert thread.comments == []


# ---------------------------------------------------------------------------
# Quota math
# ---------------------------------------------------------------------------

def test_estimate_units_and_comments():
    assert estimate_units(30, pages_per_video=1) == 30
    assert estimate_units(30, pages_per_video=12) == 360
    assert estimate_units(100, pages_per_video=12) == 1200
    assert estimate_units(0) == 0
    # 1 unit buys up to 100 top-level comments.
    assert estimate_comments(1) == 100
    assert estimate_comments(10_000) == 1_000_000
    with pytest.raises(ValueError):
        estimate_units(1, pages_per_video=0)


# ---------------------------------------------------------------------------
# Ledger
# ---------------------------------------------------------------------------

def test_ledger_spend_remaining_and_rollover(tmp_path):
    path = tmp_path / "quota.json"
    ledger = QuotaLedger(path, now=_pt_noon)
    assert ledger.units_used == 0
    assert ledger.remaining(DEFAULT_BUDGET_UNITS) == DEFAULT_BUDGET_UNITS
    assert ledger.spend(30) == 30
    assert ledger.remaining(DEFAULT_BUDGET_UNITS) == DEFAULT_BUDGET_UNITS - 30
    # Same file reloaded keeps the spend.
    assert QuotaLedger(path, now=_pt_noon).units_used == 30
    # Next Pacific day zeroes it.
    nxt = lambda: datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
    assert QuotaLedger(path, now=nxt).units_used == 0


def test_ledger_check_raises_when_budget_spent(tmp_path):
    ledger = QuotaLedger(tmp_path / "quota.json", now=_pt_noon)
    ledger.spend(DEFAULT_BUDGET_UNITS)
    with pytest.raises(QuotaExhaustedError, match="Daily comment budget spent"):
        ledger.check()


def test_ledger_pause_until_reset(tmp_path):
    ledger = QuotaLedger(tmp_path / "quota.json", now=_pt_noon)
    until = ledger.pause_until_reset("HTTP 403 quotaExceeded")
    assert until.startswith("2026-12-07T00:00:00")
    assert ledger.is_paused()
    with pytest.raises(ApiPausedError, match="PAUSED"):
        ledger.check()
    # After the pause expires the breaker clears.
    later = lambda: datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)
    assert QuotaLedger(tmp_path / "quota.json", now=later).is_paused() is False


# ---------------------------------------------------------------------------
# Key loading / missing key
# ---------------------------------------------------------------------------

def test_load_api_key_empty_when_nothing_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("MITTIFIED_YOUTUBE_API_KEY", raising=False)
    assert load_api_key() == ""
    assert load_api_key(key_file=tmp_path / "nope.txt") == ""


def test_load_api_key_from_env_and_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MITTIFIED_YOUTUBE_API_KEY", "  ENVKEY  ")
    assert load_api_key() == "ENVKEY"
    monkeypatch.delenv("MITTIFIED_YOUTUBE_API_KEY")
    key_file = tmp_path / "youtube_api_key.txt"
    key_file.write_text("FILEKEY\n", encoding="utf-8")
    assert load_api_key(key_file=key_file) == "FILEKEY"


def test_client_refuses_without_key(tmp_path):
    ledger = QuotaLedger(tmp_path / "quota.json", now=_pt_noon)
    with pytest.raises(MissingApiKeyError) as exc:
        YoutubeCommentClient("", ledger)
    msg = str(exc.value)
    # The error must carry the exact ask, not just "no key".
    assert "MITTIFIED_YOUTUBE_API_KEY" in msg
    assert "YouTube Data API v3" in msg
    assert "$0" in msg


# ---------------------------------------------------------------------------
# Client with a fake transport (no network)
# ---------------------------------------------------------------------------

def _client(tmp_path, transport, *, budget=DEFAULT_BUDGET_UNITS):
    ledger = QuotaLedger(tmp_path / "quota.json", now=_pt_noon)
    return YoutubeCommentClient(
        "FAKEKEY", ledger, transport=transport, sleep=lambda s: None,
        budget=budget, min_interval_s=0)


def test_fetch_one_page_spends_one_unit(tmp_path):
    calls = []

    def transport(url, params):
        calls.append(params)
        return 200, _page_payload()

    client = _client(tmp_path, transport)
    thread = client.fetch_threads(FAKE_VIDEO)
    assert len(thread.comments) == 3
    assert len(calls) == 1
    assert calls[0]["videoId"] == FAKE_VIDEO
    assert calls[0]["part"] == "snippet,replies"
    assert calls[0]["order"] == "time"
    assert client.ledger.units_used == 1


def test_fetch_paginates_until_no_token(tmp_path):
    pages = [_page_payload(next_token="PAGE2"), _page_payload()]

    def transport(url, params):
        return 200, pages.pop(0)

    client = _client(tmp_path, transport)
    thread = client.fetch_threads(FAKE_VIDEO, max_pages=5)
    assert len(thread.comments) == 6  # 3 per page x 2 pages
    assert client.ledger.units_used == 2


def test_fetch_stops_at_budget_without_calling(tmp_path):
    calls = []

    def transport(url, params):
        calls.append(params)
        return 200, _page_payload()

    client = _client(tmp_path, transport, budget=1)
    client.fetch_threads(FAKE_VIDEO, max_pages=1)  # spends the 1 unit
    assert client.ledger.units_used == 1
    with pytest.raises(QuotaExhaustedError):
        client.fetch_threads(FAKE_VIDEO, max_pages=1)
    assert len(calls) == 1  # no second HTTP call was attempted


def test_fetch_first_50_uses_one_small_page(tmp_path):
    calls = []

    def transport(url, params):
        calls.append(params)
        return 200, _page_payload()

    client = _client(tmp_path, transport)
    thread = client.fetch_first_50(FAKE_VIDEO)
    assert calls[0]["maxResults"] == "50"
    assert calls[0]["order"] == "time"
    assert client.ledger.units_used == 1
    assert len(thread.comments) == 3


def test_quota_403_trips_breaker_and_pauses(tmp_path):
    def transport(url, params):
        return 403, {"error": {
            "message": "quota exceeded",
            "errors": [{"reason": "quotaExceeded"}]}}

    client = _client(tmp_path, transport)
    with pytest.raises(ApiPausedError, match="Circuit breaker"):
        client.fetch_threads(FAKE_VIDEO)
    # The failed call still cost 1 unit (Google charges invalid requests).
    assert client.ledger.units_used == 1
    assert client.ledger.is_paused()
    # A second fetch refuses BEFORE any HTTP call.
    with pytest.raises(ApiPausedError, match="PAUSED"):
        client.fetch_threads(FAKE_VIDEO)


def test_rate_limit_429_trips_breaker(tmp_path):
    def transport(url, params):
        return 429, {"error": {
            "message": "rate limited",
            "errors": [{"reason": "rateLimitExceeded"}]}}

    client = _client(tmp_path, transport)
    with pytest.raises(ApiPausedError, match="Circuit breaker"):
        client.fetch_threads(FAKE_VIDEO)
    assert client.ledger.is_paused()


def test_bad_key_is_api_error_not_pause(tmp_path):
    def transport(url, params):
        return 403, {"error": {
            "message": "bad key",
            "errors": [{"reason": "keyInvalid"}]}}

    client = _client(tmp_path, transport)
    with pytest.raises(ApiError, match="key rejected"):
        client.fetch_threads(FAKE_VIDEO)
    assert client.ledger.is_paused() is False


def test_fetch_validates_inputs(tmp_path):
    client = _client(tmp_path, lambda u, p: (200, _page_payload()))
    with pytest.raises(ValueError, match="video id"):
        client.fetch_threads("too-short")
    with pytest.raises(ValueError, match="order"):
        client.fetch_threads(FAKE_VIDEO, order="bogus")
    with pytest.raises(ValueError, match="max_results"):
        client.fetch_threads(FAKE_VIDEO, max_results=101)
    with pytest.raises(ValueError, match="max_pages"):
        client.fetch_threads(FAKE_VIDEO, max_pages=0)


def test_ledger_file_is_plain_json(tmp_path):
    ledger = QuotaLedger(tmp_path / "quota.json", now=_pt_noon)
    ledger.spend(7)
    raw = json.loads((tmp_path / "quota.json").read_text(encoding="utf-8"))
    assert raw["units_used"] == 7
    assert raw["date_pt"] == "2026-12-06"
