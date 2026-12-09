"""Task 48 wiring tests — the sweep produces the first-break ledger and
calls apply_attention after every pass. Fixture adapters only (no network).

The gap this pins: the attention map, apply_attention, attention.json
reload and the pacing intervals were all built and proven, but nothing in
production ever produced the first-break ledger or called apply_attention,
so every surface polled at baseline 90 forever.
"""

import json
import os

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow
from mittified_monitor.core.store import JsonlStore
from sweep import SweepRunner


def _packet(pid, platform, creator, text, kind="clip", captured_at=None):
    return AssetPacket(
        packet_id=pid,
        source_url=f"https://www.example.com/{platform}/{pid}",
        captured_at=captured_at or utcnow(),
        creator_handle=creator,
        platform=platform,
        kind=kind,
        text=text,
    )


class ListAdapter:
    """Adapter returning a fixed packet list for one surface."""

    def __init__(self, surface, packets):
        self.surface = surface
        self._packets = packets

    def poll(self, ctx):
        return list(self._packets)


def _read_json(base, name):
    path = os.path.join(base, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _ledger(base):
    return _read_json(base, "first_breaks.json") or []


def _attention(base):
    data = _read_json(base, "attention.json") or {}
    return data.get("attention", data)


def test_new_stories_record_breaks_and_shift_attention(tmp_path):
    base = str(tmp_path)
    now = utcnow()
    adapters = [
        ListAdapter("youtube", [_packet(
            "yt-1", "youtube", "creator_alpha",
            "Alpha breaks a brand new story", captured_at=now)]),
        ListAdapter("tiktok", [_packet(
            "tt-1", "tiktok", "creator_beta",
            "Beta breaks a different story first", captured_at=now)]),
    ]
    report = SweepRunner(base=base).run(adapters, now=now)
    assert report.total_packets == 2
    assert report.first_breaks_recorded == 2
    assert report.attention_status == "applied"
    ledger = _ledger(base)
    assert len(ledger) == 2
    assert {e["platform"] for e in ledger} == {"youtube", "tiktok"}
    assert all(e["at"] == now for e in ledger)
    attention = _attention(base)
    # 1/2 each -> rate 0.5 >= 0.25 -> fast 20 min; zero-break -> 1440.
    assert attention["youtube"]["poll_interval_min"] == 20
    assert attention["tiktok"]["poll_interval_min"] == 20
    assert attention["instagram"]["poll_interval_min"] == 1440
    # A fresh runner on the same dir reloads the map and honours it.
    nxt = SweepRunner(base=base)
    assert nxt.poll_interval_min("youtube") == 20
    assert nxt.poll_interval_min("instagram") == 1440
    assert nxt.poll_interval_min("reddit") == 90  # not in the map
    assert nxt._surface_cap("youtube") > nxt._surface_cap("instagram")
    # The next sweep's outcomes carry the intervals in force.
    report2 = nxt.run(adapters, now=now)
    assert report2.total_packets == 0  # duplicates
    assert report2.first_breaks_recorded == 0
    by_surface = {o.surface: o.poll_interval_min for o in report2.outcomes}
    assert by_surface["youtube"] == 20
    assert by_surface["tiktok"] == 20


def test_same_story_second_surface_earns_no_break(tmp_path):
    base = str(tmp_path)
    now = utcnow()
    text = "Reverse #duckybhai"
    adapters = [
        ListAdapter("tiktok", [_packet(
            "tt-9", "tiktok", "duckybhai", text, captured_at=now)]),
        ListAdapter("instagram", [_packet(
            "ig-9", "instagram", "duckybhai", text, captured_at=now)]),
    ]
    report = SweepRunner(base=base).run(adapters, now=now)
    assert report.total_packets == 2
    assert report.first_breaks_recorded == 1
    ledger = _ledger(base)
    assert len(ledger) == 1
    # Priority order decides who polls first (instagram outranks
    # tiktok), so instagram earns the break; tiktok, second, earns
    # nothing — the one-break invariant is unchanged.
    assert ledger[0]["platform"] == "instagram"


def test_comment_packets_never_break(tmp_path):
    base = str(tmp_path)
    now = utcnow()
    comment = _packet("c-1", "youtube", "somefan", "hug diya best video",
                      kind="comment", captured_at=now)
    report = SweepRunner(base=base).run(
        [ListAdapter("youtube", [comment])], now=now)
    assert report.total_packets == 1
    assert report.first_breaks_recorded == 0
    assert _ledger(base) == []
    # No history at all: the map is all-baseline, honestly recorded.
    assert _attention(base)["youtube"]["poll_interval_min"] == 90


def test_backfill_records_history_without_new_packets(tmp_path):
    base = str(tmp_path)
    now = utcnow()
    store = JsonlStore("packets", base=base)
    store.append(to_dict(_packet(
        "h-1", "news", "dawn", "FWICE seeks ban on Pakistani shows",
        kind="post", captured_at=now)))
    store.append(to_dict(_packet(
        "h-2", "tiktok", "duckybhai", "Reverse #duckybhai",
        kind="clip", captured_at=now)))
    store.append(to_dict(_packet(
        "h-3", "youtube", "duckybhai", "Reverse #duckybhai",
        kind="clip", captured_at=now)))
    report = SweepRunner(base=base).run([], now=now)
    assert report.total_packets == 0
    assert report.first_breaks_recorded == 0
    # Two distinct stories in history (the youtube Reverse row is the
    # same story as the tiktok row, so it adds no second break).
    assert report.first_breaks_backfilled == 2
    assert report.attention_status == "applied"
    ledger = _ledger(base)
    assert len(ledger) == 2
    by_key = {e["story_id"]: e for e in ledger}
    reverse_key = [k for k in by_key if "reverse" in k][0]
    assert by_key[reverse_key]["platform"] == "tiktok"
    assert all(e["at"] == now for e in ledger)  # history time preserved
    attention = _attention(base)
    assert attention["news"]["poll_interval_min"] == 20
    assert attention["tiktok"]["poll_interval_min"] == 20
    # The backfill is a no-op after the first wired run.
    report2 = SweepRunner(base=base).run([], now=now)
    assert report2.first_breaks_backfilled == 0
    assert len(_ledger(base)) == 2
