"""Shared freshness selection tests (2026-12-09).

Fixture rows only — no network, no live store. The helper is the one
place that decides what "fresh" means for the comments adapters, so
its edge cases (undatable rows, Z suffixes, naive timestamps) are
pinned here, not in each adapter's tests.
"""

from datetime import datetime, timezone

from freshness import (
    DEFAULT_COMMENTS_MAX_ITEMS,
    DEFAULT_COMMENTS_WINDOW_HOURS,
    fresh_rows,
    parse_captured_at,
)

NOW = "2026-12-06T06:00:00+00:00"


def test_defaults_are_documented_budget():
    assert DEFAULT_COMMENTS_WINDOW_HOURS == 24
    assert DEFAULT_COMMENTS_MAX_ITEMS == 30


def test_parse_captured_at_accepts_z_and_naive():
    assert parse_captured_at(
        "2026-12-06T05:00:00Z") == datetime(
        2026, 12, 6, 5, 0, tzinfo=timezone.utc)
    assert parse_captured_at(
        "2026-12-06T05:00:00") == datetime(
        2026, 12, 6, 5, 0, tzinfo=timezone.utc)
    assert parse_captured_at("not-a-time") is None
    assert parse_captured_at("") is None
    assert parse_captured_at(None) is None


def test_fresh_rows_newest_first_within_window():
    rows = [
        {"captured_at": "2026-12-06T05:00:00+00:00", "id": "new"},
        {"captured_at": "2026-12-05T10:00:00+00:00", "id": "old-ish"},
        {"captured_at": "2026-12-04T06:00:00+00:00", "id": "stale"},
        {"captured_at": "garbage", "id": "undatable"},
        {"id": "missing"},
    ]
    assert [r["id"] for r in fresh_rows(rows, NOW)] == ["new", "old-ish"]
    assert [r["id"] for r in fresh_rows(rows, NOW, window_hours=2)] == [
        "new"]
    assert fresh_rows([], NOW) == []
    # An unparseable sweep time falls back to the live clock instead
    # of raising: a row stamped right now is fresh under it.
    live = {"captured_at": datetime.now(timezone.utc).isoformat(),
            "id": "live"}
    assert [r["id"] for r in fresh_rows([live], "garbage-now")] == ["live"]


def test_fresh_rows_accepts_asset_packets():
    from mittified_monitor.core.models import AssetPacket

    packet = AssetPacket(
        packet_id="x-1", source_url="https://example.com/",
        captured_at="2026-12-06T05:00:00+00:00", creator_handle="@x",
        platform="x", kind="post", text="t")
    assert fresh_rows([packet], NOW) == [packet]
