"""Task 17 tests — attribution tagging."""

import pytest

from attribution import attribution_complete, require_attribution, tag_packet
from mittified_monitor.core.models import AssetPacket


def packet(**over):
    base = {
        "packet_id": "pkt-test-001",
        "source_url": "https://www.example.com/watch?v=test001",
        "captured_at": "2026-12-01T08:00:00+00:00",
        "creator_handle": "creator_alpha",
        "platform": "youtube",
        "kind": "post",
        "text": "fixture post",
    }
    base.update(over)
    return AssetPacket(**base)


def test_complete_packet_passes():
    p = packet()
    assert attribution_complete(p) is True
    tag_packet(p)
    assert p.blocked_reason == ""


def test_missing_source_url_blocks():
    p = packet(source_url="")
    tag_packet(p)
    assert p.blocked_reason.startswith("missing_attribution:")
    assert "source_url empty" in p.blocked_reason
    assert attribution_complete(p) is False


def test_non_http_url_blocks():
    p = packet(source_url="ftp://example.com/file")
    tag_packet(p)
    assert "not http(s)" in p.blocked_reason


def test_missing_handle_blocks():
    p = packet(creator_handle="   ")
    tag_packet(p)
    assert "creator_handle empty" in p.blocked_reason


def test_fills_missing_timestamp():
    p = packet(captured_at="")
    tag_packet(p, now="2026-12-01T09:00:00+00:00")
    assert p.captured_at == "2026-12-01T09:00:00+00:00"
    assert p.blocked_reason == ""


def test_require_attribution_raises():
    with pytest.raises(ValueError, match="missing_attribution"):
        require_attribution(packet(source_url=""))
    assert require_attribution(packet()) is not None
