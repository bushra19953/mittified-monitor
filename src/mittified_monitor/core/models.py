"""Shared dataclasses for Mittified Monitor. PARENT-OWNED — do not edit.

Every record is JSON-serialisable and append-only JSONL via core.store.
All timestamps are ISO-8601 UTC strings.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def data_dir() -> str:
    return os.environ.get(
        "MITTIFIED_DATA",
        os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                     "MittifiedMonitor"),
    )


@dataclass
class AssetPacket:
    """One captured asset: post, clip, caption, count snapshot (tasks 14, 17)."""
    packet_id: str
    source_url: str
    captured_at: str
    creator_handle: str
    platform: str  # youtube | instagram | x | facebook | tiktok | news
    kind: str  # post | clip | caption | count_snapshot | comment_thread
    text: str = ""
    metrics: dict = field(default_factory=dict)
    raw_path: str = ""  # untouched raw backup (task 20)
    blocked_reason: str = ""


@dataclass
class Lead:
    """A candidate story for triage (tasks 61-100)."""
    lead_id: str
    title: str
    entities: list = field(default_factory=list)
    platforms: list = field(default_factory=list)
    earliest_receipt_at: str = ""
    earliest_receipt_url: str = ""
    score: float = 0.0
    signal_to_noise: float = 0.0
    temperature: str = ""  # outrage | rivalry | curiosity | ""
    status: str = "new"  # new | watching | covered | killed | quarantined
    blocked_reason: str = ""
    missing_evidence: list = field(default_factory=list)
    created_at: str = ""


@dataclass
class GraphNode:
    """One creator/entity in the living graph (tasks 21, 35)."""
    node_id: str
    canonical_name: str
    aliases: dict = field(default_factory=dict)  # platform -> handle
    subscribers: int = 0
    baseline_median_views: float = 0.0
    state: str = "cold"  # cold | probation | active | demoted
    last_seen_at: str = ""


@dataclass
class GraphEdge:
    """Weighted co-mention / reply / roast edge (task 21)."""
    src: str
    dst: str
    weight: float = 1.0
    last_bump_at: str = ""


@dataclass
class Cluster:
    """An event cluster of packets (tasks 61, 63)."""
    cluster_id: str
    packet_ids: list = field(default_factory=list)
    entities: list = field(default_factory=list)
    phase: str = "claim"  # claim | response | counter-receipt | institutional
    first_seen_at: str = ""


@dataclass
class LaunchCard:
    """1D survivor card (task 77)."""
    card_id: str
    lead_id: str
    hook_line: str
    exhibits: list = field(default_factory=list)  # <=3 timestamped <5s exhibits
    khabri_gap_angle: str = ""
    verbatim_text: str = ""  # Roman-Urdu/English, verbatim


@dataclass
class TriageDecision:
    """One human Cover / Watch / Kill click (tasks 83, 93)."""
    decision_id: str
    lead_id: str
    action: str  # cover | watch | kill
    decided_at: str = ""
    actor: str = "zubair"


def to_dict(obj) -> dict:
    return asdict(obj)


def from_dict(cls, d: dict):
    known = {f.name for f in cls.__dataclass_fields__.values()}
    return cls(**{k: v for k, v in d.items() if k in known})
