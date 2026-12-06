"""Task 16 — plain-text config: source rules, weights, thresholds.

One INI file, human-readable and editable in any text editor. An operator
can inspect, override, or reset it in under two minutes; ``reset_config``
restores the shipped defaults. No other slice may invent its own config
file — every slice reads its keys from this one file.
"""

from __future__ import annotations

import configparser
import os

DEFAULTS = """\
# Mittified Monitor — plain-text config.
# Edit any value, save, restart the sweep. `reset_config` restores this file.
# Times are minutes unless a key says otherwise. Weights are plain numbers.

[sweep]
# Surfaces polled in one bounded pass, in this order.
surfaces = youtube, instagram, news, x, facebook, tiktok
max_items_per_surface = 50
max_items_total = 200
# Hard wall-clock budget for one sweep pass, seconds.
time_budget_seconds = 900

[pacing]
# Minimum gap between two requests to the same host, seconds.
min_interval_seconds = 2.0
# Normal delta-cycle window, minutes (jittered inside it).
cycle_min_minutes = 60
cycle_max_minutes = 120
# Active-spike polling window, minutes (jittered inside it).
spike_min_minutes = 20
spike_max_minutes = 30
# Backoff for stale handles, hours.
stale_backoff_hours = 24

[retention]
# Age in days after which raw clip caches of rejected/published stories
# are pruned. Untouched raw backups (task 20) are never pruned by this.
clip_cache_days = 30
# 0 = keep raw backups forever.
raw_backup_days = 0

[thresholds]
# Zero-activity cycles before a handle is pruned (task 19).
dead_handle_zero_cycles = 3
# Breakout flash: velocity multiple over baseline within the window, hours.
flash_velocity_multiple = 3.0
flash_window_hours = 2

[weights]
# Scoring weights; other slices read their own keys from this section.
comment_spike_weight = 1.0
view_velocity_weight = 1.0
cross_surface_weight = 1.0

[mirrors]
# Public mirrors / RSS endpoints per surface, comma-separated.
# Empty means "no mirror configured — fall back to the bookmark queue".
# youtube entries are channel RSS feeds:
#   https://www.youtube.com/feeds/videos.xml?channel_id=<CHANNEL_ID>
youtube =
instagram =
news =
x =
facebook =
tiktok =

[facebook]
# Public Facebook Pages polled by the stdlib adapter
# (slices/s02_sweep/facebook.py) — one latest post per page per pass.
# Pages verified live 2026-12-06, no login, no cookies, no stealth:
# duckybhaivlogs (Ducky Bhai's public Page), ThePakistanConnect
# (2.2M-follower creator-drama aggregator), RajabButt.pk (Rajab Butt's
# official store Page). Add a page only after verifying its public
# Page exists; never a personal profile, never a guessed handle.
# Empty falls back to the verified defaults above.
pages = duckybhaivlogs, ThePakistanConnect, RajabButt.pk

[tiktok]
# Public TikTok handles polled by the yt-dlp adapter
# (slices/s02_sweep/tiktok.py). Handles verified live 2026-12-06:
# duckybhai (Ducky Bhai, 2.4M followers), raajabbutt1 (Rajab Butt,
# 890k followers). Add a handle only after verifying its public profile
# exists; never a private account, never a guessed handle. Empty falls
# back to the verified defaults above.
handles = duckybhai, raajabbutt1
# Max recent videos fetched per handle per sweep pass.
per_handle = 10
# Comments + stories on the same handles (2026-12-06 workstream):
# TikTok comments via the public web comment-list API, TikTok stories
# via the public story item_list API — both plain GET, no login.
# Set a key to false to disable that collector in the sweep.
comments_enabled = true
comments_per_video = 50
stories_enabled = true

[youtube_comments]
# Newest public comments per known YouTube video, via yt-dlp
# (slices/s02_sweep/youtube_comments.py). No key, no login, $0.
# The sweep's per-adapter cap also applies (see [sweep]).
max_videos = 30
max_comments_per_video = 50
"""

REQUIRED = {
    "sweep": ["surfaces", "max_items_per_surface", "max_items_total",
              "time_budget_seconds"],
    "pacing": ["min_interval_seconds", "cycle_min_minutes",
               "cycle_max_minutes", "spike_min_minutes", "spike_max_minutes",
               "stale_backoff_hours"],
    "retention": ["clip_cache_days", "raw_backup_days"],
    "thresholds": ["dead_handle_zero_cycles", "flash_velocity_multiple",
                   "flash_window_hours"],
    "weights": ["comment_spike_weight", "view_velocity_weight",
                "cross_surface_weight"],
    "mirrors": ["youtube", "instagram", "news", "x", "facebook", "tiktok"],
}


def default_config() -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read_string(DEFAULTS)
    return cfg


def load_config(path: str | None = None) -> configparser.ConfigParser:
    """Load config from ``path``; create it from defaults when missing."""
    path = path or os.path.join(_default_dir(), "config.ini")
    cfg = configparser.ConfigParser()
    if os.path.exists(path):
        cfg.read(path, encoding="utf-8")
    else:
        cfg.read_string(DEFAULTS)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        save_config(cfg, path)
    return cfg


def save_config(cfg: configparser.ConfigParser, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        cfg.write(f)


def reset_config(path: str) -> configparser.ConfigParser:
    """Overwrite ``path`` with shipped defaults; returns the fresh config."""
    cfg = default_config()
    save_config(cfg, path)
    return cfg


def validate_config(cfg: configparser.ConfigParser) -> list[str]:
    """Return a list of problems (empty = valid)."""
    problems = []
    for section, keys in REQUIRED.items():
        if not cfg.has_section(section):
            problems.append(f"missing section [{section}]")
            continue
        for key in keys:
            if not cfg.has_option(section, key):
                problems.append(f"missing key {section}.{key}")
    if problems:
        return problems
    checks = [
        ("sweep", "max_items_per_surface", 1, None),
        ("sweep", "max_items_total", 1, None),
        ("sweep", "time_budget_seconds", 1, None),
        ("pacing", "min_interval_seconds", 0, None),
        ("pacing", "cycle_min_minutes", 1, None),
        ("pacing", "cycle_max_minutes", 1, None),
        ("pacing", "spike_min_minutes", 1, None),
        ("pacing", "spike_max_minutes", 1, None),
        ("pacing", "stale_backoff_hours", 1, None),
        ("retention", "clip_cache_days", 1, None),
        ("retention", "raw_backup_days", 0, None),
        ("thresholds", "dead_handle_zero_cycles", 1, None),
        ("thresholds", "flash_velocity_multiple", 0, None),
        ("thresholds", "flash_window_hours", 0, None),
    ]
    for section, key, low, high in checks:
        try:
            value = cfg.getfloat(section, key)
        except ValueError:
            problems.append(f"{section}.{key} is not a number")
            continue
        if value < low:
            problems.append(f"{section}.{key}={value} is below minimum {low}")
        if high is not None and value > high:
            problems.append(f"{section}.{key}={value} is above maximum {high}")
    try:
        if cfg.getfloat("pacing", "cycle_min_minutes") > cfg.getfloat(
            "pacing", "cycle_max_minutes"
        ):
            problems.append("pacing.cycle_min_minutes exceeds cycle_max_minutes")
        if cfg.getfloat("pacing", "spike_min_minutes") > cfg.getfloat(
            "pacing", "spike_max_minutes"
        ):
            problems.append("pacing.spike_min_minutes exceeds spike_max_minutes")
    except ValueError:
        pass
    return problems


def cfg_list(cfg: configparser.ConfigParser, section: str, key: str) -> list[str]:
    """Comma-separated config value as a cleaned list."""
    raw = cfg.get(section, key, fallback="")
    return [item.strip() for item in raw.split(",") if item.strip()]


def _default_dir() -> str:
    from mittified_monitor.core.models import data_dir

    return data_dir()
