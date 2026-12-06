"""Tests for feeds.py — task 1 ($0 public feeds only)."""

import os

import pytest
from feeds import (
    FeedConfig,
    FeedRefusedError,
    PublicFeedClient,
    parse_feed_bytes,
    validate_feed_config,
    validate_no_api_key,
)


def _fixture(name):
    with open(os.path.join(os.path.dirname(__file__), "fixtures", name), "rb") as f:
        return f.read()


def test_parse_rss_sample():
    items = parse_feed_bytes(_fixture("sample_feed.xml"))
    assert len(items) == 3
    assert items[0].title == "Example post one"
    assert items[0].url == "https://example.invalid/posts/1"
    assert items[0].reply_count == 12
    assert items[1].reply_count == 3
    assert items[2].reply_count is None
    assert items[0].published_at.startswith("2026-12-01T10:00:00")


def test_parse_atom_sample():
    items = parse_feed_bytes(_fixture("sample_atom.xml"))
    assert len(items) == 1
    assert items[0].title == "Example atom entry"
    assert items[0].url == "https://example.invalid/atom/1"
    assert items[0].published_at == "2026-12-01T10:00:00Z"


def test_parse_json_feed():
    body = (
        b'{"version": "https://jsonfeed.org/version/1", "items": ['
        b'{"id": "j1", "url": "https://example.invalid/j/1", '
        b'"title": "JSON item", "content_text": "hello", '
        b'"date_published": "2026-12-01T08:00:00Z"}]}'
    )
    items = parse_feed_bytes(body, kind="json")
    assert len(items) == 1
    assert items[0].guid == "j1"
    assert items[0].text == "hello"


def test_parse_garbage_raises():
    with pytest.raises(ValueError):
        parse_feed_bytes(b"this is not xml or json")


def test_client_fetch_uses_transport_not_network():
    calls = []

    def fake_transport(url):
        calls.append(url)
        return 200, {}, _fixture("sample_feed.xml")

    client = PublicFeedClient(transport=fake_transport)
    result = client.fetch(FeedConfig(name="ex", platform="news",
                                     url="https://example.invalid/feed"))
    assert result.status == 200
    assert len(result.items) == 3
    assert calls == ["https://example.invalid/feed"]


def test_client_http_error_reported_not_raised():
    def fake_transport(url):
        return 404, {}, b"not found"

    client = PublicFeedClient(transport=fake_transport)
    result = client.fetch(FeedConfig(name="ex", platform="news",
                                     url="https://example.invalid/feed"))
    assert result.status == 404
    assert result.items == []
    assert "404" in result.error


def test_client_transport_exception_reported():
    def fake_transport(url):
        raise ConnectionError("dns down")

    client = PublicFeedClient(transport=fake_transport)
    result = client.fetch(FeedConfig(name="ex", platform="news",
                                     url="https://example.invalid/feed"))
    assert result.status == 0
    assert "transport error" in result.error


def test_url_with_credentials_refused():
    with pytest.raises(FeedRefusedError):
        validate_feed_config(FeedConfig(name="x", platform="news",
                                        url="https://user:pass@example.invalid/feed"))


def test_non_http_scheme_refused():
    with pytest.raises(FeedRefusedError):
        validate_feed_config(FeedConfig(name="x", platform="news",
                                        url="ftp://example.invalid/feed"))


def test_api_key_extra_refused():
    with pytest.raises(FeedRefusedError):
        validate_no_api_key({"api_key": "sk-xxx"})
    with pytest.raises(FeedRefusedError):
        validate_no_api_key({"auth_token": "abc"})
    validate_no_api_key({"timeout": 15})  # benign extras pass
