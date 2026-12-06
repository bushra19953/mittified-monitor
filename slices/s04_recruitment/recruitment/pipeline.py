"""Pipeline — wires tasks 31-40 together for one recruitment run.

Pure logic lives in the sibling modules; this class owns the registries
(alias index, flop records, loop records), persists recruited candidates to
the append-only JSONL store, and returns a RecruitmentRun report. No network
calls, no logins, no paid services.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone

from mittified_monitor.core.models import Lead, utcnow
from mittified_monitor.core.store import JsonlStore

from .aliases import AliasIndex, normalise_handle
from .decay import decay_quiet_creators
from .flops import record_flop, should_check_now
from .histories import build_history_run
from .loops import apply_loop_downrank, record_loop
from .models import (
    CollisionEvent,
    CreatorHistory,
    DiscoveryHealth,
    FlopRecord,
    HistoryRun,
    LoopRecord,
    MultiPlatformSpike,
    RecruitmentCandidate,
    RecruitmentRun,
    Shock,
)
from .recruitment import (
    detect_collision,
    recruit_from_lead,
    recruitment_blocked_reason,
)
from .regional import NICHE_THRESHOLDS, surface_regional_risers
from .second_degree import bud_second_degree
from .turnover import assess_discovery_health


def _now_dt() -> datetime:
    return datetime.now(timezone.utc)


class RecruitmentEngine:
    """Stateful engine for one slice run. Registries live in memory; only
    recruited candidates are persisted (append-only JSONL)."""

    def __init__(
        self,
        store_base: str | None = None,
        niche_thresholds: dict[str, float] | None = None,
    ) -> None:
        self.candidate_store = JsonlStore("recruitment_candidates", base=store_base)
        self.history_store = JsonlStore("creator_histories", base=store_base)
        self.rising_store = JsonlStore("rising_candidates", base=store_base)
        self.alias_index = AliasIndex()
        self.niche_thresholds = dict(niche_thresholds or NICHE_THRESHOLDS)
        self.flops: dict[str, FlopRecord] = {}
        self.loops: dict[frozenset, LoopRecord] = {}

    # -- registries -----------------------------------------------------
    def register_nodes(self, nodes) -> None:
        for node in nodes:
            self.alias_index.register(node)

    def record_flop_for(
        self, node_id: str, flop_lead_id: str = "", flop_at: str = ""
    ) -> FlopRecord:
        record = record_flop(node_id, flop_lead_id, flop_at)
        self.flops[node_id] = record
        return record

    # -- task 32 / 33 / 34 ----------------------------------------------
    def process_verified_lead(
        self,
        lead: Lead,
        tagged_people: list[dict] | None = None,
        edges=(),
        nodes_by_id: dict | None = None,
        now: str = "",
    ) -> list[RecruitmentCandidate]:
        """Recruit from a verified lead (32) and bud 2nd-degree circles
        around every recruit (34). Fresh recruits win on duplicates."""
        blocked = recruitment_blocked_reason(lead)
        if blocked:
            return []
        known_handles: set[str] = set()
        for n in (nodes_by_id or {}).values():
            known_handles.add(normalise_handle(n.canonical_name))
            known_handles.update(
                normalise_handle(a) for a in (n.aliases or {}).values()
            )
        fresh = recruit_from_lead(
            lead,
            tagged_people=tagged_people,
            known_handles=tuple(known_handles),
            now=now,
        )
        buds: list[RecruitmentCandidate] = []
        for cand in fresh:
            node_id = (
                self.alias_index.resolve("youtube", cand.handle) or cand.handle
            )
            buds.extend(
                bud_second_degree(
                    list(edges),
                    node_id,
                    nodes_by_id=nodes_by_id,
                    now=now,
                )
            )
        seen: set[str] = set()
        out: list[RecruitmentCandidate] = []
        for cand in fresh + buds:
            key = normalise_handle(cand.handle)
            if key in seen:
                continue
            seen.add(key)
            out.append(cand)
        return out

    def process_collision(
        self,
        event: CollisionEvent,
        nodes,
        now: str = "",
    ) -> RecruitmentCandidate | None:
        """Collision recruitment (33). None when there is no recruitment case."""
        return detect_collision(event, list(nodes), now=now)

    # -- task 35 ----------------------------------------------------------
    def fan_out_spike(
        self, node_id: str, spiked_platform: str | None = None
    ) -> list[str]:
        """Platforms to monitor when a canonical node spikes (35)."""
        return self.alias_index.fan_out(node_id, spiked_platform)

    # -- task 39 ----------------------------------------------------------
    def flop_check(
        self,
        node_id: str,
        spike: MultiPlatformSpike | None = None,
        now: datetime | None = None,
    ) -> tuple[bool, str]:
        """(should_check, reason) for a flopped entity (39)."""
        record = self.flops.get(node_id)
        if record is None:
            return True, "not_on_flop_cooldown"
        return should_check_now(record, spike, now or _now_dt())

    # -- daily maintenance: tasks 31, 36, 37, 40 -------------------------
    def daily_maintenance(
        self,
        daily_sets: list,
        base_terms: list[str],
        nodes,
        activity: dict,
        risers: list[RecruitmentCandidate] | None = None,
        shocks: list[Shock] | None = None,
        now: datetime | None = None,
    ) -> RecruitmentRun:
        """One daily pass: discovery health (31), quiet decay (36),
        recycled-loop downrank (37), regional surfacing (40)."""
        moment = now or _now_dt()
        health = assess_discovery_health(daily_sets, base_terms)
        decayed = decay_quiet_creators(list(nodes), activity, moment)
        downranked = apply_loop_downrank(
            list(self.loops.values()), list(shocks or []), moment
        )
        for record in downranked:
            self.loops[record.pair] = record
        surfaced = surface_regional_risers(
            list(risers or []), thresholds=self.niche_thresholds
        )
        notes: list[str] = []
        if health.dominated:
            notes.append(health.recommendation)
        if decayed:
            notes.append(f"{len(decayed)} quiet creator(s) decayed.")
        if surfaced:
            notes.append(f"{len(surfaced)} regional riser(s) surfaced.")
        return RecruitmentRun(
            run_at=utcnow(),
            decayed=decayed,
            downranked_loops=[r for r in downranked if r.status == "downranked"],
            surfaced_regional=surfaced,
            health=health,
            notes=notes,
        )

    def record_loop_for(self, pair, now: str, shock: Shock | None = None) -> LoopRecord:
        """Bump the loop record for an entity pair (37)."""
        return record_loop(self.loops, pair, now, shock=shock)

    # -- creator histories (phase 2) ----------------------------------------
    def load_histories(self) -> dict[str, CreatorHistory]:
        """Latest saved history per creator_key (append-only store, later
        rows win). Empty when no history run has been saved yet."""
        latest: dict[str, CreatorHistory] = {}
        for row in self.history_store.read_all():
            if not isinstance(row, dict) or not row.get("creator_key"):
                continue
            known = {f.name for f in CreatorHistory.__dataclass_fields__.values()}
            latest[str(row["creator_key"])] = CreatorHistory(
                **{k: v for k, v in row.items() if k in known})
        return latest

    def build_histories(
        self,
        packets,
        nodes=None,
        now: str | datetime | None = None,
        base_terms: list[str] | None = None,
    ) -> HistoryRun:
        """Build per-creator histories from stored packets, detect rising
        candidates, and persist both: histories to `creator_histories.jsonl`
        (one snapshot row per creator per run) and rising candidates to
        `rising_candidates.jsonl`. Probation state carries forward from
        the previously saved histories. Returns the HistoryRun report.
        Packets are read-only here; nothing in the packet store is touched.
        """
        previous = self.load_histories()
        run = build_history_run(
            list(packets), nodes=nodes, now=now, previous=previous,
            base_terms=base_terms,
        )
        for history in run.histories:
            self.history_store.append(asdict(history))
        for cand in run.rising:
            self.rising_store.append(asdict(cand))
        return run

    def load_rising_candidates(self) -> list[dict]:
        """All persisted rising-candidate records (raw dicts)."""
        return self.rising_store.read_all()

    # -- persistence ------------------------------------------------------
    def save_candidates(self, candidates: list[RecruitmentCandidate]) -> int:
        """Append candidates to the JSONL store. Returns rows written."""
        for cand in candidates:
            self.candidate_store.append(asdict(cand))
        return len(candidates)

    def load_candidates(self) -> list[dict]:
        """All persisted candidate records (raw dicts)."""
        return self.candidate_store.read_all()


def _load_graph_nodes(base: str | None) -> list[dict]:
    """Graph nodes from the latest graph_state snapshot in `base`
    (the s03 stage's output). Tolerates node-shaped rows too. Empty
    when no graph snapshot exists yet — histories still build, every
    creator just counts as unseen."""
    rows = JsonlStore("graph_state", base=base).read_all()
    snapshots = [r for r in rows if r.get("type") == "snapshot"]
    if snapshots:
        nodes = snapshots[-1].get("nodes", [])
        return [n for n in nodes if isinstance(n, dict)]
    return [r for r in rows if isinstance(r, dict)
            and r.get("canonical_name")]


def run_histories_stage(
    base: str | None = None,
    packets_base: str | None = None,
    now: str | datetime | None = None,
) -> dict:
    """Stage entry point for the pipeline (parent-owned `__main__.py`
    calls stages like this; it does not edit that file).

    Reads AssetPackets from `packets.jsonl` in `packets_base` (defaults
    to `base`), resolves creators against the graph roster in `base`,
    and writes `creator_histories.jsonl` + `rising_candidates.jsonl`
    into `base`. `packets_base` exists so a read-only live data dir can
    be the packet source while outputs land in a scratch/dev data dir.
    The packet store is never written. Returns a report dict; the
    on-disk files stay the ground truth for the counts.
    """
    packets = JsonlStore("packets", base=packets_base or base).read_all()
    # The graph roster may live in either dir (source dir on a live
    # run, output dir on a dev run): union both, keyed by node_id, so
    # a known creator is never misread as unseen.
    seen: set[str] = set()
    nodes: list[dict] = []
    for source in (packets_base, base):
        for node in _load_graph_nodes(source):
            key = node.get("node_id") or node.get("canonical_name", "")
            if key and key not in seen:
                seen.add(key)
                nodes.append(node)
    engine = RecruitmentEngine(store_base=base)
    run = engine.build_histories(packets, nodes=nodes, now=now)
    report = {
        "packets_read": len(packets),
        "creators": len(run.histories),
        "baselined": run.baselined_count,
        "thin": run.thin_count,
        "rising": len(run.rising),
        "rising_handles": [c.handle for c in run.rising],
        "burst_handles": run.burst_handles,
        "capture_days": run.capture_days,
        "turnover": run.health.turnover if run.health else 0.0,
        "dominated": run.health.dominated if run.health else False,
        "notes": run.notes,
    }
    print(
        f"histories: packets={report['packets_read']} "
        f"creators={report['creators']} baselined={report['baselined']} "
        f"thin={report['thin']} rising={report['rising']} "
        f"bursts={len(report['burst_handles'])} "
        f"capture_days={report['capture_days']}"
    )
    return report

