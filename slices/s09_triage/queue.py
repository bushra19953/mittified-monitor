"""Morning queue — SOP tasks 81 and 82.

One pre-sorted queue, ready at a single click (task 81): the app opens
straight into it — no search bar, no setup. Two quiet tiers (task 82):

- Tier 1, the fixed daily shortlist: ``SHORTLIST_SIZE`` leads, sized so
  the whole review fits inside the 3-minute budget
  (``SHORTLIST_SIZE * REVIEW_SECONDS_PER_CARD <= 180``).
- Tier 2, Breakout Flash: at most ONE per day, only when a spike clears
  ``>= 3x`` velocity inside ``<= 2h`` across ``>= 2`` surfaces. Flash
  state is persisted per calendar day so a second qualifying spike the
  same day stays quiet.

The queue reads only local flat files (``leads.jsonl``,
``velocity.jsonl``, ``triage_state.json``). No network, no paid APIs.

Sort order: score desc, then audience temperature (outrage > rivalry >
curiosity > unrated), then earliest receipt (freshest first), then
signal-to-noise desc. Blocked leads (``blocked_reason`` set) and
quarantined leads never surface — every gate names its refusal reason
and every entry point enforces it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from s09_triage.decisions import read_triage_state
from s09_triage.expiry import expired_leads, parse_ts
from mittified_monitor.core.models import Lead, data_dir, from_dict, utcnow
from mittified_monitor.core.store import JsonlStore

#: Fixed daily shortlist size. 5 cards x 30 s each = 150 s, inside the
#: 3-minute review budget (task 82).
SHORTLIST_SIZE = 5
#: Seconds budgeted per lead card (10 s to read the 3-line check + decide).
REVIEW_SECONDS_PER_CARD = 30
REVIEW_BUDGET_SECONDS = 180

#: Breakout Flash thresholds (task 82).
FLASH_MIN_VELOCITY = 3.0
FLASH_WINDOW_MINUTES = 120
FLASH_MIN_SURFACES = 2
FLASH_STATE_FILENAME = "flash_state.json"

#: Temperature priority for sorting: outrage first.
TEMPERATURE_RANK = {"outrage": 0, "rivalry": 1, "curiosity": 2, "": 3}

CONFIG_FILENAME = "triage_config.json"


@dataclass
class VelocityReading:
    """One velocity sample, fed by the s03 sweep (``velocity.jsonl``).

    Slice-local: core Lead carries no time-series. A reading is a
    spike probe, not a verdict — flash detection only reads it.
    """

    lead_id: str
    surface: str  # youtube | instagram | x | facebook | tiktok | news
    views_per_hour: float
    baseline_rate: float  # that channel's rolling views/hour baseline
    window_minutes: int
    measured_at: str = ""

    @property
    def ratio(self) -> float:
        if self.baseline_rate <= 0:
            return 0.0
        return self.views_per_hour / self.baseline_rate


@dataclass
class MorningQueue:
    shortlist: list = field(default_factory=list)
    flash: Lead | None = None
    flash_reason: str = ""
    expired_ids: list = field(default_factory=list)
    decided_ids: list = field(default_factory=list)
    total_considered: int = 0
    estimated_review_seconds: int = 0
    built_at: str = ""
    #: (lead_id, reason) for every eligible lead the ready-to-cut gate
    #: (task 92) kept out of the shortlist — the queue never silently
    #: drops a story; the reason names why it is not ready to cut.
    excluded: list = field(default_factory=list)

    @property
    def review_budget_ok(self) -> bool:
        return self.estimated_review_seconds <= REVIEW_BUDGET_SECONDS


def load_config(base: str | None = None) -> dict:
    """Optional plain-text overrides (``triage_config.json`` in data dir).

    Keys: ``shortlist_size``, ``review_seconds_per_card``. Missing or
    corrupt config falls back to the module constants — never crash
    triage on a config typo.
    """
    path = os.path.join(base or data_dir(), CONFIG_FILENAME)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    out = {}
    size = payload.get("shortlist_size")
    if isinstance(size, int) and 1 <= size <= 20:
        out["shortlist_size"] = size
    secs = payload.get("review_seconds_per_card")
    if isinstance(secs, int) and 5 <= secs <= 120:
        out["review_seconds_per_card"] = secs
    return out


def latest_leads(records: list[dict]) -> dict[str, Lead]:
    """Dedupe lead records by id, last record wins (append-only store)."""
    out: dict[str, Lead] = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        try:
            lead = from_dict(Lead, record)
        except TypeError:
            continue
        if lead.lead_id:
            out[lead.lead_id] = lead
    return out


def load_leads(base: str | None = None) -> dict[str, Lead]:
    return latest_leads(JsonlStore("leads", base=base).read_all())


def load_packets(base: str | None = None) -> list:
    from mittified_monitor.core.models import AssetPacket

    packets = []
    for record in JsonlStore("packets", base=base).read_all():
        if not isinstance(record, dict):
            continue
        try:
            packets.append(from_dict(AssetPacket, record))
        except TypeError:
            continue
    return packets


def load_velocity_readings(base: str | None = None) -> list[VelocityReading]:
    """Read the s03 velocity feed if present; absent feed = no readings.

    A missing feed must never invent a flash: no data, no flash.
    """
    readings = []
    for record in JsonlStore("velocity", base=base).read_all():
        try:
            readings.append(
                VelocityReading(
                    lead_id=str(record.get("lead_id", "")),
                    surface=str(record.get("surface", "")),
                    views_per_hour=float(record.get("views_per_hour", 0) or 0),
                    baseline_rate=float(record.get("baseline_rate", 0) or 0),
                    window_minutes=int(record.get("window_minutes", 0) or 0),
                    measured_at=str(record.get("measured_at", "")),
                )
            )
        except (TypeError, ValueError):
            continue
    return [r for r in readings if r.lead_id and r.surface]


def _flash_state_path(base: str | None = None) -> str:
    return os.path.join(base or data_dir(), FLASH_STATE_FILENAME)


def read_flash_state(base: str | None = None) -> dict:
    path = _flash_state_path(base)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def write_flash_state(base: str | None, lead_id: str, today: str) -> None:
    path = _flash_state_path(base)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"date": today, "lead_id": lead_id}, f, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def sort_key(lead: Lead) -> tuple:
    """Pre-sort: score desc, temperature, freshest receipt, SNR desc."""
    receipt = parse_ts(lead.earliest_receipt_at)
    receipt_sort = receipt or datetime.min.replace(tzinfo=timezone.utc)
    return (
        -float(lead.score or 0.0),
        TEMPERATURE_RANK.get((lead.temperature or "").lower(), 3),
        -receipt_sort.timestamp(),
        -float(lead.signal_to_noise or 0.0),
    )


def detect_flash(
    leads: dict[str, Lead],
    readings: list[VelocityReading],
    flash_state: dict,
    now: datetime,
) -> tuple[Lead | None, str]:
    """At most one Breakout Flash per day (task 82).

    A lead qualifies when, inside a ``<= 2h`` window ending now, it
    clears ``>= 3x`` velocity on ``>= 2`` distinct surfaces. Returns
    ``(lead, reason)`` or ``(None, reason)`` — the reason always names
    why there is or is not a flash.
    """
    today = now.date().isoformat()
    if flash_state.get("date") == today:
        return None, f"flash already issued today for {flash_state.get('lead_id', '?')}"
    window_start = now - timedelta(minutes=FLASH_WINDOW_MINUTES)
    by_lead: dict[str, dict[str, float]] = {}
    for reading in readings:
        measured = parse_ts(reading.measured_at)
        if measured is None or measured < window_start or measured > now:
            continue
        if reading.window_minutes <= 0 or reading.window_minutes > FLASH_WINDOW_MINUTES:
            continue
        if reading.ratio < FLASH_MIN_VELOCITY:
            continue
        surfaces = by_lead.setdefault(reading.lead_id, {})
        surfaces[reading.surface] = max(
            surfaces.get(reading.surface, 0.0), reading.ratio
        )
    best_id, best_peak = None, 0.0
    for lead_id, surfaces in by_lead.items():
        if len(surfaces) < FLASH_MIN_SURFACES:
            continue
        if lead_id not in leads:
            continue
        peak = max(surfaces.values())
        if peak > best_peak:
            best_id, best_peak = lead_id, peak
    if best_id is None:
        return None, "no lead cleared 3x velocity on 2+ surfaces in the last 2h"
    surfaces = sorted(by_lead[best_id])
    return leads[best_id], (
        f"{best_peak:.1f}x velocity on {', '.join(surfaces)} in the last 2h"
    )


def _packets_by_lead(base: str | None, packets: list) -> dict:
    """Map lead_id -> that lead's packets, for the Decision 2 gate.

    Resolution order mirrors the scoring stage (s08): ``clusters.jsonl``
    first (the gates stage's lead -> packet join), then
    ``gated_stories.jsonl`` audit rows for any lead the cluster file
    did not cover. A row's ``lead_id`` wins when present, else it is
    derived from ``cluster_id`` the way the gates stage writes it
    (``lead-<cluster_id>``, or itself when already ``lead-``-prefixed).
    Packets are last-wins by packet_id (append-only store). A lead
    with no mapping resolves to no packets, and the shortlist gate
    falls back to its flags-only reading — never silently attached
    to unrelated packets.
    """
    by_id = {}
    for packet in packets:
        if getattr(packet, "packet_id", None):
            by_id[packet.packet_id] = packet
    lead_packets: dict[str, list] = {}
    for store_name in ("clusters", "gated_stories"):
        for record in JsonlStore(store_name, base=base).read_all():
            if not isinstance(record, dict):
                continue
            lead_id = str(record.get("lead_id") or "")
            if not lead_id:
                cluster_id = str(record.get("cluster_id") or "")
                if not cluster_id:
                    continue
                lead_id = (cluster_id if cluster_id.startswith("lead-")
                           else f"lead-{cluster_id}")
            if lead_id in lead_packets:
                continue
            ids = [str(i) for i in (record.get("packet_ids") or []) if i]
            if ids:
                lead_packets[lead_id] = [by_id[i] for i in ids
                                         if i in by_id]
    return lead_packets


def build_morning_queue(
    base: str | None = None,
    now: datetime | None = None,
) -> MorningQueue:
    """Build the single pre-sorted morning queue (task 81).

    Excludes, with reasons tracked: blocked leads (gate refusal),
    quarantined / covered / killed leads (terminal states), already-
    decided leads, and 48h-flat expired leads. The shortlist is the
    top ``SHORTLIST_SIZE`` of what remains.
    """
    moment = now or datetime.now(timezone.utc)
    config = load_config(base)
    size = config.get("shortlist_size", SHORTLIST_SIZE)
    per_card = config.get("review_seconds_per_card", REVIEW_SECONDS_PER_CARD)

    leads = load_leads(base)
    packets = load_packets(base)
    state = read_triage_state(base)
    decided = set(state)
    expired = set(expired_leads(list(leads.values()), packets, decided, moment))

    eligible = []
    for lead in leads.values():
        if lead.blocked_reason:
            continue  # gate refusal — never surfaced, reason kept on record
        if (lead.status or "").lower() in ("quarantined", "covered", "killed"):
            continue  # terminal states never re-enter the morning queue
        if lead.lead_id in decided or lead.lead_id in expired:
            continue
        eligible.append(lead)
    eligible.sort(key=sort_key)

    flash, flash_reason = detect_flash(
        {lead.lead_id: lead for lead in eligible},
        load_velocity_readings(base),
        read_flash_state(base),
        moment,
    )
    if flash is not None:
        write_flash_state(base, flash.lead_id, moment.date().isoformat())

    # Task 92 — the shortlist is capped to READY-TO-CUT stories only.
    # build_shortlist (s10) enforces the gate every sweep/queue build:
    # primary receipt present, not blocked/quarantined, no missing
    # evidence, positive score, SNR >= 1.0. Every lead it leaves out
    # comes back with a named reason on queue.excluded — a lead with
    # no receipt can no longer appear in the queue and show only
    # [MISSING_EVIDENCE] on its card. The Flash tier (task 82) is a
    # spike alert, not a cut candidate, so it is not gated here.
    # Decision 2 (2026-12-06): the gate needs each lead's packets to
    # see a podcast primary receipt, so the lead -> packet join
    # (clusters.jsonl / gated_stories.jsonl) is passed through.
    from s10_learning.shortlist import build_shortlist

    shortlist, excluded = build_shortlist(
        eligible, cap=size,
        packets_by_lead=_packets_by_lead(base, packets))
    return MorningQueue(
        shortlist=shortlist,
        flash=flash,
        flash_reason=flash_reason,
        expired_ids=sorted(expired),
        decided_ids=sorted(decided),
        total_considered=len(eligible),
        estimated_review_seconds=len(shortlist) * per_card,
        built_at=utcnow(),
        excluded=excluded,
    )
