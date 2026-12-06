"""Detail-view data layer for the triage UI (s09, task: detail screens).

Pure read-only functions over the flat files in a data dir (``base``).
No network, no writes, no fixture/mock data, no invented rows: every
number comes from a file that exists under ``base``, and every empty
screen says so honestly and names what data would fill it.

Data sources (all read, never written):
- ``config.ini`` — configured surfaces/handles/feeds per platform.
- ``packets.jsonl`` — captured packets (per-platform counts, latest
  ``captured_at``, published dates, creator handles, comment packets).
- ``leads.jsonl`` — latest row per ``lead_id`` wins (append-only store).
- ``gated_stories.jsonl`` — gate verdicts + packet ids per lead.
- ``graph_state.jsonl`` — latest snapshot: graph nodes (entity roster)
  and edges.
- ``learning_state.json`` + ``gap_candidates.jsonl`` +
  ``decisions.jsonl`` (absent file = zero decisions, said so).

Cross-slice pure functions are reused, never re-implemented:
``s08_scoring.evidence.evidence_counts`` (receipts/corroboration),
``s04_recruitment.recruitment.histories.build_creator_histories`` /
``detect_rising`` (creator histories), ``s09_triage.cards.package_lead``
(heated comments), ``s03_graph.mention_velocity`` (trend velocity).
"""

from __future__ import annotations

import configparser
import importlib.util
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone

SURFACES = (
    "youtube",
    "instagram",
    "news",
    "x",
    "facebook",
    "tiktok",
    "reddit",
    "podcasts",
)

# config.ini location per surface: (section, key). x/tiktok/facebook are
# handle/page lists, the rest are mirror/feed lists under [mirrors].
_SURFACE_CONFIG = {
    "youtube": ("mirrors", "youtube"),
    "instagram": ("mirrors", "instagram"),
    "news": ("mirrors", "news"),
    "x": ("x", "handles"),
    "facebook": ("facebook", "pages"),
    "tiktok": ("tiktok", "handles"),
    "reddit": ("mirrors", "reddit"),
    "podcasts": ("mirrors", "podcasts"),
}


def _project_root() -> str:
    path = os.path.dirname(os.path.abspath(__file__))
    for _ in range(3):  # ui/ -> mittified_monitor/ -> src/ -> project root
        path = os.path.dirname(path)
    return path


def _ensure_slice_paths() -> None:
    """Make the cross-slice pure modules importable (same walk-up as
    shell.py; harmless when the paths are already present)."""
    root = _project_root()
    for candidate in (
        os.path.join(root, "slices"),
        os.path.join(root, "slices", "s04_recruitment"),
    ):
        if os.path.isdir(candidate) and candidate not in sys.path:
            sys.path.insert(0, candidate)


# ---------------------------------------------------------------------------
# Low-level readers (missing file = empty, never an exception)
# ---------------------------------------------------------------------------


def read_jsonl(base: str, name: str) -> list[dict]:
    """All rows of ``<base>/<name>.jsonl``; missing file -> []. Bad rows
    are skipped, never crash the view."""
    path = os.path.join(base, name + ".jsonl")
    rows: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def read_json(base: str, name: str) -> dict:
    """One JSON object from ``<base>/<name>.json``; missing/bad -> {}."""
    path = os.path.join(base, name + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config(base: str) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read(os.path.join(base, "config.ini"), encoding="utf-8")
    return cfg


def _split_list(raw: str) -> list[str]:
    return [item.strip() for item in (raw or "").split(",") if item.strip()]


def _parse_dt(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def load_packets(base: str) -> list:
    """Packets as core ``AssetPacket`` objects (extra fields dropped by
    ``from_dict``); rows missing the required fields are skipped."""
    from mittified_monitor.core.models import AssetPacket, from_dict

    packets = []
    for row in read_jsonl(base, "packets"):
        try:
            packets.append(from_dict(AssetPacket, row))
        except TypeError:
            continue
    return packets


def latest_leads(base: str) -> list[dict]:
    """Latest row per lead_id (append-only store: last row wins)."""
    latest: dict[str, dict] = {}
    for row in read_jsonl(base, "leads"):
        lead_id = row.get("lead_id")
        if lead_id:
            latest[lead_id] = row
    return list(latest.values())


def latest_graph_snapshot(base: str) -> dict:
    rows = read_jsonl(base, "graph_state")
    return rows[-1] if rows else {}


# ---------------------------------------------------------------------------
# Surfaces
# ---------------------------------------------------------------------------


def surface_rows(base: str) -> list[dict]:
    """One row per surface: what is configured, what is in the store.

    Status: "live" when packets exist; "no packets in store" when
    configured but empty; "not configured" when config has no entries.
    """
    cfg = load_config(base)
    packets = read_jsonl(base, "packets")
    counts: Counter = Counter()
    kinds: dict[str, Counter] = {}
    latest: dict[str, str] = {}
    for row in packets:
        platform = row.get("platform") or ""
        counts[platform] += 1
        kinds.setdefault(platform, Counter())[row.get("kind") or ""] += 1
        captured = row.get("captured_at") or ""
        if captured and captured > latest.get(platform, ""):
            latest[platform] = captured
    rows = []
    for surface in SURFACES:
        section, key = _SURFACE_CONFIG[surface]
        configured = (
            _split_list(cfg.get(section, key, fallback=""))
            if cfg.has_section(section)
            else []
        )
        count = counts.get(surface, 0)
        if count > 0:
            status = "live"
        elif configured:
            status = "no packets in store"
        else:
            status = "not configured"
        rows.append(
            {
                "surface": surface,
                "configured": configured,
                "configured_count": len(configured),
                "packets": count,
                # Kind breakdown (clip/post/comment/story/...) so a
                # surface's comments and stories are visible, not just
                # its total — the story proof lives or dies here.
                "kinds": dict(sorted(kinds.get(surface, {}).items())),
                "latest_captured_at": latest.get(surface, ""),
                "status": status,
            }
        )
    return rows


def surface_summary(base: str) -> dict:
    rows = surface_rows(base)
    return {
        "rows": rows,
        "total_packets": sum(r["packets"] for r in rows),
        "live_surfaces": sum(1 for r in rows if r["status"] == "live"),
        "surfaces": len(rows),
    }


# ---------------------------------------------------------------------------
# Leads
# ---------------------------------------------------------------------------


def lead_data(base: str) -> dict:
    """Admitted AND quarantined leads, latest row per lead_id.

    Receipts/corroboration per lead come from its gated story's packet
    ids via ``s08_scoring.evidence.evidence_counts``. Velocity is
    honest "—": no per-lead view data exists in the store, so no
    velocity number is computed or shown.
    """
    _ensure_slice_paths()
    from s08_scoring.evidence import evidence_counts

    leads = latest_leads(base)
    gated = {
        row.get("lead_id"): row
        for row in read_jsonl(base, "gated_stories")
        if row.get("lead_id")
    }
    packets_by_id = {p.packet_id: p for p in load_packets(base)}
    status_counts: Counter = Counter()
    blocked_counts: Counter = Counter()
    rows = []
    for lead in leads:
        status = lead.get("status") or ""
        status_counts[status] += 1
        blocked = lead.get("blocked_reason") or ""
        if blocked:
            blocked_counts[blocked] += 1
        gate = gated.get(lead.get("lead_id"), {})
        gate_packets = [
            packets_by_id[pid]
            for pid in (gate.get("packet_ids") or [])
            if pid in packets_by_id
        ]
        counts = evidence_counts(gate_packets)
        rows.append(
            {
                "lead_id": lead.get("lead_id", ""),
                "title": lead.get("title", ""),
                "score": lead.get("score", 0.0),
                "signal_to_noise": lead.get("signal_to_noise", 0.0),
                "temperature": lead.get("temperature", ""),
                "status": status,
                "blocked_reason": blocked,
                "missing_evidence": lead.get("missing_evidence") or [],
                "platforms": lead.get("platforms") or [],
                "earliest_receipt_at": lead.get("earliest_receipt_at", ""),
                "created_at": lead.get("created_at", ""),
                "gate_passed": gate.get("passed"),
                "verdict_gate": gate.get("verdict_gate", ""),
                "receipts": counts["receipts"],
                "primary": counts["primary"],
                "corroboration": counts["corroboration"],
                "rumor": counts["rumor"],
                "velocity": "—",
            }
        )
    rows.sort(key=lambda r: (-(r["score"] or 0.0), r["lead_id"]))
    admitted = sum(
        1
        for row in rows
        if row["gate_passed"] is True and row["status"] != "quarantined"
    )
    return {
        "rows": rows,
        "total": len(rows),
        "admitted": admitted,
        "quarantined": status_counts.get("quarantined", 0),
        "scored": sum(1 for r in rows if (r["score"] or 0.0) > 0),
        "status_counts": dict(status_counts),
        "blocked_counts": dict(blocked_counts),
    }


# ---------------------------------------------------------------------------
# Creators
# ---------------------------------------------------------------------------


def creator_data(base: str, now=None) -> dict:
    """Creator histories computed live from stored packets.

    Note (shown in the view): histories are computed from stored
    packets on every open — no persisted histories file exists in the
    data dir. ``now`` is a test hook; live it defaults to the current
    time inside ``build_creator_histories``.
    """
    _ensure_slice_paths()
    from recruitment.histories import build_creator_histories, detect_rising

    packets = load_packets(base)
    snapshot = latest_graph_snapshot(base)
    nodes = snapshot.get("nodes") or []
    histories, roster = build_creator_histories(packets, nodes=nodes, now=now)
    known_keys = {str(n.get("node_id", "")) for n in nodes if isinstance(n, dict)}
    known_keys |= {
        str(n.get("canonical_name", "")) for n in nodes if isinstance(n, dict)
    }
    rising = detect_rising(histories, known_keys, now=now)
    rising_keys = {c.handle for c in rising} | {
        c.canonical_name for c in rising
    }
    rows = []
    for h in histories:
        rows.append(
            {
                "creator_key": h.creator_key,
                "display_handle": h.display_handle,
                "creator_kind": h.creator_kind,
                "platforms": list(h.platforms),
                "packet_count": h.packet_count,
                "dated_count": h.dated_count,
                "span_days": h.span_days,
                "first_published_at": h.first_published_at,
                "last_published_at": h.last_published_at,
                "recent_count": h.recent_count,
                "recent_window_days": h.recent_window_days,
                "baseline_status": h.baseline_status,
                "baseline_reason": h.baseline_reason,
                "burst": h.burst,
                "own_baseline_z": h.own_baseline_z,
                "roster_baseline_z": h.roster_baseline_z,
                "probation_state": h.probation_state,
                "rising": (
                    h.display_handle in rising_keys or h.creator_key in rising_keys
                ),
            }
        )
    return {
        "rows": rows,
        "total": len(rows),
        "creators": sum(1 for r in rows if r["creator_kind"] == "creator"),
        "outlets": sum(1 for r in rows if r["creator_kind"] == "outlet"),
        "rising": [
            {"handle": c.handle, "velocity": c.velocity, "evidence": c.evidence}
            for c in rising
        ],
        "roster": roster,
        "note": (
            "Histories are computed from stored packets on every open — "
            "no persisted histories file exists in this data dir."
        ),
    }


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------


def comment_data(base: str) -> dict:
    """kind="comment" packets (the store's own comment surface) plus
    per-story heated comments via ``s09_triage.cards.package_lead``.

    The honest empty state: the store holds zero kind="comment"
    packets — YouTube/TikTok/Reddit comment adapters are proven in
    scratch, not yet wired into the sweep.
    """
    _ensure_slice_paths()
    from mittified_monitor.core.models import Lead, from_dict
    from s09_triage import cards as cards_mod

    packets = load_packets(base)
    comment_packets = [p for p in packets if p.kind == "comment"]
    heated = []
    for lead_row in latest_leads(base):
        try:
            lead = from_dict(Lead, lead_row)
        except TypeError:
            continue
        package = cards_mod.package_lead(lead, packets)
        if not package.comments:
            continue
        heated.append(
            {
                "lead_id": lead.lead_id,
                "title": lead.title,
                "temperature": lead.temperature or "",
                "comments": [
                    {
                        "handle": c.creator_handle or "?",
                        "text": c.text or "",
                        "heat": (c.metrics or {}).get("heat"),
                        "captured_at": c.captured_at or "",
                        "source_url": c.source_url or "",
                    }
                    for c in package.comments
                ],
            }
        )
    return {
        "comment_packets": [
            {
                "packet_id": p.packet_id,
                "platform": p.platform,
                "handle": p.creator_handle,
                "text": p.text or "",
                "captured_at": p.captured_at or "",
                "source_url": p.source_url or "",
            }
            for p in comment_packets
        ],
        "comment_count": len(comment_packets),
        "heated_by_lead": heated,
        "empty_note": (
            "No comment packets in the store yet — YouTube/TikTok/Reddit "
            "comment adapters are proven in scratch, not yet wired into "
            "the sweep."
        ),
    }


# ---------------------------------------------------------------------------
# Trends
# ---------------------------------------------------------------------------


def trend_data(base: str) -> dict:
    """Velocity + cross-surface correlation, computed live.

    Entity roster = latest graph snapshot nodes; mention series from
    packets' published dates via ``s03_graph.mention_velocity``;
    ``now`` = the newest published timestamp in the corpus (the
    velocity module's own rule: score a backfill on its own timeline,
    never the wall clock). No spike in the window is reported as
    "no spike in this window", never as a made-up number.
    """
    _ensure_slice_paths()
    from s03_graph.mention_velocity import mention_series, rank_velocity

    packets = load_packets(base)
    snapshot = latest_graph_snapshot(base)
    roster = [
        n.get("node_id") or n.get("canonical_name", "")
        for n in (snapshot.get("nodes") or [])
        if isinstance(n, dict)
    ]
    series, coverage = mention_series(packets, roster)
    dated = []
    for p in packets:
        raw = (p.metrics or {}).get("published")
        dt = _parse_dt(raw) if isinstance(raw, str) else None
        if dt is not None:
            dated.append(dt)
    now = max(dated) if dated else None
    ranked = rank_velocity(series, now) if now is not None else []
    rows = [
        {
            "entity": v.entity,
            "verdict": v.verdict,
            "count_24h": v.count_24h,
            "count_7d": v.count_7d,
            "count_30d": v.count_30d,
            "total": v.total,
            "velocity_ratio": v.velocity_ratio,
            "robust_z": v.robust_z,
        }
        for v in ranked
    ]
    return {
        "rows": rows,
        "spiking": [r for r in rows if r["verdict"] == "spiking"],
        "rising": [r for r in rows if r["verdict"] == "rising"],
        "coverage": coverage,
        "snapshot_at": snapshot.get("at", ""),
        "graph_nodes": len(snapshot.get("nodes") or []),
        "graph_edges": len(snapshot.get("edges") or []),
        "now": now.isoformat(timespec="seconds") if now else "",
        "roster_size": len(roster),
    }


# ---------------------------------------------------------------------------
# Learning
# ---------------------------------------------------------------------------


def learning_data(base: str) -> dict:
    """Learning loop state: runs, last run, applied decisions, gap
    candidates, and the decisions store (absent file = 0 decisions)."""
    state = read_json(base, "learning_state")
    gaps = read_jsonl(base, "gap_candidates")
    decisions = read_jsonl(base, "decisions")
    return {
        "runs": state.get("runs", 0),
        "last_run_at": state.get("last_run_at", ""),
        "applied_decision_ids": state.get("applied_decision_ids") or [],
        "applied_count": len(state.get("applied_decision_ids") or []),
        "state_present": bool(state),
        "gap_candidates": [
            {
                "channel": g.get("channel", ""),
                "title": g.get("title", ""),
                "uploaded_at": g.get("uploaded_at", ""),
                "video_id": g.get("video_id", ""),
                "found_at": g.get("found_at", ""),
                "source": g.get("source", ""),
            }
            for g in gaps
        ],
        "gap_count": len(gaps),
        "decisions": decisions,
        "decision_count": len(decisions),
    }


# ---------------------------------------------------------------------------
# Text rendering for the tabs (one plain-text block per view)
# ---------------------------------------------------------------------------


def _header(title: str, summary: str) -> str:
    return f"{title}\n{'=' * len(title)}\n{summary}\n"


def format_surfaces(base: str) -> str:
    data = surface_summary(base)
    lines = [
        _header(
            "Surfaces",
            f"{data['live_surfaces']}/{data['surfaces']} surfaces live · "
            f"{data['total_packets']} packets in store",
        )
    ]
    for r in data["rows"]:
        latest = r["latest_captured_at"][:19] if r["latest_captured_at"] else "—"
        lines.append(
            f"{r['surface']:>10}  {r['status']:<20} packets={r['packets']:<4} "
            f"configured={r['configured_count']:<3} latest={latest}"
        )
        if r["configured"]:
            shown = ", ".join(r["configured"][:3])
            extra = f" (+{len(r['configured']) - 3} more)" if len(r["configured"]) > 3 else ""
            lines.append(f"{'':>10}  configured: {shown}{extra}")
        if r["kinds"]:
            breakdown = " ".join(f"{k}={v}" for k, v in r["kinds"].items())
            lines.append(f"{'':>10}  kinds: {breakdown}")
    lines.append("")
    lines.append("Status: packets present = live; configured but 0 packets = "
                 "\"no packets in store\".")
    return "\n".join(lines)


def format_leads(base: str) -> str:
    data = lead_data(base)
    lines = [
        _header(
            "Leads",
            f"{data['total']} leads · {data['admitted']} admitted · "
            f"{data['quarantined']} quarantined · {data['scored']} scored "
            f"(score > 0)",
        )
    ]
    if data["blocked_counts"]:
        lines.append("Blocked reasons:")
        for reason, count in sorted(
            data["blocked_counts"].items(), key=lambda kv: -kv[1]
        ):
            lines.append(f"  {count:>4}  {reason}")
        lines.append("")
    if not data["rows"]:
        lines.append("No leads in the store yet — leads appear here once the "
                     "gating pipeline has written leads.jsonl.")
        return "\n".join(lines)
    lines.append("Top leads by score (velocity shown as — : no per-lead view "
                 "data exists in the store, so no velocity is computed):")
    for r in data["rows"][:50]:
        lines.append(
            f"[{r['status']}] score={r['score']:<5} snr={r['signal_to_noise']:<5} "
            f"temp={r['temperature'] or '—':<9} receipts={r['receipts']} "
            f"primary={r['primary']} corroboration={r['corroboration']} "
            f"rumor={r['rumor']} velocity={r['velocity']}  {r['title'][:90]}"
        )
        if r["blocked_reason"]:
            lines.append(f"    blocked: {r['blocked_reason']}"
                         + (f" (gate: {r['verdict_gate']})" if r["verdict_gate"] else ""))
    if len(data["rows"]) > 50:
        lines.append(f"... and {len(data['rows']) - 50} more quarantined leads "
                     f"(all shown in score order in the data).")
    return "\n".join(lines)


def format_creators(base: str, now=None) -> str:
    data = creator_data(base, now=now)
    lines = [
        _header(
            "Creators",
            f"{data['total']} histories ({data['creators']} creators, "
            f"{data['outlets']} outlets) · {len(data['rising'])} rising · "
            f"roster median recent={data['roster'].get('median_recent')} "
            f"mad={data['roster'].get('mad_recent')}",
        )
    ]
    lines.append(data["note"])
    lines.append("")
    if data["rising"]:
        lines.append("Rising (probation candidates):")
        for c in data["rising"]:
            lines.append(f"  {c['handle']}  z={c['velocity']}  {c['evidence']}")
        lines.append("")
    if not data["rows"]:
        lines.append("No creator histories — no packets in the store yet.")
        return "\n".join(lines)
    for r in data["rows"]:
        flag = " RISING" if r["rising"] else (" BURST" if r["burst"] else "")
        lines.append(
            f"{r['display_handle'][:40]:<42} [{r['creator_kind']}] "
            f"packets={r['packet_count']:<4} dated={r['dated_count']:<4} "
            f"span={r['span_days']}d recent(7d)={r['recent_count']} "
            f"baseline={r['baseline_status']} probation={r['probation_state']}"
            f"{flag}"
        )
        lines.append(
            f"{'':<42} platforms={','.join(r['platforms'])} "
            f"first={r['first_published_at'][:10] or '—'} "
            f"last={r['last_published_at'][:10] or '—'} "
            f"own_z={r['own_baseline_z']} roster_z={r['roster_baseline_z']}"
        )
    return "\n".join(lines)


def format_comments(base: str) -> str:
    data = comment_data(base)
    lines = [
        _header(
            "Comments",
            f"{data['comment_count']} kind=\"comment\" packets in store · "
            f"{len(data['heated_by_lead'])} leads with heated comments",
        )
    ]
    if data["comment_count"] == 0:
        lines.append(data["empty_note"])
        lines.append("")
    for p in data["comment_packets"]:
        lines.append(f"[{p['platform']}] @{p['handle']} {p['captured_at'][:16]}: "
                     f"{p['text'][:160]}")
    if data["comment_packets"]:
        lines.append("")
    if data["heated_by_lead"]:
        lines.append("Heated comments per story (top comment threads, "
                     "temperature from the lead):")
        for lead in data["heated_by_lead"]:
            lines.append(f"\n— {lead['title'][:100]} "
                         f"[temperature: {lead['temperature'] or '—'}]")
            for c in lead["comments"]:
                heat = f" heat={c['heat']}" if c["heat"] is not None else ""
                lines.append(f"  @{c['handle']}{heat}: {c['text'][:200]}")
    else:
        lines.append("No heated comments captured for any lead yet.")
    return "\n".join(lines)


def format_trends(base: str) -> str:
    data = trend_data(base)
    cov = data["coverage"]
    lines = [
        _header(
            "Trends",
            f"graph snapshot {data['snapshot_at'][:19] or '—'} · "
            f"{data['graph_nodes']} nodes · {data['graph_edges']} edges · "
            f"roster {data['roster_size']} entities · "
            f"{cov.get('dated_packets', 0)}/{cov.get('packets', 0)} packets "
            f"dated (as of newest published {data['now'][:10] or '—'})",
        )
    ]
    if data["spiking"]:
        lines.append("Spikes in this window:")
        for r in data["spiking"]:
            lines.append(_trend_line(r))
    elif data["rising"]:
        lines.append("No spike in this window — rising entities:")
        for r in data["rising"]:
            lines.append(_trend_line(r))
    else:
        lines.append("No spike in this window.")
    lines.append("")
    lines.append("All entities by velocity (7d recent vs 90d baseline):")
    if not data["rows"]:
        lines.append("(no entity mentions with parseable published dates)")
    for r in data["rows"][:40]:
        lines.append(_trend_line(r))
    return "\n".join(lines)


def _trend_line(r: dict) -> str:
    ratio = f"{r['velocity_ratio']:.2f}x" if r["velocity_ratio"] is not None else "—"
    z = f"{r['robust_z']:.2f}" if r["robust_z"] is not None else "—"
    return (
        f"  {r['entity'][:40]:<42} {r['verdict']:<11} 24h={r['count_24h']:<3} "
        f"7d={r['count_7d']:<3} 30d={r['count_30d']:<3} total={r['total']:<3} "
        f"ratio={ratio} z={z}"
    )


def format_learning(base: str) -> str:
    data = learning_data(base)
    lines = [
        _header(
            "Learning",
            f"{data['runs']} learning runs · last run "
            f"{data['last_run_at'][:19] or '—'} · "
            f"{data['applied_count']} decisions applied · "
            f"{data['gap_count']} gap candidates · "
            f"{data['decision_count']} triage decisions recorded",
        )
    ]
    if not data["state_present"]:
        lines.append("No learning_state.json in this data dir — the learning "
                     "loop has not run here yet.")
        lines.append("")
    if data["applied_decision_ids"]:
        lines.append("Applied decision ids:")
        for did in data["applied_decision_ids"]:
            lines.append(f"  {did}")
        lines.append("")
    else:
        lines.append("Applied decisions: none yet (0 decisions recorded — "
                     "no decisions.jsonl in this data dir).")
        lines.append("")
    if data["gap_candidates"]:
        lines.append("Gap candidates (stories the competitor covered that "
                     "we missed):")
        for g in data["gap_candidates"]:
            lines.append(
                f"  [{g['channel']}] {g['title'][:100]} "
                f"(uploaded {g['uploaded_at'][:10] or '—'}, "
                f"found {g['found_at'][:10] or '—'})"
            )
    else:
        lines.append("Gap candidates: none recorded yet.")
    return "\n".join(lines)
