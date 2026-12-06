"""Headless view tracking + objective-outcome learning (Blocker 1).

The tkinter bottleneck, killed: s10 Learning used to move weights only
when a human clicked Cover / Watch / Kill (plus the race/performance
steps, which themselves waited on recorded outcomes). This module makes
the loop 100% headless and self-driving — tkinter is never imported here
and no stage below waits for a human decision.

Two halves, deliberately split:

1. ``run_view_tracking_stage`` — the NETWORK half. Re-checks the view
   counts of tracked videos (Mittified's own clips + Khabri 2.0 /
   Soomro Says clips, from ``packets.jsonl``) via the existing yt-dlp
   adapter (``performance.fetch_video_views``: public metadata, no
   login, no cookies, no paid API) and appends one row per observation
   to ``view_series.jsonl`` — the time series 48h/7d performance needs.
   It lives OUTSIDE ``sweep.py``'s main loop on purpose: sweep budgets
   belong to another worker, so this runs as its own stage-boundary
   step (after a sweep / before learning) with its own bounded fetch
   budget. A bot-check / network failure is recorded as fetch-failed
   and the video is backed off — never scored as a flop, never retried
   into a flag.
2. ``apply_objective_learning`` — the PURE half (no network). Reads the
   stored series + leads and folds OBJECTIVE outcomes into
   ``weights.json``:
   - competitor / own breakouts: a tracked video at >= 1.5x its
     channel's median views (the race.py breakout trigger);
   - race-breakout wins: a race win (lead_minutes > 0) whose own video
     also broke out vs the competitor's baseline;
   - cross-surface convergence: a lead whose receipts span 2+
     platforms (``Lead.platforms``) — the story objectively turned out
     real on more than one surface.
   Human triage decisions stay optional UI actions: if one exists,
   ``run_learning_stage`` still folds it (task 93) — but learning
   never WAITS for one. Every outcome is applied once (breakouts are
   deduped in ``breakouts.jsonl``, convergence in
   ``learning_state.json``), so re-runs never compound.
"""

from __future__ import annotations

import json
import os
import re
import time

from mittified_monitor.core.models import Lead, from_dict, utcnow
from mittified_monitor.core.store import JsonlStore

from .learning import Weights, _clamp, lead_features
from .performance import fetch_video_views
from .race import (
    BREAKOUT_MULTIPLIER,
    COMPETITOR_HANDLES,
    MITTIFIED_HANDLES,
    _shared_topic,
    _story_tokens,
)

#: Append-only stores (inside the data dir).
VIEW_SERIES_STORE = "view_series"
BREAKOUTS_STORE = "breakouts"

#: Stage state: last check / last failure per video, so selection is
#: least-recently-checked-first and a bot-checked video is backed off
#: instead of hammered. Lives beside weights.json.
VIEW_TRACKING_STATE_FILENAME = "view_tracking_state.json"

#: Bounded fetch budget per stage run (sweep budgets belong to s02;
#: this stage never eats them). Oldest-checked first, so a small cap
#: still rotates through the whole watchlist over successive runs.
MAX_FETCH_PER_RUN = 40

#: Minimum seconds between two fetches to the same host (contract:
#: pacing >= 2s per host).
MIN_FETCH_INTERVAL_S = 2.0

#: A fetch failure (bot-check / network) backs the video off this long.
FETCH_BACKOFF_HOURS = 24.0

#: A channel baseline needs this many tracked videos with a recorded
#: view count, else no breakout can be called for that channel.
MIN_BASELINE_SAMPLES = 5

#: Multiplicative factors for objective outcomes (same scale as a
#: Cover decision: 1.10 — a breakout is at least as informative).
#: Convergence is Watch-scale (1.02): it fires once per converged
#: lead, and leads share platform features — a Cover-scale factor
#: would compound 14 converged leads into the 3.0 clamp in one run.
BREAKOUT_FACTOR = 1.10
RACE_BREAKOUT_FACTOR = 1.10
CONVERGENCE_FACTOR = 1.02

#: Features boosted when a breakout cannot be attributed to any lead
#: (the story never became a lead): the surface that carried it.
#: No creator feature — boosting a competitor's handle would teach the
#: filter to favour the competitor, not the story.
UNATTRIBUTED_BREAKOUT_FEATURES = ("platform:youtube",)


def _video_id_from_url(url: str) -> str:
    match = re.search(r"[?&]v=([A-Za-z0-9_-]{6,})", url or "")
    if match:
        return match.group(1)
    match = re.search(r"/shorts/([A-Za-z0-9_-]{6,})", url or "")
    if match:
        return match.group(1)
    return ""


def _handle_key(handle: str) -> str:
    return (handle or "").strip().lower().lstrip("@")


def _is_tracked_handle(handle: str) -> bool:
    key = _handle_key(handle)
    return key in MITTIFIED_HANDLES or key in COMPETITOR_HANDLES


def _first_seen_at(row: dict) -> str:
    metrics = row.get("metrics") or {}
    return str(metrics.get("published") or metrics.get("posted_at")
               or row.get("captured_at") or "")


def _parse_ts(value: str):
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _age_hours(first_seen_at: str, fetched_at: str) -> float | None:
    start = _parse_ts(first_seen_at)
    end = _parse_ts(fetched_at)
    if start is None or end is None:
        return None
    return round((end - start).total_seconds() / 3600.0, 2)


# --- Watchlist ---------------------------------------------------------------

def build_watchlist(base: str) -> list[dict]:
    """Tracked videos from RECORDED packets (no network, no invention).

    YouTube clip/post/reel packets from Mittified's own handles and the
    competitor handles in ``race.py``. One entry per video_id (first
    packet wins); entries carry the video's first-seen timestamp so the
    series can express age (48h / 7d) without a second lookup.
    """
    seen: dict[str, dict] = {}
    for row in JsonlStore("packets", base=base).read_all():
        if not isinstance(row, dict):
            continue
        if str(row.get("platform", "")).strip().lower() != "youtube":
            continue
        if str(row.get("kind", "")) not in ("clip", "post", "reel"):
            continue
        if not _is_tracked_handle(str(row.get("creator_handle", ""))):
            continue
        video_id = _video_id_from_url(str(row.get("source_url", "")))
        if not video_id or video_id in seen:
            continue
        seen[video_id] = {
            "video_id": video_id,
            "source_url": str(row.get("source_url", "")),
            "creator_handle": str(row.get("creator_handle", "")),
            "platform": "youtube",
            "first_seen_at": _first_seen_at(row),
            "packet_id": str(row.get("packet_id", "")),
        }
    return sorted(seen.values(), key=lambda e: e["first_seen_at"])


# --- Stage state ---------------------------------------------------------------

def _state_path(base: str) -> str:
    return os.path.join(base, VIEW_TRACKING_STATE_FILENAME)


def _read_state(base: str) -> dict:
    path = _state_path(base)
    if not os.path.exists(path):
        return {"last_checked": {}, "last_failed": {}, "runs": 0}
    try:
        with open(path, encoding="utf-8") as f:
            payload = json.load(f)
    except (json.JSONDecodeError, OSError, ValueError):
        return {"last_checked": {}, "last_failed": {}, "runs": 0}
    if not isinstance(payload, dict):
        return {"last_checked": {}, "last_failed": {}, "runs": 0}
    return {
        "last_checked": payload.get("last_checked", {})
        if isinstance(payload.get("last_checked", {}), dict) else {},
        "last_failed": payload.get("last_failed", {})
        if isinstance(payload.get("last_failed", {}), dict) else {},
        "runs": payload.get("runs", 0)
        if isinstance(payload.get("runs", 0), int) else 0,
    }


def _write_state(base: str, state: dict) -> None:
    os.makedirs(base, exist_ok=True)
    with open(_state_path(base), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2, sort_keys=True)


def _select_due(watchlist: list[dict], state: dict, max_fetch: int,
                now: str) -> list[dict]:
    """Videos to re-check this run: never-checked first, then least
    recently checked; a video that failed within the backoff window is
    skipped, never hammered. ``max_fetch <= 0`` selects nothing (the
    stage still syncs covered performance from the stored series)."""
    if max_fetch <= 0:
        return []
    now_dt = _parse_ts(now)
    last_checked = state.get("last_checked", {})
    last_failed = state.get("last_failed", {})

    def _sort_key(entry: dict):
        checked = last_checked.get(entry["video_id"], "")
        return (0, "") if not checked else (1, checked)

    due = []
    for entry in sorted(watchlist, key=_sort_key):
        failed_at = _parse_ts(last_failed.get(entry["video_id"], ""))
        if failed_at is not None and now_dt is not None:
            if (now_dt - failed_at).total_seconds() / 3600.0 < FETCH_BACKOFF_HOURS:
                continue
        due.append(entry)
        if len(due) >= max_fetch:
            break
    return due


# --- Time series ---------------------------------------------------------------

def latest_series(base: str) -> dict[str, dict]:
    """Latest view observation per video_id (append-only store)."""
    latest: dict[str, dict] = {}
    for row in JsonlStore(VIEW_SERIES_STORE, base=base).read_all():
        if isinstance(row, dict) and row.get("video_id"):
            latest[str(row["video_id"])] = row
    return latest


def channel_baselines(base: str,
                      min_samples: int = MIN_BASELINE_SAMPLES) -> dict[str, float]:
    """Median latest-views per channel (handle, lowercased).

    A channel with fewer than ``min_samples`` tracked videos with a
    recorded count has NO baseline — a breakout cannot be called from
    one or two videos. Uses the median, so one viral video cannot drag
    its own baseline up.
    """
    from .recalibration import median

    per_channel: dict[str, list[float]] = {}
    latest = latest_series(base)
    watchlist = {e["video_id"]: e for e in build_watchlist(base)}
    for video_id, row in latest.items():
        entry = watchlist.get(video_id)
        if entry is None:
            continue
        views = row.get("views")
        if views is None:
            continue
        per_channel.setdefault(_handle_key(entry["creator_handle"]),
                               []).append(float(views))
    return {handle: median(views)
            for handle, views in per_channel.items()
            if len(views) >= min_samples}


def detect_breakouts(base: str,
                     multiplier: float = BREAKOUT_MULTIPLIER) -> list[dict]:
    """Videos whose latest views are >= ``multiplier`` x their channel
    baseline. Returns breakout dicts (video_id, creator_handle, views,
    baseline, ratio, detected_at); the caller decides what to apply —
    detection itself never touches the weights."""
    baselines = channel_baselines(base)
    latest = latest_series(base)
    watchlist = {e["video_id"]: e for e in build_watchlist(base)}
    out = []
    for video_id, row in latest.items():
        entry = watchlist.get(video_id)
        if entry is None:
            continue
        baseline = baselines.get(_handle_key(entry["creator_handle"]))
        if baseline is None or baseline <= 0:
            continue
        views = row.get("views")
        if views is None:
            continue
        ratio = float(views) / baseline
        if ratio >= multiplier:
            out.append({
                "video_id": video_id,
                "creator_handle": entry["creator_handle"],
                "platform": "youtube",
                "views": int(views),
                "baseline": baseline,
                "ratio": round(ratio, 3),
                "first_seen_at": entry["first_seen_at"],
                "detected_at": utcnow(),
            })
    return sorted(out, key=lambda b: -b["ratio"])


# --- Network half: the stage-boundary re-check ---------------------------------

def _sync_covered_performance(base: str) -> dict:
    """Bridge the series into the 48h/7d performance path (task 94).

    For each covered video (``covered_videos.jsonl``), the latest
    series observation at age >= 48h becomes the 48h row and at age
    >= 7d the 7d row in ``performance.jsonl`` — the store
    ``apply_recorded_performance`` already consumes. A row is synced
    once per observation (a later observation overwrites by
    latest-row-wins); nothing is invented for videos with no series
    observation. Returns counts only.
    """
    from .performance import COVERED_VIDEOS_STORE, PERFORMANCE_STORE

    latest = latest_series(base)
    store = JsonlStore(PERFORMANCE_STORE, base=base)
    existing = {}
    for row in store.read_all():
        if isinstance(row, dict) and row.get("video_id"):
            existing[str(row["video_id"])] = row
    synced_48h = synced_7d = 0
    for row in JsonlStore(COVERED_VIDEOS_STORE, base=base).read_all():
        if not isinstance(row, dict) or not row.get("video_id"):
            continue
        video_id = str(row["video_id"])
        obs = latest.get(video_id)
        if obs is None:
            continue
        age = _age_hours(str(row.get("covered_at", "")), str(obs.get("fetched_at", "")))
        if age is None:
            continue
        prev = dict(existing.get(video_id, {}))
        baseline = float(row.get("baseline_median_views", 0) or 0)
        if baseline <= 0:
            continue
        changed = False
        merged = dict(prev)
        merged.update({
            "video_id": video_id,
            "lead_id": str(row.get("lead_id", "")),
            "creator_handle": str(row.get("creator_handle", "")),
            "platform": str(row.get("platform", "")),
            "baseline_median_views": baseline,
            "recorded_at": utcnow(),
            "fetched_age_days": round(age / 24.0, 2),
            "tls_verified": obs.get("tls_verified", True),
        })
        if age >= 168.0 and prev.get("views_7d") is None:
            merged["views_7d"] = int(obs["views"])
            synced_7d += 1
            changed = True
        elif 48.0 <= age < 168.0 and prev.get("views_48h") is None:
            merged["views_48h"] = int(obs["views"])
            synced_48h += 1
            changed = True
        if changed:
            merged["applied"] = False
            store.append(merged)
            existing[video_id] = merged
    return {"synced_48h": synced_48h, "synced_7d": synced_7d}


def run_view_tracking_stage(base: str, fetch_fn=None,
                            max_fetch: int = MAX_FETCH_PER_RUN,
                            now: str | None = None,
                            pace_s: float = MIN_FETCH_INTERVAL_S) -> dict:
    """Re-check tracked videos' view counts and store the time series.

    Stage-boundary entry point: called AFTER a sweep (or before the
    learning stage), never inside ``sweep.py``'s main loop. Bounded by
    ``max_fetch`` and paced at >= 2s per fetch; a fetch failure is
    reported with its reason and the video is backed off for 24h —
    never recorded as a view count, never a flop. Also syncs covered
    videos' 48h/7d observations into ``performance.jsonl`` so the
    existing performance step can fold them. Returns the full count
    dict; raises nothing (a stage that dies on one video kills the
    whole run, so per-video failures are contained).
    """
    fetch_fn = fetch_fn or fetch_video_views
    moment = now or utcnow()
    state = _read_state(base)
    watchlist = build_watchlist(base)
    due = _select_due(watchlist, state, max_fetch, moment)
    store = JsonlStore(VIEW_SERIES_STORE, base=base)
    fetched = 0
    fetch_failed: list[str] = []
    last_fetch_at = None
    for entry in due:
        if pace_s > 0 and last_fetch_at is not None:
            waited = time.monotonic() - last_fetch_at
            if waited < pace_s:
                time.sleep(pace_s - waited)
        last_fetch_at = time.monotonic()
        try:
            info = fetch_fn(entry["source_url"])
        except Exception as exc:  # noqa: BLE001 — contained, reported
            state["last_failed"][entry["video_id"]] = moment
            fetch_failed.append(f"{entry['video_id']}: {exc}")
            continue
        views = info.get("view_count")
        if views is None:
            state["last_failed"][entry["video_id"]] = moment
            fetch_failed.append(f"{entry['video_id']}: no view_count returned")
            continue
        fetched_at = utcnow()
        store.append({
            "video_id": entry["video_id"],
            "creator_handle": entry["creator_handle"],
            "platform": entry["platform"],
            "source_url": entry["source_url"],
            "views": int(views),
            "fetched_at": fetched_at,
            "age_hours": _age_hours(entry["first_seen_at"], fetched_at),
            "tls_verified": info.get("tls_verified", True),
        })
        state["last_checked"][entry["video_id"]] = fetched_at
        state["last_failed"].pop(entry["video_id"], None)
        fetched += 1
    state["runs"] = int(state.get("runs", 0)) + 1
    _write_state(base, state)
    synced = _sync_covered_performance(base)
    return {
        "run_at": moment,
        "base": base,
        "watchlist_size": len(watchlist),
        "due": len(due),
        "fetched": fetched,
        "fetch_failed": fetch_failed,
        "series_rows": len(JsonlStore(VIEW_SERIES_STORE, base=base).read_all()),
        "synced_48h": synced["synced_48h"],
        "synced_7d": synced["synced_7d"],
    }


# --- Pure half: objective outcomes -> weights -----------------------------------

def _latest_leads(base: str) -> dict[str, Lead]:
    out: dict[str, Lead] = {}
    for record in JsonlStore("leads", base=base).read_all():
        if not isinstance(record, dict):
            continue
        try:
            lead = from_dict(Lead, record)
        except TypeError:
            continue
        if lead.lead_id:
            out[lead.lead_id] = lead
    return out


def _packet_to_lead(base: str) -> dict[str, str]:
    """packet_id -> lead_id via clusters.jsonl (recorded, never guessed)."""
    mapping: dict[str, str] = {}
    for row in JsonlStore("clusters", base=base).read_all():
        if not isinstance(row, dict):
            continue
        lead_id = str(row.get("lead_id", ""))
        if not lead_id:
            continue
        for packet_id in row.get("packet_ids", []) or []:
            mapping.setdefault(str(packet_id), lead_id)
    return mapping


def _match_lead_for_video(base: str, video_id: str, source_url: str,
                          leads: dict[str, Lead]) -> Lead | None:
    """The lead a breakout video belongs to, by recorded linkage only.

    1. packet -> cluster -> lead (the packet that carried the video);
    2. the lead's earliest receipt URL is this video's URL;
    3. shared story tokens between the video title and the lead title.
    Returns None when nothing recorded ties the video to a lead — the
    caller then boosts only the platform feature, never a guessed lead.
    """
    watchlist = {e["video_id"]: e for e in build_watchlist(base)}
    entry = watchlist.get(video_id)
    if entry is not None:
        lead_id = _packet_to_lead(base).get(entry["packet_id"])
        if lead_id and lead_id in leads:
            return leads[lead_id]
    for lead in leads.values():
        receipt = str(lead.earliest_receipt_url or "")
        # Compare by video id, not raw URL: the same video is stored as
        # /watch?v=... in one place and /shorts/... in another.
        if receipt == source_url or (
                receipt and _video_id_from_url(receipt) == video_id):
            return lead
    if entry is not None:
        packet_text = ""
        for row in JsonlStore("packets", base=base).read_all():
            if isinstance(row, dict) and str(row.get("packet_id", "")) == entry["packet_id"]:
                packet_text = str(row.get("text", ""))
                break
        tokens = _story_tokens(packet_text)
        if tokens:
            for lead in leads.values():
                if _shared_topic(tokens, _story_tokens(lead.title or "")):
                    return lead
    return None


def _apply_features(weights: Weights, features, factor: float) -> dict:
    """Boost a feature list by ``factor`` (clamped), persist, return changes."""
    changes = {}
    for feature in features:
        old = weights.get(feature)
        new = _clamp(old * factor)
        weights.features[feature] = new
        changes[feature] = (old, new)
    if changes:
        weights.save()
    return changes


def _known_breakouts(base: str) -> set[str]:
    return {str(r.get("video_id", "")) for r in
            JsonlStore(BREAKOUTS_STORE, base=base).read_all()
            if isinstance(r, dict) and r.get("video_id")}


def _known_race_breakouts(base: str) -> set[str]:
    return {str(r.get("story_id", "")) for r in
            JsonlStore(BREAKOUTS_STORE, base=base).read_all()
            if isinstance(r, dict) and r.get("kind") == "race-breakout"
            and r.get("story_id")}


def _our_video_id_for_race(base: str, story_id: str) -> str:
    """Video id embedded in a race story_id (``race-<vid>-<competitor>``).

    The competitor suffix is matched as a whole (``-khabri-2.0`` /
    ``-soomro-says``) because splitting on "-" is ambiguous — the
    competitor slug itself contains dashes. Shorts fall back to the
    packet id in ``race.build_race_records``, so a ``rss-...`` middle
    part is resolved through packets.jsonl. Returns "" when
    unresolvable — the race-breakout is skipped, never guessed.
    """
    rest = str(story_id or "")
    if not rest.startswith("race-"):
        return ""
    rest = rest[len("race-"):]
    candidate = ""
    for suffix in ("khabri-2.0", "soomro-says"):
        if rest.endswith("-" + suffix):
            candidate = rest[: -len(suffix) - 1]
            break
    if not candidate:
        return ""
    if not candidate.startswith("rss-"):
        return candidate
    for row in JsonlStore("packets", base=base).read_all():
        if isinstance(row, dict) and str(row.get("packet_id", "")) == candidate:
            return _video_id_from_url(str(row.get("source_url", "")))
    return ""


def apply_objective_learning(base: str, weights: Weights | None = None) -> dict:
    """Fold stored objective outcomes into the weights. NO network.

    Called by ``run_learning_stage`` on every headless run, so weights
    move on real outcomes even when no human ever opens the triage UI:
    breakouts from the stored view series, race-breakout wins (a win
    whose own video also broke out), and cross-surface convergence.
    Human decisions are NOT read here — they are one more optional
    signal in ``run_learning_stage``, never a requirement for this step.
    """
    weights = weights or Weights(path=os.path.join(base, "weights.json"))
    leads = _latest_leads(base)
    breakout_store = JsonlStore(BREAKOUTS_STORE, base=base)
    known = _known_breakouts(base)
    known_race = _known_race_breakouts(base)

    # --- 1. Breakouts ------------------------------------------------------
    breakouts = detect_breakouts(base)
    breakouts_found = len(breakouts)
    breakouts_applied = 0
    breakout_changes: dict[str, dict] = {}
    for breakout in breakouts:
        if breakout["video_id"] in known:
            continue
        watchlist = {e["video_id"]: e for e in build_watchlist(base)}
        entry = watchlist.get(breakout["video_id"])
        lead = _match_lead_for_video(
            base, breakout["video_id"],
            entry["source_url"] if entry is not None else
            f"https://www.youtube.com/watch?v={breakout['video_id']}",
            leads)
        if lead is not None:
            features = lead_features(lead)
            attributed_to = lead.lead_id
        else:
            features = list(UNATTRIBUTED_BREAKOUT_FEATURES)
            attributed_to = ""
        changes = _apply_features(weights, features, BREAKOUT_FACTOR)
        breakout_store.append({
            "video_id": breakout["video_id"],
            "kind": "breakout",
            "creator_handle": breakout["creator_handle"],
            "platform": breakout["platform"],
            "views": breakout["views"],
            "baseline": breakout["baseline"],
            "ratio": breakout["ratio"],
            "lead_id": attributed_to,
            "applied_at": utcnow(),
            "weight_changes": {k: list(v) for k, v in changes.items()},
        })
        known.add(breakout["video_id"])
        breakouts_applied += 1
        breakout_changes[breakout["video_id"]] = changes

    # --- 2. Race-breakout wins ---------------------------------------------
    # A race win (lead_minutes > 0, recorded by run_learning_stage)
    # whose own video ALSO broke out vs the competitor's baseline is a
    # breakout win: the first surface gets the extra boost, once per
    # story. Losses and unresolvable videos are skipped, never boosted.
    from .race import RaceRecord, win_loss as _win_loss

    baselines = channel_baselines(base)
    latest = latest_series(base)
    race_breakouts_applied = 0
    race_changes: dict[str, dict] = {}
    for row in JsonlStore("races", base=base).read_all():
        if not isinstance(row, dict):
            continue
        story_id = str(row.get("story_id", ""))
        if not story_id or story_id in known_race:
            continue
        rec = RaceRecord(
            story_id=story_id,
            competitor=str(row.get("competitor", "")),
            competitor_upload_ts=str(row.get("competitor_upload_ts", "")),
            mittified_upload_ts=str(row.get("mittified_upload_ts", "")),
        )
        if _win_loss(rec) != "win":
            continue
        our_video = _our_video_id_for_race(base, story_id)
        obs = latest.get(our_video) if our_video else None
        if obs is None or obs.get("views") is None:
            continue
        baseline = baselines.get(
            _handle_key(str(row.get("competitor", ""))))
        if baseline is None or baseline <= 0:
            continue
        ratio = float(obs["views"]) / baseline
        if ratio < BREAKOUT_MULTIPLIER:
            continue
        first_surface = str(row.get("first_surface", ""))
        if not first_surface:
            continue
        changes = _apply_features(
            weights, [f"platform:{first_surface.strip().lower()}"],
            RACE_BREAKOUT_FACTOR)
        breakout_store.append({
            "video_id": our_video,
            "story_id": story_id,
            "kind": "race-breakout",
            "competitor": str(row.get("competitor", "")),
            "views": int(obs["views"]),
            "baseline": baseline,
            "ratio": round(ratio, 3),
            "lead_minutes": row.get("lead_minutes"),
            "applied_at": utcnow(),
            "weight_changes": {k: list(v) for k, v in changes.items()},
        })
        known_race.add(story_id)
        race_breakouts_applied += 1
        race_changes[story_id] = changes

    # --- 3. Cross-surface convergence --------------------------------------
    # A lead whose receipts span 2+ platforms objectively turned out
    # real on more than one surface. Boost its features once per lead
    # (ledgered in learning_state.json so re-runs never compound).
    from .learning import (_read_learning_state, _write_learning_state)

    state = _read_learning_state(base)
    applied_conv = set(state.get("applied_convergence_lead_ids", []))
    convergence_applied = 0
    convergence_changes: dict[str, dict] = {}
    for lead in leads.values():
        platforms = {(p or "").strip().lower()
                     for p in (lead.platforms or []) if (p or "").strip()}
        if len(platforms) < 2:
            continue
        if lead.lead_id in applied_conv:
            continue
        changes = _apply_features(weights, lead_features(lead),
                                  CONVERGENCE_FACTOR)
        applied_conv.add(lead.lead_id)
        convergence_applied += 1
        convergence_changes[lead.lead_id] = changes
    if convergence_applied:
        state["applied_convergence_lead_ids"] = sorted(applied_conv)
        _write_learning_state(base, state)

    return {
        "breakouts_found": breakouts_found,
        "breakouts_applied": breakouts_applied,
        "breakout_changes": breakout_changes,
        "race_breakouts_applied": race_breakouts_applied,
        "race_breakout_changes": race_changes,
        "convergence_found": sum(
            1 for lead in leads.values()
            if len({(p or '').strip().lower() for p in (lead.platforms or [])
                    if (p or '').strip()}) >= 2),
        "convergence_applied": convergence_applied,
        "convergence_changes": convergence_changes,
        "weights_features": len(weights.features),
    }
