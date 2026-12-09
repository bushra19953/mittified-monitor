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


def test_fetch_comments_all_fail_returns_empty_with_errors():
    """Defect B: comments are enrichment, not the sweep — even when
    EVERY post fails (e.g. a transient 422 storm), the run must not
    abort. The failure stays visible in last_errors instead."""
    def opener(url: str) -> bytes:
        raise urllib.error.HTTPError(url, 500, "Server Error", None, None)

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(["aaa", "bbb"], now=NOW)
    assert packets == []
    assert len(adapter.last_errors) == 2
    assert all("aaa" in e or "bbb" in e for e in adapter.last_errors)


def _timeout_422(url: str) -> urllib.error.HTTPError:
    """Fresh HTTPError carrying Arctic Shift's timeout body (the body
    is consumed on read, so each raise needs a new one)."""
    import io

    return urllib.error.HTTPError(
        url, 422, "Unprocessable", {},
        io.BytesIO(b'{"data": null, '
                   b'"error": "Timeout. Maybe slow down a bit"}'))


def test_timeout_422_is_retried_and_succeeds_on_second_attempt():
    """Defect B, live shape: the first comments call 422s with the
    server-timeout body, the identical retry returns 200."""
    calls: list[str] = []
    sleeps: list[float] = []

    def opener(url: str) -> bytes:
        calls.append(url)
        if len(calls) == 1:
            raise _timeout_422(url)
        return _bytes("arctic_shift_comments_sample.json")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=sleeps.append, min_interval_s=0)
    packets = adapter.fetch_comments_for_post("abc1234", now=NOW)
    assert len(packets) == 2
    assert len(calls) == 2
    assert calls[0] == calls[1]  # identical retry, same request
    assert sleeps == [5.0]  # backoff before the retry


def test_timeout_422_persists_then_raises_with_server_text():
    """A timeout that survives all retries still raises on the single
    post — but with the server's "Timeout..." text and the attempt
    count, so the cause is diagnosable instead of looking like a bad
    post id. The multi-post caller still contains it (below)."""
    sleeps: list[float] = []
    adapter = ArcticShiftAdapter(
        opener=lambda url: (_ for _ in ()).throw(_timeout_422(url)),
        sleep=sleeps.append, min_interval_s=0)
    with pytest.raises(RuntimeError, match="Timeout.*after 3 attempts"):
        adapter.fetch_comments_for_post("abc1234", now=NOW)
    assert sleeps == [5.0, 10.0]


def test_persistent_timeout_422_skips_post_and_continues_run():
    """Defect B end state: the timed-out post is skipped with its
    reason recorded, the good post's comments still land, and the
    run returns instead of raising."""
    def opener(url: str) -> bytes:
        if "link_id=badpost" in url:
            raise _timeout_422(url)
        return _bytes("arctic_shift_comments_sample.json")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(["goodpost", "badpost"], now=NOW)
    assert len(packets) == 2
    assert len(adapter.last_errors) == 1
    assert "badpost" in adapter.last_errors[0]
    assert "Timeout" in adapter.last_errors[0]


def test_non_timeout_422_raises_immediately_without_retry():
    """Only the server-timeout 422 is retryable. Any other 422 is a
    real rejection: one attempt, no backoff sleep."""
    calls: list[str] = []
    sleeps: list[float] = []

    def opener(url: str) -> bytes:
        calls.append(url)
        raise urllib.error.HTTPError(url, 422, "Unprocessable", None, None)

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=sleeps.append, min_interval_s=0)
    with pytest.raises(RuntimeError, match="HTTP 422"):
        adapter.fetch_comments_for_post("abc1234", now=NOW)
    assert len(calls) == 1
    assert sleeps == []


def test_http_error_body_is_carried_into_the_message():
    """The old code discarded the HTTPError body, so a timeout looked
    like a bad per-post request. The server's error text must be in
    the raised message."""
    import io

    def opener(url: str) -> bytes:
        raise urllib.error.HTTPError(
            url, 503, "Unavailable", {},
            io.BytesIO(b'{"data": null, "error": "Upstream overloaded"}'))

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RuntimeError, match="Upstream overloaded"):
        adapter.fetch_comments_for_post("abc1234", now=NOW)


def test_collect_comments_report_counts_failed_posts(tmp_path):
    """A run where one post's comments call fails still returns a
    report (never raises) with posts_failed + errors populated."""
    import json

    from reddit_arctic import collect_comments_for_packets

    in_path = tmp_path / "in_packets.jsonl"
    rows = [
        {"platform": "reddit", "kind": "post", "captured_at": NOW,
         "source_url": "https://www.reddit.com/r/Pakistan/comments/goodpost/slug/"},
        {"platform": "reddit", "kind": "post", "captured_at": NOW,
         "source_url": "https://www.reddit.com/r/Karachi/comments/badpost/other/"},
    ]
    in_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                       encoding="utf-8")
    out_path = tmp_path / "out_packets.jsonl"

    def opener(url: str) -> bytes:
        if "link_id=badpost" in url:
            raise _timeout_422(url)
        # Rewrite the fixture's hardcoded link_id to the requested
        # post, as the live API does (see the collect test above).
        post_id = urllib.parse.parse_qs(
            urllib.parse.urlparse(url).query)["link_id"][0]
        payload = json.loads(_bytes("arctic_shift_comments_sample.json"))
        for comment in payload["data"]:
            comment["link_id"] = f"t3_{post_id}"
        return json.dumps(payload).encode("utf-8")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    report = collect_comments_for_packets(
        str(in_path), str(out_path), adapter=adapter,
        limit_per_post=25, now=NOW)
    assert report["posts_tried"] == 2
    assert report["posts_failed"] == 1
    assert report["comment_packets"] == 2
    assert report["per_post"] == {"goodpost": 2}
    assert len(report["errors"]) == 1
    assert "badpost" in report["errors"][0]
    assert "Timeout" in report["errors"][0]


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
        {"platform": "reddit", "kind": "post", "captured_at": NOW,
         "source_url": "https://www.reddit.com/r/Pakistan/comments/abc1234/slug/"},
        {"platform": "reddit", "kind": "post", "captured_at": NOW,
         "source_url": "https://www.reddit.com/r/Karachi/comments/xyz9876/other/"},
        {"platform": "youtube", "kind": "post", "captured_at": NOW,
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


# --- freshness + cap + circuit breaker (2026-12-09) ----------------------

def _fresh_rows():
    """Reddit post rows around NOW (2026-12-06T02:00:00+00:00)."""
    base = "https://www.reddit.com/r/Pakistan/comments/{}/slug/"
    return [
        {"platform": "reddit", "kind": "post",
         "captured_at": "2026-12-06T01:00:00+00:00",  # 1h before NOW
         "source_url": base.format("fresh1h"), "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "captured_at": "2026-12-05T21:00:00+00:00",  # 5h before NOW
         "source_url": base.format("fresh5h"), "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "captured_at": "2026-12-05T06:00:00+00:00",  # 20h before NOW
         "source_url": base.format("fresh20h"), "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "captured_at": "2026-12-04T20:00:00+00:00",  # 30h before NOW
         "source_url": base.format("stale30h"), "metrics": {}},
        {"platform": "reddit", "kind": "post",
         "captured_at": "not-a-time",  # undatable
         "source_url": base.format("undatable"), "metrics": {}},
        {"platform": "reddit", "kind": "post",  # no captured_at
         "source_url": base.format("nocap"), "metrics": {}},
    ]


def test_post_ids_from_packets_fresh_only_newest_first():
    """With a sweep time, only posts captured within the window are
    returned, newest first; stale and undatable rows are excluded."""
    assert reddit_arctic.post_ids_from_packets(
        _fresh_rows(), now=NOW) == ["fresh1h", "fresh5h", "fresh20h"]
    # A tighter window drops the 20h post too.
    assert reddit_arctic.post_ids_from_packets(
        _fresh_rows(), now=NOW, window_hours=6) == ["fresh1h", "fresh5h"]


def test_post_ids_from_packets_cap_after_dedupe():
    """The per-sweep cap applies after dedupe, newest first."""
    rows = _fresh_rows()
    rows.append({"platform": "reddit", "kind": "post",
                 "captured_at": "2026-12-06T01:00:00+00:00",
                 "source_url": "https://www.reddit.com/r/Pakistan/comments/fresh1h/slug/",
                 "metrics": {}})
    assert reddit_arctic.post_ids_from_packets(
        rows, now=NOW, max_posts=2) == ["fresh1h", "fresh5h"]


def test_fetch_comments_breaker_trips_on_consecutive_timeouts():
    """A 422 storm must stop the phase fast: after 3 consecutive
    server timeouts the breaker trips and the remaining posts are
    never attempted. Live shape 2026-12-09: every request 422d at
    ~3 posts/min, so the unbroken phase would take ~50 min for 165
    posts; broken it costs 3 posts x 3 attempts, ~1 min."""
    calls: list[str] = []

    def opener(url: str) -> bytes:
        calls.append(url)
        raise _timeout_422(url)

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(
        [f"p{i}" for i in range(10)], now=NOW)
    assert packets == []
    assert adapter.comments_breaker_tripped is True
    assert adapter.comments_posts_tried == 3
    assert len(calls) == 9  # 3 posts x 3 attempts (1 + 2 retries)
    assert len(adapter.last_errors) == 3
    assert all("Timeout" in e for e in adapter.last_errors)


def test_fetch_comments_breaker_resets_after_success():
    """Two timeouts followed by successes must NOT trip the breaker:
    the streak resets on any success, and every post is attempted."""
    import json

    calls: list[str] = []

    def opener(url: str) -> bytes:
        calls.append(url)
        post_id = urllib.parse.parse_qs(
            urllib.parse.urlparse(url).query)["link_id"][0]
        if post_id in ("bad1", "bad2"):
            raise _timeout_422(url)
        payload = json.loads(_bytes("arctic_shift_comments_sample.json"))
        for comment in payload["data"]:
            comment["link_id"] = f"t3_{post_id}"
        return json.dumps(payload).encode("utf-8")

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(
        ["bad1", "bad2", "good1", "good2", "good3"], now=NOW)
    assert adapter.comments_breaker_tripped is False
    assert adapter.comments_posts_tried == 5
    assert len(packets) == 6  # 2 kept fixture comments x 3 good posts
    assert len(calls) == 2 * 3 + 3  # 2 bad x 3 attempts + 3 good x 1
    assert len(adapter.last_errors) == 2


def test_fetch_comments_breaker_ignores_non_timeout_failures():
    """HTTP 500s are per-post failures, not a sick service: they
    reset the timeout streak and never trip the breaker."""
    def opener(url: str) -> bytes:
        raise urllib.error.HTTPError(url, 500, "Server Error", None, None)

    adapter = ArcticShiftAdapter(
        opener=opener, sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_comments(["aaa", "bbb", "ccc"], now=NOW)
    assert packets == []
    assert adapter.comments_breaker_tripped is False
    assert adapter.comments_posts_tried == 3
    assert len(adapter.last_errors) == 3


def test_collect_comments_report_marks_breaker_trip(tmp_path):
    """The collect report says the breaker tripped and how many posts
    were actually attempted (fewer than the fresh selection)."""
    import json

    from reddit_arctic import collect_comments_for_packets

    in_path = tmp_path / "in_packets.jsonl"
    rows = [
        {"platform": "reddit", "kind": "post", "captured_at": NOW,
         "source_url": f"https://www.reddit.com/r/Pakistan/comments/p{i}/slug/"}
        for i in range(5)
    ]
    in_path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                       encoding="utf-8")
    out_path = tmp_path / "out_packets.jsonl"
    adapter = ArcticShiftAdapter(
        opener=lambda url: (_ for _ in ()).throw(_timeout_422(url)),
        sleep=lambda s: None, min_interval_s=0)
    report = collect_comments_for_packets(
        str(in_path), str(out_path), adapter=adapter,
        limit_per_post=25, now=NOW)
    assert report["breaker_tripped"] is True
    assert report["posts_tried"] == 3
    assert report["posts_failed"] == 3
    assert report["comment_packets"] == 0
    assert len(report["post_ids"]) == 5  # selection, before the trip
