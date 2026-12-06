"""Reddit surface tests — fixture bytes only, no network.

Background (verified live 2026-12-06, ~06:40 PKT): Reddit ended public
RSS on 2026-11-13. Every ``.rss`` URL now answers HTTP 404 with a valid
but empty Atom feed titled "Not Found" (``www.reddit.com``), and
``old.reddit.com`` 302-redirects to the login page. There is therefore
no verified Reddit feed to wire into ``[mirrors]``; the surface stays
unconfigured and falls back to the human bookmark queue (tasks 2/4/12).
These tests pin the adapter's behaviour against the real dead-feed
responses so a future operator wiring a Reddit URL by mistake gets
silence, not a crash — and prove the adapter still parses Reddit's
historical RSS 2.0 <item> shape if the endpoint ever returns.
"""

import os

from rss import RssAdapter

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _bytes(name: str) -> bytes:
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def _adapter(raw: bytes, surface: str = "reddit") -> RssAdapter:
    return RssAdapter("https://www.reddit.com/r/example/.rss",
                      surface=surface,
                      opener=lambda url: raw,
                      sleep=lambda s: None, min_interval_s=0)


def test_reddit_shutdown_404_atom_body_yields_no_packets():
    """The exact 404 body Reddit returned live for r/Pakistan/.rss
    (2026-12-06): valid empty Atom, <title>Not Found</title>, zero
    entries. The adapter must return [] — never a packet, never a crash."""
    packets = _adapter(_bytes("reddit_404_not_found.xml")).fetch(
        now="2026-12-06T06:40:00+00:00")
    assert packets == []


def test_reddit_login_redirect_html_yields_no_packets():
    """old.reddit.com 302s to the login page; the HTML body it serves
    is not XML, so the adapter's ParseError path must return []."""
    login_html = (
        b"\n    <!DOCTYPE html>\n"
        b"    <html lang=\"en-US\" class=\"theme-beta\" dir=\"ltr\">\n"
        b"      <head>\n"
        b"        <title>Welcome to Reddit</title>\n"
        b"        <meta name=\"description\" content=\"Log in or sign up\">\n"
        b"      </head>\n"
        b"      <body>Log in or sign up to continue</body>\n"
        b"    </html>\n"
    )
    assert _adapter(login_html).fetch() == []


def test_reddit_historical_rss_item_shape_parses():
    """Regression: if a Reddit .rss endpoint ever serves RSS 2.0 <item>
    entries again, RssAdapter(surface='reddit') must turn them into
    platform='reddit' packets with title, post URL, date and author."""
    packets = _adapter(_bytes("reddit_sample_rss.xml")).fetch(
        now="2026-12-06T06:40:00+00:00")
    assert len(packets) == 2
    first, second = packets
    assert first.platform == "reddit"
    assert first.text == "Example post about a creator drama thread"
    assert first.source_url == (
        "https://www.reddit.com/r/example/comments/abc123/"
        "example_post_about_a_creator/")
    assert first.creator_handle == "fixture_user_one"
    # FIX 5: RFC-2822 <pubDate> is normalized to ISO-8601 UTC at ingest.
    assert first.metrics["published"] == "2026-12-06T01:00:00+00:00"
    assert first.metrics["published_iso"] == "2026-12-06T01:00:00+00:00"
    assert first.metrics["feed_url"] == \
        "https://www.reddit.com/r/example/.rss"
    assert second.creator_handle == ""  # author field absent, not fatal
    assert second.source_url == (
        "https://www.reddit.com/r/example/comments/def456/"
        "second_example_post/")


def test_reddit_items_without_title_or_link_are_skipped():
    """An RSS item missing title or link is unusable — same rule as the
    Atom path — and must not become a packet."""
    raw = (
        b"<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
        b"<rss version=\"2.0\"><channel>"
        b"<item><link>https://www.reddit.com/r/example/comments/x/</link>"
        b"</item>"
        b"<item><title>Title but no link</title></item>"
        b"</channel></rss>"
    )
    assert _adapter(raw).fetch() == []
