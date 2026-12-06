"""Arctic Shift Reddit adapter tests — fixture bytes only, no network.

The adapter reads the Arctic Shift public archive API, NOT reddit.com
(Reddit's own .rss/.json are dead — see test_reddit.py). Fixture payload
is shaped on the real live response (verified 2026-12-06 ~02:00 UTC:
HTTP 200, r/Pakistan posts 0.4h old) with fixture values throughout.
"""

import os
import urllib.error
import urllib.parse
from datetime import datetime, timezone

import pytest

import reddit_arctic
from reddit_arctic import ArcticShiftAdapter

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")
NOW = "2026-12-06T02:00:00+00:00"


def _bytes(name: str) -> bytes:
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


@pytest.fixture(autouse=True)
def _reset_host_clock():
    reddit_arctic._HOST_LAST_FETCH.clear()
    yield
    reddit_arctic._HOST_LAST_FETCH.clear()


def _adapter(raw: bytes, subreddits=("Pakistan",)) -> ArcticShiftAdapter:
    # One subreddit by default: the fixture opener returns the same
    # payload for every subreddit, so two subreddits would double it.
    return ArcticShiftAdapter(
        subreddits=list(subreddits), opener=lambda url: raw,
        sleep=lambda s: None, min_interval_s=0)


def test_fixture_posts_parse_to_reddit_packets():
    packets = _adapter(_bytes("arctic_shift_sample.json")).fetch(now=NOW)
    assert len(packets) == 2
    first, second = packets
    assert first.platform == "reddit"
    assert first.kind == "post"
    assert first.text == "Fixture post about a creator drama thread"
    assert first.source_url == (
        "https://www.reddit.com/r/Pakistan/comments/abc1234/"
        "fixture_post_about_a_creator/")
    assert first.creator_handle == "fixture_user_one"
    assert first.captured_at == NOW
    assert first.metrics["published"] == datetime.fromtimestamp(
        1764931200, tz=timezone.utc).isoformat()
    assert first.metrics["score"] == 42
    assert first.metrics["num_comments"] == 17
    assert first.metrics["subreddit"] == "Pakistan"
    assert first.metrics["source"] == "arctic_shift"
    assert first.metrics["selftext_excerpt"] == \
        "Some fixture body text about the thread."
    assert first.packet_id.startswith("reddit-")
    assert second.text == "Third fixture post, no selftext"
    assert second.creator_handle == "fixture_user_two"
    assert second.metrics["subreddit"] == "PAK"
    assert "selftext_excerpt" not in second.metrics


def test_deleted_author_and_untitled_posts_are_skipped():
    """[deleted] authors carry no attribution (task 17) and untitled
    posts are unusable — both must be skipped, never stored."""
    packets = _adapter(_bytes("arctic_shift_sample.json")).fetch(now=NOW)
    titles = [p.text for p in packets]
    assert "Deleted-author post must be skipped" not in titles
    assert "" not in titles


def test_packet_ids_are_deterministic():
    adapter = _adapter(_bytes("arctic_shift_sample.json"))
    ids_first = [p.packet_id for p in adapter.fetch(now=NOW)]
    ids_second = [p.packet_id for p in adapter.fetch(now=NOW)]
    assert ids_first == ids_second
    assert len(set(ids_first)) == len(ids_first)


def test_after_window_derives_from_sweep_time():
    """after = sweep time minus window_hours (48h default), as a date."""
    seen_urls: list[str] = []

    def opener(url: str) -> bytes:
        seen_urls.append(url)
        return _bytes("arctic_shift_sample.json")

    ArcticShiftAdapter(
        subreddits=["Pakistan"], opener=opener,
        sleep=lambda s: None, min_interval_s=0).fetch(now=NOW)
    query = urllib.parse.parse_qs(
        urllib.parse.urlparse(seen_urls[0]).query)
    assert query["after"] == ["2026-12-04"]
    assert query["subreddit"] == ["Pakistan"]
    assert query["sort"] == ["desc"]


def test_arctic_shift_timeout_error_raises_not_silent_empty():
    """Arctic Shift reports server-side timeouts as
    {"data": null, "error": "Timeout..."} — a real failure, never a
    silent zero-packet success."""
    raw = (b'{"data": null, '
           b'"error": "Timeout. Maybe slow down a bit"}')
    with pytest.raises(RuntimeError, match="Timeout"):
        _adapter(raw, subreddits=("Lahore",)).fetch(now=NOW)


def test_http_error_on_all_subreddits_raises():
    def opener(url: str) -> bytes:
        raise urllib.error.HTTPError(url, 503, "Unavailable", None, None)

    with pytest.raises(RuntimeError, match="all subreddits failed"):
        ArcticShiftAdapter(
            subreddits=["Pakistan"], opener=opener,
            sleep=lambda s: None, min_interval_s=0).fetch(now=NOW)


def test_one_failing_subreddit_does_not_kill_the_rest():
    """Surface independence: r/Lahore 422ing live must not lose the
    r/Pakistan packets fetched in the same pass."""
    def opener(url: str) -> bytes:
        if "subreddit=Lahore" in url:
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable", None, None)
        return _bytes("arctic_shift_sample.json")

    adapter = ArcticShiftAdapter(
        subreddits=["Pakistan", "Lahore"], opener=opener,
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch(now=NOW)
    assert len(packets) == 2
    assert {p.text for p in packets} == {
        "Fixture post about a creator drama thread",
        "Third fixture post, no selftext"}
    # ...and the contained failure stays visible, not silent.
    assert len(adapter.last_errors) == 1
    assert "Lahore" in adapter.last_errors[0]
    assert "422" in adapter.last_errors[0]


def test_bad_json_raises():
    with pytest.raises(RuntimeError, match="bad JSON"):
        _adapter(b"{not json", subreddits=("Pakistan",)).fetch(now=NOW)


def test_pacing_enforces_min_interval_between_hosts():
    """Two subreddit fetches on the same host must be paced >= 2s
    (SOP task 7); the injected sleep records the wait."""
    waits: list[float] = []

    ArcticShiftAdapter(
        subreddits=["Pakistan", "PAK"],
        opener=lambda url: _bytes("arctic_shift_sample.json"),
        sleep=waits.append, min_interval_s=2.0).fetch(now=NOW)
    assert waits and waits[0] > 0


# -- comments (Arctic Shift /api/comments/search?link_id=...) ----------

def _comment_adapter(raw: bytes) -> ArcticShiftAdapter:
    return ArcticShiftAdapter(
        opener=lambda url: raw, sleep=lambda s: None, min_interval_s=0)


def test_fixture_comments_parse_to_comment_packets():
    packets = _comment_adapter(
        _bytes("arctic_shift_comments_sample.json")
    ).fetch_comments_for_post("abc1234", now=NOW, limit=25)
    # 5 fixture comments: deleted author, AutoModerator notice and a
    # [removed] body are skipped; 2 real comments survive.
    assert len(packets) == 2
    first, second = packets
    assert first.platform == "reddit"
    assert first.kind == "comment"
    assert first.creator_handle == "fixture_commenter_one"
    assert first.text == "Fixture comment body about the thread"
    assert first.source_url == (
        "https://www.reddit.com/r/Pakistan/comments/abc1234/"
        "fixture_post_about_a_creator/cmt0001/")
    assert first.captured_at == NOW
    assert first.metrics["published"] == datetime.fromtimestamp(
        1764931300, tz=timezone.utc).isoformat()
    assert first.metrics["score"] == 5
    assert first.metrics["post_id"] == "abc1234"
    assert first.metrics["parent_id"] == "t3_abc1234"
    assert first.metrics["depth"] == 0
    assert first.metrics["subreddit"] == "Pakistan"
    assert first.metrics["source"] == "arctic_shift"
    assert second.creator_handle == "fixture_commenter_three"
    assert second.metrics["parent_id"] == "t1_cmt0001"
    assert second.metrics["depth"] == 1


def test_comment_packet_id_is_deterministic_per_comment():
    adapter = _comment_adapter(_bytes("arctic_shift_comments_sample.json"))
    first = adapter.fetch_comments_for_post("abc1234", now=NOW)[0]
    second = adapter.fetch_comments_for_post("abc1234", now=NOW)[0]
    assert first.packet_id == second.packet_id
    assert first.packet_id.startswith("reddit-")


def test_comment_query_uses_bare_link_id_and_limit():
    seen: list[str] = []

    def opener(url: str) -> bytes:
        seen.append(url)
        return _bytes("arctic_shift_comments_sample.json")

    ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None,
        min_interval_s=0).fetch_comments_for_post(
            "t3_abc1234", now=NOW, limit=25)
    assert len(seen) == 1
    assert "comments/search" in seen[0]
    assert "link_id=abc1234" in seen[0]  # t3_ prefix stripped
    assert "limit=25" in seen[0]
    assert "sort=desc" in seen[0]


def test_one_failing_post_does_not_kill_the_rest():
    def opener(url: str) -> bytes:
        if "link_id=badpost" in url:
            raise urllib.error.HTTPError(
                url, 422, "Unprocessable", None, None)
        return _bytes("arctic_shift_comments_sample.json")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(["goodpost", "badpost"], now=NOW)
    assert len(packets) == 2
    assert len(adapter.last_errors) == 1
    assert "badpost" in adapter.last_errors[0]
    assert "422" in adapter.last_errors[0]


def test_fetch_comments_all_fail_raises():
    def opener(url: str) -> bytes:
        raise urllib.error.HTTPError(url, 500, "Server Error", None, None)

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RuntimeError, match="all posts failed"):
        adapter.fetch_comments(["aaa", "bbb"], now=NOW)


def test_fetch_comments_empty_post_list_returns_empty():
    adapter = _comment_adapter(_bytes("arctic_shift_comments_sample.json"))
    assert adapter.fetch_comments([], now=NOW) == []


def test_post_ids_from_packets_filters_and_dedupes():
    rows = [
        {"platform": "reddit", "kind": "post",
         "source_url": "https://www.reddit.com/r/Pakistan/comments/abc1234/slug/",
         "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "source_url": "https://www.reddit.com/r/Karachi/comments/xyz9876/other/",
         "metrics": {}},
        {"platform": "reddit", "kind": "post",  # duplicate id
         "source_url": "https://www.reddit.com/r/Pakistan/comments/abc1234/slug/",
         "metrics": {}},
        {"platform": "youtube", "kind": "post",
         "source_url": "https://www.youtube.com/watch?v=abc1234",
         "metrics": {}},
        {"platform": "reddit", "kind": "comment",  # not a post
         "source_url": "https://www.reddit.com/r/Pakistan/comments/abc1234/slug/cmt1/",
         "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "source_url": "",  # no URL, no id
         "metrics": {"permalink": "/r/PAK/comments/qqq1111/slug/"}},
    ]
    assert reddit_arctic.post_ids_from_packets(rows) == [
        "abc1234", "xyz9876", "qqq1111"]


def test_collect_comments_writes_jsonl_and_leaves_input_untouched(tmp_path):
    import json

    from reddit_arctic import collect_comments_for_packets

    in_path = tmp_path / "in_packets.jsonl"
    rows = [
        {"platform": "reddit", "kind": "post",
         "source_url": "https://www.reddit.com/r/Pakistan/comments/abc1234/slug/"},
        {"platform": "reddit", "kind": "post",
         "source_url": "https://www.reddit.com/r/Karachi/comments/xyz9876/other/"},
        {"platform": "youtube", "kind": "post",
         "source_url": "https://www.youtube.com/watch?v=zzz"},
    ]
    in_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                       encoding="utf-8")
    before = in_path.read_bytes()
    out_path = tmp_path / "out_packets.jsonl"
    # The shared fixture hardcodes link_id t3_abc1234; rewrite it per
    # requested post so per-post attribution is exercised like the
    # live API does.
    fixture = json.loads(_bytes("arctic_shift_comments_sample.json"))

    def opener(url: str) -> bytes:
        post_id = urllib.parse.parse_qs(
            urllib.parse.urlparse(url).query)["link_id"][0]
        payload = json.loads(json.dumps(fixture))
        for comment in payload["data"]:
            comment["link_id"] = f"t3_{post_id}"
        return json.dumps(payload).encode("utf-8")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    report = collect_comments_for_packets(
        str(in_path), str(out_path), adapter=adapter,
        limit_per_post=25, now=NOW)
    assert report["posts_tried"] == 2
    assert report["post_ids"] == ["abc1234", "xyz9876"]
    assert report["comment_packets"] == 4  # 2 kept fixture comments x 2 posts
    assert report["per_post"] == {"abc1234": 2, "xyz9876": 2}
    assert report["errors"] == []
    written = [json.loads(line) for line in
               out_path.read_text(encoding="utf-8").splitlines()]
    assert len(written) == 4
    assert {w["kind"] for w in written} == {"comment"}
    assert {w["platform"] for w in written} == {"reddit"}
    assert {w["metrics"]["post_id"] for w in written} == {
        "abc1234", "xyz9876"}
    assert in_path.read_bytes() == before  # input untouched
