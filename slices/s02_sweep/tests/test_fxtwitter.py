"""FxTwitter adapter tests — fixture bytes only, no network, no real handles.

Fixtures use fictional handles (fixturecreator / northstarplays) in the
real FxTwitter envelope shape; live behaviour is proven by the scratch
live sweep (scratch_x_live/run_live.py), never by tests.
"""

import json
import os

import pytest

import fxtwitter
from fxtwitter import FxTwitterAdapter, resolve_status

FIXTURES = os.path.join(os.path.dirname(__file__), "..", "fixtures")


def _fixture_bytes(name):
    with open(os.path.join(FIXTURES, name), "rb") as f:
        return f.read()


def _statuses_opener(url):
    return _fixture_bytes("fxtwitter_statuses.json")


def _status_opener(url):
    return _fixture_bytes("fxtwitter_status.json")


def test_parses_timeline_results():
    adapter = FxTwitterAdapter(
        ["fixturecreator"], opener=_statuses_opener,
        sleep=lambda s: None, min_interval_s=0)
    packets = adapter.fetch_handle("fixturecreator",
                                   now="2026-12-06T07:00:00+00:00")
    # 3rd result has empty text and is skipped.
    assert len(packets) == 2
    first = packets[0]
    assert first.platform == "x"
    assert first.kind == "post"
    assert first.creator_handle == "fixturecreator"
    assert first.source_url == (
        "https://x.com/fixturecreator/status/1111111111111111111")
    assert first.text == (
        "New video drops tonight at 6 — the one you have all been asking for.")
    assert first.metrics["published"] == "2026-12-05T18:52:27+00:00"
    assert first.metrics["likes"] == 42
    assert first.metrics["reposts"] == 5
    assert first.metrics["replies"] == 3
    assert first.metrics["views"] == 900
    assert first.metrics["timeline_handle"] == "fixturecreator"
    assert first.metrics["api"] == "fxtwitter"
    assert first.packet_id.startswith("x-")
    # Reply from a different author in the same timeline is kept with
    # its own author as creator_handle.
    assert packets[1].creator_handle == "northstarplays"
    assert packets[1].text == "@fixturecreator finally someone said it"


def test_packet_id_is_stable_across_instances():
    a = FxTwitterAdapter(["fixturecreator"], opener=_statuses_opener,
                         sleep=lambda s: None, min_interval_s=0)
    b = FxTwitterAdapter(["fixturecreator"], opener=_statuses_opener,
                         sleep=lambda s: None, min_interval_s=0)
    ids_a = [p.packet_id for p in a.fetch_handle("fixturecreator")]
    ids_b = [p.packet_id for p in b.fetch_handle("fixturecreator")]
    assert ids_a == ids_b
    assert len(set(ids_a)) == len(ids_a)


def test_poll_iterates_handles_in_order():
    seen: list[str] = []

    def opener(url):
        seen.append(url)
        return _fixture_bytes("fxtwitter_statuses.json")

    adapter = FxTwitterAdapter(["fixturecreator", "northstarplays"],
                               opener=opener, sleep=lambda s: None,
                               min_interval_s=0)
    packets = adapter.poll(type("Ctx", (), {"now": "2026-12-06T07:00:00+00:00"})())
    assert len(packets) == 4  # 2 usable results per handle
    assert seen == [
        "https://api.fxtwitter.com/2/profile/fixturecreator/statuses",
        "https://api.fxtwitter.com/2/profile/northstarplays/statuses",
    ]


def test_missing_handle_returns_empty_and_records_reason():
    import urllib.error

    def opener(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    adapter = FxTwitterAdapter(["gonehandle"], opener=opener,
                               sleep=lambda s: None, min_interval_s=0)
    assert adapter.fetch_handle("gonehandle") == []
    assert len(adapter.last_errors) == 1
    assert "gonehandle" in adapter.last_errors[0]
    assert "404" in adapter.last_errors[0]


def test_rate_limit_fails_loud_for_circuit_breaker():
    import urllib.error

    def opener(url):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)

    adapter = FxTwitterAdapter(["fixturecreator"], opener=opener,
                               sleep=lambda s: None, min_interval_s=0)
    with pytest.raises(RuntimeError, match="429"):
        adapter.fetch_handle("fixturecreator")


def test_bad_json_returns_empty():
    adapter = FxTwitterAdapter(["fixturecreator"],
                               opener=lambda url: b"not json at all",
                               sleep=lambda s: None, min_interval_s=0)
    assert adapter.fetch_handle("fixturecreator") == []


def test_empty_timeline_returns_empty():
    adapter = FxTwitterAdapter(
        ["fixturecreator"],
        opener=lambda url: b'{"code": 200, "message": "OK", "results": []}',
        sleep=lambda s: None, min_interval_s=0)
    assert adapter.fetch_handle("fixturecreator") == []


def test_pacing_enforces_min_interval_per_host():
    fxtwitter._HOST_LAST_FETCH.clear()
    sleeps: list[float] = []
    adapter = FxTwitterAdapter(
        ["fixturecreator", "northstarplays"], opener=_statuses_opener,
        sleep=sleeps.append, min_interval_s=2.0)
    adapter.poll(type("Ctx", (), {"now": "2026-12-06T07:00:00+00:00"})())
    # Second handle on the same host must wait ~2s.
    assert len(sleeps) == 1
    assert 1.9 <= sleeps[0] <= 2.0


def test_resolve_status_single_post():
    packet = resolve_status("fixturecreator", "4444444444444444444",
                            opener=_status_opener, sleep=lambda s: None,
                            now="2026-12-06T07:00:00+00:00")
    assert packet is not None
    assert packet.platform == "x"
    assert packet.creator_handle == "fixturecreator"
    assert packet.source_url == (
        "https://x.com/fixturecreator/status/4444444444444444444")
    assert packet.text == "One post, resolved by id, exactly as published."
    assert packet.metrics["published"] == "2025-12-04T09:45:35+00:00"


def test_resolve_status_gone_returns_none():
    import urllib.error

    def opener(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    assert resolve_status("fixturecreator", "0000000000000000000",
                          opener=opener, sleep=lambda s: None) is None


def test_handles_are_stripped_of_at_sign():
    adapter = FxTwitterAdapter(["  @fixturecreator  "],
                               opener=_statuses_opener,
                               sleep=lambda s: None, min_interval_s=0)
    assert adapter.handles == ["fixturecreator"]
