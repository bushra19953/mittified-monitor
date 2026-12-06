"""Shared fixtures for s09_triage tests.

All handles, names, and URLs are FICTIONAL (``@fixture_creator_*``,
``example.invalid``) — no real handles, phones, or personal data.
No test here touches the network.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

import pytest

# Make `src/` (mittified_monitor.core) and `slices/` (s09_triage package)
# importable no matter where pytest is launched from.
_PROJECT_ROOT = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
for _path in (
    os.path.join(_PROJECT_ROOT, "src"),
    os.path.join(_PROJECT_ROOT, "slices"),
):
    if _path not in sys.path:
        sys.path.insert(0, _path)


@pytest.fixture
def now():
    return datetime(2026, 12, 6, 9, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def data_dir(tmp_path):
    """A populated data dir: leads, packets, clusters, velocity.

    now = 2026-12-06T09:00Z.
    - lead-001: outrage, score 82, flash-eligible (3.5x YT + 4.1x IG).
    - lead-002: rivalry, score 74, prior coverage fully covers it.
    - lead-003: curiosity, score 91, single-surface spike (no flash).
    - lead-004: blocked (gate refusal) — must never surface.
    - lead-005: quarantined — must never surface.
    - lead-006: created 3 days ago, zero packets — 48h-flat expired.
    - lead-007: created 3 days ago, fresh packet 08:00 today — revived.
    - lead-008: covered, entities = lead-001's — prior coverage.
    - lead-009: covered, entities = lead-002's — prior coverage.
    """
    from mittified_monitor.core.store import JsonlStore

    base = str(tmp_path)

    leads = [
        {
            "lead_id": "lead-001",
            "title": "Fixture Creator A calls out Fixture Creator B",
            "entities": ["@fixture_creator_a", "@fixture_creator_b"],
            "platforms": ["youtube", "instagram"],
            "earliest_receipt_at": "2026-12-06T07:30:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture1",
            "score": 82.0,
            "signal_to_noise": 4.2,
            "temperature": "outrage",
            "status": "new",
            "created_at": "2026-12-06T06:00:00+00:00",
        },
        {
            "lead_id": "lead-002",
            "title": "Fixture Creator C responds to the old thread",
            "entities": ["@fixture_creator_c"],
            "platforms": ["x"],
            "earliest_receipt_at": "2026-12-06T07:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/post/fixture2",
            "score": 74.0,
            "signal_to_noise": 2.1,
            "temperature": "rivalry",
            "status": "new",
            "created_at": "2026-12-06T07:00:00+00:00",
        },
        {
            "lead_id": "lead-003",
            "title": "Fixture Creator D drops a surprise clip",
            "entities": ["@fixture_creator_d"],
            "platforms": ["tiktok", "youtube"],
            "earliest_receipt_at": "2026-12-06T08:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture3",
            "score": 91.0,
            "signal_to_noise": 6.0,
            "temperature": "curiosity",
            "status": "new",
            "created_at": "2026-12-06T07:30:00+00:00",
        },
        {
            "lead_id": "lead-004",
            "title": "Blocked: already published by the competitor",
            "entities": ["@fixture_creator_a"],
            "platforms": ["youtube"],
            "earliest_receipt_at": "2026-12-06T06:30:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture4",
            "score": 99.0,
            "signal_to_noise": 9.0,
            "temperature": "outrage",
            "status": "new",
            "blocked_reason": "khabri_published_no_gap",
            "created_at": "2026-12-06T06:00:00+00:00",
        },
        {
            "lead_id": "lead-005",
            "title": "Quarantined rumour with no receipt",
            "entities": ["@fixture_creator_e"],
            "platforms": ["x"],
            "earliest_receipt_at": "2026-12-06T06:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/post/fixture5",
            "score": 95.0,
            "signal_to_noise": 0.4,
            "temperature": "outrage",
            "status": "quarantined",
            "created_at": "2026-12-06T06:00:00+00:00",
        },
        {
            "lead_id": "lead-006",
            "title": "Stale fixture with no fresh twist",
            "entities": ["@fixture_creator_f"],
            "platforms": ["youtube"],
            "earliest_receipt_at": "2026-12-03T06:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture6",
            "score": 55.0,
            "signal_to_noise": 1.0,
            "temperature": "curiosity",
            "status": "new",
            "created_at": "2026-12-03T06:00:00+00:00",
        },
        {
            "lead_id": "lead-007",
            "title": "Old fixture revived by a fresh clip",
            "entities": ["@fixture_creator_g"],
            "platforms": ["youtube"],
            "earliest_receipt_at": "2026-12-03T07:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture7",
            "score": 60.0,
            "signal_to_noise": 1.5,
            "temperature": "curiosity",
            "status": "new",
            "created_at": "2026-12-03T06:00:00+00:00",
        },
        {
            "lead_id": "lead-008",
            "title": "Earlier coverage of A vs B",
            "entities": ["@fixture_creator_a", "@fixture_creator_b"],
            "platforms": ["youtube"],
            "earliest_receipt_at": "2026-12-02T10:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/watch?v=fixture8",
            "score": 80.0,
            "signal_to_noise": 3.0,
            "temperature": "outrage",
            "status": "covered",
            "created_at": "2026-12-02T09:00:00+00:00",
        },
        {
            "lead_id": "lead-009",
            "title": "Earlier coverage of C",
            "entities": ["@fixture_creator_c"],
            "platforms": ["x"],
            "earliest_receipt_at": "2026-12-02T11:00:00+00:00",
            "earliest_receipt_url": "https://example.invalid/post/fixture9",
            "score": 70.0,
            "signal_to_noise": 2.0,
            "temperature": "rivalry",
            "status": "covered",
            "created_at": "2026-12-02T10:00:00+00:00",
        },
    ]
    store = JsonlStore("leads", base=base)
    for lead in leads:
        store.append(lead)

    packets = [
        {
            "packet_id": "pkt-001",
            "source_url": "https://example.invalid/watch?v=fixture1",
            "captured_at": "2026-12-06T07:30:00+00:00",
            "creator_handle": "@fixture_creator_a",
            "platform": "youtube",
            "kind": "clip",
            "text": "Fixture clip: creator A shows the receipt on camera.",
            "metrics": {},
        },
        {
            "packet_id": "pkt-002",
            "source_url": "https://example.invalid/watch?v=fixture1#c1",
            "captured_at": "2026-12-06T08:10:00+00:00",
            "creator_handle": "@fixture_creator_b",
            "platform": "youtube",
            "kind": "comment_thread",
            "text": "Suboot dikhao, warna fake hai.",
            "metrics": {"heat": 9},
        },
        {
            "packet_id": "pkt-003",
            "source_url": "https://example.invalid/watch?v=fixture1#c2",
            "captured_at": "2026-12-06T08:05:00+00:00",
            "creator_handle": "@fixture_creator_a",
            "platform": "youtube",
            "kind": "comment_thread",
            "text": "Views k liye drama kar raha hai.",
            "metrics": {"heat": 4},
        },
        {
            "packet_id": "pkt-004",
            "source_url": "https://example.invalid/post/fixture2",
            "captured_at": "2026-12-06T07:00:00+00:00",
            "creator_handle": "@fixture_creator_c",
            "platform": "x",
            "kind": "post",
            "text": "Fixture post from creator C.",
            "metrics": {},
        },
        {
            "packet_id": "pkt-005",
            "source_url": "https://example.invalid/watch?v=fixture3",
            "captured_at": "2026-12-06T08:00:00+00:00",
            "creator_handle": "@fixture_creator_d",
            "platform": "tiktok",
            "kind": "clip",
            "text": "Fixture surprise clip.",
            "metrics": {},
        },
        {
            "packet_id": "pkt-006",
            "source_url": "https://example.invalid/post/fixture-old",
            "captured_at": "2026-12-05T10:00:00+00:00",
            "creator_handle": "@fixture_creator_a",
            "platform": "instagram",
            "kind": "caption",
            "text": "Older fixture post from creator A.",
            "metrics": {},
        },
        {
            "packet_id": "pkt-007",
            "source_url": "https://example.invalid/watch?v=fixture7b",
            "captured_at": "2026-12-06T08:00:00+00:00",
            "creator_handle": "@fixture_creator_g",
            "platform": "youtube",
            "kind": "clip",
            "text": "Fresh fixture clip reviving the old thread.",
            "metrics": {},
        },
    ]
    store = JsonlStore("packets", base=base)
    for packet in packets:
        store.append(packet)

    clusters = [
        {
            "cluster_id": "cl-001",
            "packet_ids": ["pkt-001", "pkt-002"],
            "entities": ["@fixture_creator_a", "@fixture_creator_b"],
            "phase": "response",
            "first_seen_at": "2026-12-04T12:00:00+00:00",
        },
        {
            "cluster_id": "cl-002",
            "packet_ids": ["pkt-004"],
            "entities": ["@fixture_creator_c", "@fixture_creator_x"],
            "phase": "claim",
            "first_seen_at": "2026-12-05T09:00:00+00:00",
        },
    ]
    store = JsonlStore("clusters", base=base)
    for cluster in clusters:
        store.append(cluster)

    velocity = [
        {
            "lead_id": "lead-001",
            "surface": "youtube",
            "views_per_hour": 35000.0,
            "baseline_rate": 10000.0,
            "window_minutes": 60,
            "measured_at": "2026-12-06T08:30:00+00:00",
        },
        {
            "lead_id": "lead-001",
            "surface": "instagram",
            "views_per_hour": 41000.0,
            "baseline_rate": 10000.0,
            "window_minutes": 90,
            "measured_at": "2026-12-06T08:35:00+00:00",
        },
        {
            "lead_id": "lead-003",
            "surface": "youtube",
            "views_per_hour": 50000.0,
            "baseline_rate": 10000.0,
            "window_minutes": 45,
            "measured_at": "2026-12-06T08:40:00+00:00",
        },
    ]
    store = JsonlStore("velocity", base=base)
    for reading in velocity:
        store.append(reading)

    return base
