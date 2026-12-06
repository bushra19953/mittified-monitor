"""Feud fingerprinting (SOP task 76).

A recurring feud is fingerprinted by entity pair + event window so a
rejected or covered story stays muted unless genuinely new proof or a
direct reply drops.

Fingerprint = sha256 hex (first 16 chars) of::

    <entity-a> | <entity-b> | <window-start-iso-date>

where the pair is sorted (order-independent) and the window start is the
UTC date floored to ``window_days`` blocks since the Unix epoch. Names
are canonicalised through s07's ``normalize_entity`` (task 62) before
hashing, so "Ducky Bhai", "ducky bhai official" and "ducky_bhai" are
the same entity, and a direct reply from handle "creator_beta"
reopens a feud registered under display entity "Creator Beta".

Muting rules:
  - ``register_outcome(fingerprint, outcome)`` records a human/system
    verdict: "rejected" | "covered" | "watching". Rejected/covered mute.
  - A muted feud reopens ONLY when ``new_proof_warrants_reopen`` sees
    either a primary receipt with a source URL never seen for this feud,
    or a direct reply (``metrics["reply_to"]`` set) from one of the pair
    after the last recorded proof.
  - ``record_proof`` logs the new receipt/reply so the same URL can never
    reopen the feud twice.

Persistence is an append-only event log via ``core.store.JsonlStore``;
``load`` replays it. No network, no AI.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from mittified_monitor.core.models import AssetPacket, utcnow
from mittified_monitor.core.store import JsonlStore

# Cross-slice import (same pattern as s03_graph/entities.py): the
# canonical entity form lives in s07; feuds consume it, never redefine it.
from s07_gates.normalize import normalize_entity

from .evidence import classify_packet_evidence

STORE_NAME = "feud_registry"

MUTING_OUTCOMES = {"rejected", "covered"}


def _normalize_name(name: str) -> str:
    """Feud-boundary name form: the shared s07 canonical entity key."""
    return normalize_entity(name or "")


def feud_fingerprint(
    entity_a: str,
    entity_b: str,
    first_seen_at: str,
    window_days: int = 7,
) -> str:
    """Stable fingerprint for an entity pair + event window.

    ``first_seen_at`` is ISO-8601; the window start is its UTC date floored
    to ``window_days`` since 1970-01-01. Same pair + same window always
    yields the same fingerprint; a new window yields a new one.
    """
    from datetime import date, timedelta

    a, b = sorted((_normalize_name(entity_a), _normalize_name(entity_b)))
    day = date.fromisoformat(first_seen_at[:10])
    epoch = date(1970, 1, 1)
    block = (day - epoch).days // window_days
    window_start = (epoch + timedelta(days=block * window_days)).isoformat()
    raw = f"{a}|{b}|{window_start}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass
class FeudRecord:
    fingerprint: str
    entities: tuple = ()
    outcome: str = "watching"  # watching | rejected | covered
    last_proof_at: str = ""
    seen_urls: set = field(default_factory=set)

    @property
    def is_muted(self) -> bool:
        return self.outcome in MUTING_OUTCOMES


class FeudRegistry:
    """In-memory registry with append-only JSONL event persistence."""

    def __init__(self, store: JsonlStore | None = None):
        self._records: dict[str, FeudRecord] = {}
        self._store = store

    def _log(self, event: dict) -> None:
        if self._store is not None:
            self._store.append(event)

    def register_outcome(
        self, fingerprint: str, outcome: str, entities: tuple = (), at: str | None = None
    ) -> FeudRecord:
        """Record a verdict for a feud. Outcome must be watching/rejected/covered."""
        if outcome not in ("watching", "rejected", "covered"):
            raise ValueError(f"unknown feud outcome: {outcome!r}")
        record = self._records.get(fingerprint)
        if record is None:
            record = FeudRecord(fingerprint=fingerprint, entities=tuple(entities))
            self._records[fingerprint] = record
        record.outcome = outcome
        self._log(
            {
                "type": "outcome",
                "fingerprint": fingerprint,
                "entities": list(record.entities),
                "outcome": outcome,
                "at": at or utcnow(),
            }
        )
        return record

    def get(self, fingerprint: str) -> FeudRecord | None:
        return self._records.get(fingerprint)

    def is_muted(self, fingerprint: str) -> bool:
        record = self._records.get(fingerprint)
        return bool(record and record.is_muted)

    def new_proof_warrants_reopen(
        self, fingerprint: str, packet: AssetPacket
    ) -> bool:
        """True only for genuinely new proof or a direct reply (task 76)."""
        record = self._records.get(fingerprint)
        if record is None or not record.is_muted:
            return True  # nothing muted: nothing to reopen
        metrics = packet.metrics or {}
        is_new_receipt = (
            classify_packet_evidence(packet) == "primary"
            and packet.source_url
            and packet.source_url not in record.seen_urls
        )
        is_direct_reply = bool(metrics.get("reply_to")) and (
            _normalize_name(packet.creator_handle)
            in {_normalize_name(e) for e in record.entities}
        )
        return is_new_receipt or is_direct_reply

    def record_proof(self, fingerprint: str, packet: AssetPacket) -> FeudRecord | None:
        """Log a new receipt/reply so the same URL never reopens twice."""
        record = self._records.get(fingerprint)
        if record is None:
            return None
        if packet.source_url:
            record.seen_urls.add(packet.source_url)
        if packet.captured_at > record.last_proof_at:
            record.last_proof_at = packet.captured_at
        self._log(
            {
                "type": "proof",
                "fingerprint": fingerprint,
                "packet_id": packet.packet_id,
                "source_url": packet.source_url,
                "at": packet.captured_at,
            }
        )
        return record

    def load(self) -> None:
        """Replay the append-only event log into memory."""
        if self._store is None:
            return
        for event in self._store.read_all():
            fp = event.get("fingerprint", "")
            if not fp:
                continue
            record = self._records.get(fp)
            if record is None:
                record = FeudRecord(
                    fingerprint=fp, entities=tuple(event.get("entities", []))
                )
                self._records[fp] = record
            if event.get("type") == "outcome":
                record.outcome = event.get("outcome", record.outcome)
            elif event.get("type") == "proof":
                if event.get("source_url"):
                    record.seen_urls.add(event["source_url"])
                if event.get("at", "") > record.last_proof_at:
                    record.last_proof_at = event["at"]
