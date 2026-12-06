"""Rising-creator discovery — tasks 23 and 24.

Task 23: discover unindexed creators from outbound @mentions, YouTube
description credits, pinned comments, and News/TV tags — never from static
seed lists. Extraction is deterministic text parsing of already-captured
public text; it performs no network calls and never touches private data.

Task 24: reserve 40% of each discovery cycle's bandwidth for rising
10k–200k creators and starved biomes (esports/PMGC, rap, podcasts,
FIR/civic) that the stale loops miss. Reserved slots are never handed to
stale-loop creators; unspent reserved slots are reported, not silently
reassigned.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

DISCOVERY_CANDIDATES_STORE = "discovery_candidates"
# Default discovery-cycle size: how many candidates one pass may queue for
# monitoring. 40% of these slots are reserved (DiscoveryBudget).
DEFAULT_DISCOVERY_SLOTS = 10

# --- task 24: bandwidth reservation -------------------------------------------
RESERVED_FRACTION = 0.40
RISING_SUBS_MIN = 10_000
RISING_SUBS_MAX = 200_000
STARVED_BIOMES = {"esports", "pmgc", "rap", "podcasts", "fir_civic"}

# --- task 23: extraction patterns ---------------------------------------------
# @handle: '@' not preceded by a word char (so emails never match), handle
# starts with a letter/underscore and may contain letters, digits, '.', '_'.
MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z_][\w.]{0,29})")
# Credit lines: "ft. X", "feat. X", "with X", "credit: X", "guest X", "collab X".
CREDIT_LINE_RE = re.compile(
    r"\b(?:ft\.?|feat\.?|featuring|with|credit|guest|collab(?:oration)?(?: with)?)"
    r"\s*:?\s+(.+)$", re.IGNORECASE)
# A plausible bare name after a credit marker: 1–4 capitalised words.
BARE_NAME_RE = re.compile(r"^([A-Z][\w'.-]*(?:\s+[A-Z][\w'.-]*){0,3})")


@dataclass
class Candidate:
    """One discovered creator candidate (task 23)."""

    name: str  # handle (with @) or bare name as extracted
    source: str  # mention | credit | pinned_comment | news_tag
    source_url: str = ""
    first_seen_at: str = ""
    subscribers: int = 0  # 0 = unknown; only set from public counts
    biome: str = ""  # esports | pmgc | rap | podcasts | fir_civic | ""

    def is_rising(self) -> bool:
        """Task 24: rising 10k–200k creator, or from a starved biome."""
        if RISING_SUBS_MIN <= self.subscribers <= RISING_SUBS_MAX:
            return True
        return self.biome.strip().lower() in STARVED_BIOMES

    def key(self) -> str:
        return self.name.strip().lower()


def extract_mentions(text: str) -> list[str]:
    """All @handles in `text`, in order, deduplicated. Emails never match
    because the '@' must not be preceded by a word character."""
    seen: list[str] = []
    for m in MENTION_RE.finditer(text or ""):
        handle = "@" + m.group(1).rstrip(".")
        if handle not in seen:
            seen.append(handle)
    return seen


def extract_description_credits(text: str) -> list[str]:
    """Creator names from YouTube description credit lines.

    @mentions on a credit line are taken verbatim; otherwise the bare name
    after ft./feat./with/credit/guest/collab is taken. Lines without a
    credit marker contribute nothing — a bare name in running prose is not
    a credit.
    """
    found: list[str] = []
    for line in (text or "").splitlines():
        m = CREDIT_LINE_RE.search(line)
        if not m:
            continue
        tail = m.group(1).strip()
        mentions = extract_mentions(tail)
        if mentions:
            found.extend(h for h in mentions if h not in found)
            continue
        name = BARE_NAME_RE.match(tail)
        if name and name.group(1).strip() not in found:
            found.append(name.group(1).strip())
    return found


def extract_pinned_comment_mentions(comment_text: str) -> list[str]:
    """@mentions inside a pinned comment (same rules as plain mentions)."""
    return extract_mentions(comment_text)


def extract_news_tags(tags: list[str]) -> list[str]:
    """News/TV tags normalised into candidate names (task 23)."""
    out: list[str] = []
    for tag in tags or []:
        name = (tag or "").strip()
        if name and name.lower() not in [o.lower() for o in out]:
            out.append(name)
    return out


def discover_candidates(mentions_text: str = "", description_text: str = "",
                         pinned_comment_text: str = "", news_tags: list[str] | None = None,
                         source_url: str = "", at: str | None = None) -> list[Candidate]:
    """Task 23: gather every candidate named across the four discovery
    surfaces for one captured item, deduplicated by normalised name. The
    first surface that names a candidate wins the `source` label."""
    at = at or utcnow()
    found: dict[str, Candidate] = {}

    def _add(names: list[str], source: str) -> None:
        for name in names:
            key = name.strip().lower()
            if key and key not in found:
                found[key] = Candidate(name=name.strip(), source=source,
                                       source_url=source_url, first_seen_at=at)

    _add(extract_mentions(mentions_text), "mention")
    _add(extract_description_credits(description_text), "credit")
    _add(extract_pinned_comment_mentions(pinned_comment_text), "pinned_comment")
    _add(extract_news_tags(news_tags or []), "news_tag")
    return list(found.values())


@dataclass
class Allocation:
    """Result of one discovery-cycle budget split (task 24)."""

    core: list = field(default_factory=list)
    rising: list = field(default_factory=list)
    reserved_unused: int = 0
    total_slots: int = 0


class DiscoveryBudget:
    """Task 24: 40% of discovery bandwidth is reserved for rising creators
    and starved biomes. Reserved slots are filled ONLY from rising
    candidates; any that stay empty are reported as `reserved_unused` and
    are never handed to the stale core loop."""

    def __init__(self, reserved_fraction: float = RESERVED_FRACTION) -> None:
        if not 0.0 <= reserved_fraction <= 1.0:
            raise ValueError("reserved_fraction must be between 0 and 1")
        self.reserved_fraction = reserved_fraction

    def allocate(self, total_slots: int, core_candidates: list,
                 rising_candidates: list) -> Allocation:
        if total_slots < 0:
            raise ValueError("total_slots must be >= 0")
        reserved = int(total_slots * self.reserved_fraction)
        core_slots = total_slots - reserved
        core = list(core_candidates)[:core_slots]
        rising = list(rising_candidates)[:reserved]
        return Allocation(core=core, rising=rising,
                          reserved_unused=reserved - len(rising),
                          total_slots=total_slots)


def _packet_fields(packet, name: str, default=""):
    if isinstance(packet, dict):
        return packet.get(name, default)
    return getattr(packet, name, default)


def _packet_metrics(packet) -> dict:
    metrics = _packet_fields(packet, "metrics", {}) or {}
    return metrics if isinstance(metrics, dict) else {}


def run_discovery_cycle(packets, total_slots: int = DEFAULT_DISCOVERY_SLOTS,
                        base: str | None = None, graph_nodes=None,
                        now: str | None = None) -> dict:
    """Task 24: one discovery cycle that actually honours the 40% reservation.

    Extracts candidates from the packets' text (task 23), enriches each
    candidate with public subscriber counts / biome — from the candidate's
    own packet metrics first, then the graph roster's stored public counts
    — partitions them into stale-loop core vs rising, allocates through
    `DiscoveryBudget`, and persists ONLY the allocated candidates to
    `discovery_candidates.jsonl` (the queue for monitoring).

    Reserved slots are never handed to the stale loop: when rising
    candidates are short, the leftover is reported as `reserved_unused`
    and the core loop still gets only its 60%. Returns a report dict;
    the on-disk store stays the ground truth for what was queued.
    """
    now = now or utcnow()
    # Public counts per creator handle, from each creator's own packets.
    own_counts: dict[str, dict] = {}
    for packet in packets or []:
        handle = str(_packet_fields(packet, "creator_handle", "") or "").strip()
        if not handle:
            continue
        metrics = _packet_metrics(packet)
        subs = int(metrics.get("subscribers") or 0)
        biome = str(metrics.get("biome") or "").strip()
        entry = own_counts.setdefault(handle.lower(), {"subscribers": 0, "biome": ""})
        entry["subscribers"] = max(entry["subscribers"], subs)
        entry["biome"] = entry["biome"] or biome
    # Fallback: the graph roster's stored public subscriber counts.
    roster_subs: dict[str, int] = {}
    for node in graph_nodes or []:
        if isinstance(node, dict):
            name = str(node.get("canonical_name") or node.get("node_id") or "")
            subs = int(node.get("subscribers") or 0)
        else:
            name = str(getattr(node, "canonical_name", "") or getattr(node, "node_id", ""))
            subs = int(getattr(node, "subscribers", 0) or 0)
        if name:
            roster_subs[name.strip().lower()] = max(
                roster_subs.get(name.strip().lower(), 0), subs)

    found: dict[str, Candidate] = {}
    for packet in packets or []:
        text = str(_packet_fields(packet, "text", "") or "")
        metrics = _packet_metrics(packet)
        description = str(metrics.get("description") or "")
        pinned = str(metrics.get("pinned_comment") or "")
        news_tags = metrics.get("news_tags") or []
        for cand in discover_candidates(
                mentions_text=text, description_text=description,
                pinned_comment_text=pinned, news_tags=news_tags,
                source_url=str(_packet_fields(packet, "source_url", "") or ""),
                at=now):
            key = cand.key()
            if key not in found:
                found[key] = cand

    for cand in found.values():
        counts = own_counts.get(cand.key(), {})
        subs = counts.get("subscribers", 0)
        if not subs:
            subs = roster_subs.get(cand.key(), 0)
        cand.subscribers = subs
        cand.biome = cand.biome or counts.get("biome", "")

    candidates = list(found.values())
    rising = [c for c in candidates if c.is_rising()]
    core = [c for c in candidates if not c.is_rising()]
    allocation = DiscoveryBudget().allocate(total_slots, core, rising)

    queued: list[dict] = []
    if base is not None:
        store = JsonlStore(DISCOVERY_CANDIDATES_STORE, base=base)
        for slot, cands in (("core", allocation.core),
                            ("rising", allocation.rising)):
            for cand in cands:
                row = {**asdict(cand), "slot": slot, "allocated_at": now}
                store.append(row)
                queued.append(row)

    return {
        "total_candidates": len(candidates),
        "core_queued": len(allocation.core),
        "rising_queued": len(allocation.rising),
        "reserved_unused": allocation.reserved_unused,
        "total_slots": total_slots,
        "queued": queued,
    }
