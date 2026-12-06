"""Task 94 — Performance feedback.

Every covered Mittified video's 48-hour and 7-day view counts feed back
into the source weights, so platforms and creators tied to flops drop
automatically. View counts arrive from the public-surface collectors
(s01); this module only consumes recorded numbers — no network calls.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass

from mittified_monitor.core.models import utcnow
from mittified_monitor.core.store import JsonlStore

from .learning import Weights

FLOP_FACTOR = 0.85   # flop: drop the tied platform/creator weights
HIT_FACTOR = 1.05    # hit: small lift, never a runaway
EARLY_FLOP_RATIO = 0.5  # 48h views below half the channel median

#: Hours after cover at which a fetched count counts as the 48h / 7d
#: observation. A count fetched before 48h is too early to judge and
#: is not recorded as either; a count fetched at/after 7d is the 7d
#: observation (its record carries ``fetched_age_days`` so a late
#: first fetch is auditable, never silently relabelled as day-7).
HOURS_48 = 48.0
HOURS_7D = 168.0

#: Stores (inside the data dir, append-only JSONL).
COVERED_VIDEOS_STORE = "covered_videos"
PERFORMANCE_STORE = "performance"


def fetch_video_views(url: str, timeout: int = 90) -> dict:
    """Fetch one public video's current view count via yt-dlp.

    No login, no cookies, no session — plain public metadata
    (``yt-dlp --dump-json --no-download``). Returns
    ``{"view_count": int, "title": str, "tls_verified": bool}``.
    TLS is verified on the first attempt; if the sandbox / a corporate
    egress proxy presents a self-signed certificate chain, yt-dlp
    fails with CERTIFICATE_VERIFY_FAILED and this retries once with
    ``--no-check-certificate``, recording ``tls_verified: False`` so
    the provenance of that count is visible in the performance record
    instead of silently weakening TLS. Raises RuntimeError when
    yt-dlp is missing or both attempts fail (the stage reports the
    video as fetch-failed, never as a flop).
    """
    import json
    import shutil
    import subprocess
    import sys

    yt_dlp = shutil.which("yt-dlp")
    base_cmd = ([yt_dlp] if yt_dlp else
                [sys.executable, "-m", "yt_dlp"])
    if yt_dlp is None:
        try:
            import yt_dlp as _yt  # noqa: F401 — proves the module exists
        except ImportError:
            raise RuntimeError(
                "yt-dlp is not installed (pip install -r requirements.txt)")
    args = ["--dump-json", "--no-download", "--no-playlist",
            "--no-warnings", url]
    for attempt, extra in enumerate(([], ["--no-check-certificate"])):
        try:
            proc = subprocess.run(
                base_cmd + extra + args, capture_output=True, text=True,
                timeout=timeout)
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(f"yt-dlp failed to run: {exc}") from exc
        if proc.returncode == 0 and (proc.stdout or "").strip():
            try:
                info = json.loads(proc.stdout.strip().splitlines()[0])
            except (ValueError, IndexError) as exc:
                raise RuntimeError(
                    f"yt-dlp returned unparsable output for {url}") from exc
            views = info.get("view_count")
            if views is None:
                raise RuntimeError(
                    f"yt-dlp returned no view_count for {url}")
            return {"view_count": int(views),
                    "title": str(info.get("title", "")),
                    "tls_verified": attempt == 0}
        stderr = proc.stderr or ""
        if "CERTIFICATE_VERIFY_FAILED" not in stderr and attempt == 0:
            raise RuntimeError(
                f"yt-dlp failed for {url}: {stderr.strip()[:300]}")
        if attempt == 1:
            raise RuntimeError(
                f"yt-dlp failed for {url}: {stderr.strip()[:300]}")
    raise RuntimeError(f"yt-dlp failed for {url}: unknown error")


def _parse_ts(value: str):
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _latest_performance(base: str) -> dict[str, dict]:
    """Latest performance row per video_id (append-only store)."""
    latest: dict[str, dict] = {}
    for row in JsonlStore(PERFORMANCE_STORE, base=base).read_all():
        if isinstance(row, dict) and row.get("video_id"):
            latest[str(row["video_id"])] = row
    return latest


def _to_performance(row: dict) -> VideoPerformance:
    return VideoPerformance(
        video_id=str(row.get("video_id", "")),
        lead_id=str(row.get("lead_id", "")),
        creator_handle=str(row.get("creator_handle", "")),
        platform=str(row.get("platform", "")),
        views_48h=row.get("views_48h"),
        views_7d=row.get("views_7d"),
        baseline_median_views=float(row.get("baseline_median_views", 0) or 0),
        recorded_at=str(row.get("recorded_at", "")),
    )


def run_performance_stage(base: str, fetch_fn=None, now: str | None = None) -> dict:
    """Re-fetch 48h/7d view counts for covered videos (task 94) and
    recalibrate after the outcomes land (task 98).

    Inputs: ``covered_videos.jsonl`` rows — one per Mittified video
    Zubair covered (``video_id, lead_id, creator_handle, platform,
    source_url, covered_at, baseline_median_views``). For each video
    old enough to judge, the current public view count is fetched
    (yt-dlp, no login) and recorded as the 48h observation (age
    48h–7d) or the 7d observation (age >= 7d); the outcome is folded
    into the weights via ``apply_performance`` (a flop drops the
    platform + creator weights x0.85). Videos too young, without a
    baseline, or whose fetch fails are SKIPPED with a named reason —
    never scored as flops. A video is applied once per observation
    (latest-row-wins per video_id), so re-runs never double-count.
    Finally the velocity threshold is recalibrated from all recorded
    7d outcomes (task 98). Returns the full count dict.
    """
    from datetime import datetime, timezone

    from .recalibration import recalibrate_and_save

    fetch_fn = fetch_fn or fetch_video_views
    moment = _parse_ts(now) if now else datetime.now(timezone.utc)
    if moment is None:
        moment = datetime.now(timezone.utc)
    weights = Weights(path=os.path.join(base, "weights.json"))
    store = JsonlStore(PERFORMANCE_STORE, base=base)
    latest = _latest_performance(base)
    covered = JsonlStore(COVERED_VIDEOS_STORE, base=base).read_all()
    fetched = applied = flops = hits = 0
    pending = skipped_too_early = skipped_no_baseline = 0
    fetch_failed: list[str] = []
    for row in covered:
        if not isinstance(row, dict) or not row.get("video_id"):
            continue
        video_id = str(row["video_id"])
        covered_at = _parse_ts(row.get("covered_at", ""))
        if covered_at is None:
            fetch_failed.append(f"{video_id}: no parseable covered_at")
            continue
        age_hours = (moment - covered_at).total_seconds() / 3600.0
        if age_hours < HOURS_48:
            skipped_too_early += 1
            continue
        baseline = float(row.get("baseline_median_views", 0) or 0)
        if baseline <= 0:
            skipped_no_baseline += 1
            continue
        prev = latest.get(video_id, {})
        if age_hours >= HOURS_7D and prev.get("views_7d") is not None:
            continue  # 7d outcome already applied for this video
        if HOURS_48 <= age_hours < HOURS_7D and prev.get("views_48h") is not None:
            continue  # 48h observation already recorded
        url = str(row.get("source_url", "")) or (
            f"https://www.youtube.com/watch?v={video_id}"
            if str(row.get("platform", "")).lower() == "youtube" else "")
        if not url:
            fetch_failed.append(f"{video_id}: no source_url to fetch")
            continue
        try:
            fetched_info = fetch_fn(url)
        except Exception as exc:  # noqa: BLE001 — reported, not fatal
            fetch_failed.append(f"{video_id}: {exc}")
            continue
        fetched += 1
        views = int(fetched_info["view_count"])
        merged = dict(prev)
        merged.update({
            "video_id": video_id,
            "lead_id": str(row.get("lead_id", "")),
            "creator_handle": str(row.get("creator_handle", "")),
            "platform": str(row.get("platform", "")),
            "baseline_median_views": baseline,
            "recorded_at": utcnow(),
            "fetched_age_days": round(age_hours / 24.0, 2),
            "tls_verified": fetched_info.get("tls_verified", True),
        })
        if age_hours >= HOURS_7D:
            merged["views_7d"] = views
        else:
            merged["views_48h"] = views
        perf = _to_performance(merged)
        result = verdict(perf)
        if result in ("hit", "flop"):
            outcome = apply_performance(weights, perf, store=None)
            merged["verdict"] = outcome["verdict"]
            merged["applied"] = True
            applied += 1
            if outcome["verdict"] == "flop":
                flops += 1
            else:
                hits += 1
        else:
            merged["verdict"] = result
            merged["applied"] = False
            pending += 1
        store.append(merged)
        latest[video_id] = merged
    # Task 98 — recalibrate from the recorded 7d outcomes.
    performances = [
        _to_performance(row) for row in _latest_performance(base).values()
        if row.get("views_7d") is not None
    ]
    recalibration = recalibrate_and_save(
        performances, path=os.path.join(base, "thresholds.json"))
    return {
        "covered_seen": len(covered),
        "fetched": fetched,
        "applied": applied,
        "flops": flops,
        "hits": hits,
        "pending": pending,
        "skipped_too_early": skipped_too_early,
        "skipped_no_baseline": skipped_no_baseline,
        "fetch_failed": fetch_failed,
        "recalibration": recalibration,
    }


def apply_recorded_performance(base: str) -> dict:
    """Fold already-recorded 7d outcomes into the weights (task 94/98).

    No network: applies the latest unapplied performance row per
    video (views_7d present, baseline > 0), marks it applied by
    appending the applied row, then recalibrates the threshold from
    all recorded 7d outcomes. Used by the learning stage so recorded
    performance moves the weights + thresholds even on runs where no
    new fetch happens. Returns the same shape as
    ``run_performance_stage`` minus fetch counts.
    """
    from .recalibration import recalibrate_and_save

    weights = Weights(path=os.path.join(base, "weights.json"))
    store = JsonlStore(PERFORMANCE_STORE, base=base)
    latest = _latest_performance(base)
    applied = flops = hits = skipped_no_baseline = 0
    for video_id, row in list(latest.items()):
        if row.get("views_7d") is None or row.get("applied"):
            continue
        baseline = float(row.get("baseline_median_views", 0) or 0)
        if baseline <= 0:
            skipped_no_baseline += 1
            continue
        perf = _to_performance(row)
        outcome = apply_performance(weights, perf, store=None)
        if outcome["verdict"] not in ("hit", "flop"):
            continue
        merged = dict(row)
        merged["verdict"] = outcome["verdict"]
        merged["applied"] = True
        merged["recorded_at"] = utcnow()
        store.append(merged)
        latest[video_id] = merged
        applied += 1
        if outcome["verdict"] == "flop":
            flops += 1
        else:
            hits += 1
    performances = [
        _to_performance(row) for row in _latest_performance(base).values()
        if row.get("views_7d") is not None
    ]
    recalibration = recalibrate_and_save(
        performances, path=os.path.join(base, "thresholds.json"))
    return {
        "applied": applied, "flops": flops, "hits": hits,
        "skipped_no_baseline": skipped_no_baseline,
        "recalibration": recalibration,
    }


@dataclass
class VideoPerformance:
    """Recorded outcome of one covered Mittified video (slice-local)."""
    video_id: str
    lead_id: str
    creator_handle: str
    platform: str
    views_48h: int | None = None
    views_7d: int | None = None
    baseline_median_views: float = 0.0
    recorded_at: str = ""


def verdict(perf: VideoPerformance) -> str:
    """hit | flop | early-flop-warning | pending, from recorded counts."""
    if perf.views_7d is None:
        if (perf.views_48h is not None and perf.baseline_median_views > 0
                and perf.views_48h < EARLY_FLOP_RATIO * perf.baseline_median_views):
            return "early-flop-warning"
        return "pending"
    if perf.baseline_median_views > 0 and perf.views_7d < perf.baseline_median_views:
        return "flop"
    return "hit"


def velocity_ratio(perf: VideoPerformance) -> float | None:
    """7-day views divided by the channel baseline median (None if unset)."""
    if perf.views_7d is None or perf.baseline_median_views <= 0:
        return None
    return perf.views_7d / perf.baseline_median_views


def apply_performance(weights: Weights, perf: VideoPerformance,
                      store: JsonlStore | None = None) -> dict:
    """Fold one video outcome into the weights and ledger it (task 94).

    Returns {"verdict": ..., "changes": {feature: (old, new)}}.
    A flop drops the platform + creator weights; a hit lifts them slightly;
    pending/early-warning changes nothing (no verdict without 7-day data).
    """
    result = verdict(perf)
    changes: dict[str, tuple[float, float]] = {}
    if result == "flop":
        factor = FLOP_FACTOR
    elif result == "hit":
        factor = HIT_FACTOR
    else:
        factor = None
    if factor is not None:
        from .learning import _clamp

        for feature in (f"platform:{perf.platform.strip().lower()}",
                        f"creator:{perf.creator_handle.strip().lower()}"):
            old = weights.get(feature)
            new = _clamp(old * factor)
            weights.features[feature] = new
            changes[feature] = (old, new)
        weights.save()
    if store is not None:
        record = asdict(perf)
        record.setdefault("recorded_at", utcnow())
        record["verdict"] = result
        store.append(record)
    return {"verdict": result, "changes": changes}
