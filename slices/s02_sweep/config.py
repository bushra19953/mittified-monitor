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
# DEFAULTS are the REAL 8-surface feed list, verified live 2026-12-06
# (copied from the live config — no guessed URLs/handles). The Soomro
# Says YouTube channel (UCLQgDsN2g0xm2ZM1vUIEg2Q, "Soomro Says") was
# verified live 2026-12-06 via its own RSS feed and is the third
# youtube mirror below.
# A fresh install therefore sweeps real public feeds, not an empty
# mirror list that falls back to the fixture smoke pass.

[sweep]
# Surfaces polled in one bounded pass, in this order (Bushra's order,
# 2026-12-09): source accounts first, generic internet last. YouTube
# and Instagram are where the creators live; TikTok/X/Facebook are the
# other roster surfaces; News corroborates but never originates;
# Reddit is discovery-only; Podcasts are last. The sweep code
# (sweep.py SURFACE_PRIORITY) enforces the same order — keep the two
# in sync.
surfaces = youtube, instagram, tiktok, x, facebook, news, reddit, podcasts
max_items_per_surface = 200
max_items_total = 1000
# Hard wall-clock budget for one sweep pass, seconds.
time_budget_seconds = 900
# Podcast intake budget per sweep (BLOCKER 2, 2026-12-06): the real
# corpus is <2% podcasts, but 3 podcast RSS feeds x the per-surface
# cap could flood a sweep with up to 600 episodes (the live store is
# ~55% podcasts). A hard per-sweep cap of 5 keeps podcast intake at
# corpus scale on a normal sweep, so social/news packets dominate
# intake. The cap is shared across ALL podcast feeds in the pass, not
# per feed. 0 = no podcast packets at all.
podcast_max_items_per_sweep = 5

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

[x]
# Public X handles polled via the FxTwitter public embed API (no login,
# no session — see slices/s02_sweep/fxtwitter.py). No keyword search:
# the FxTwitter search endpoint is 503, so discovery is handle-based.
# Verified live 2026-12-06: duckybhai, AroobJatoi, rajabbutt94.
handles = duckybhai, AroobJatoi, rajabbutt94

[facebook]
# Public Facebook Pages polled via the vendored timeline-JSON technique
# (no login, no session — see slices/s02_sweep/facebook.py). One latest
# post per page per pass. Verified live 2026-12-06. RajabButt.pk is a
# store page (weak drama source) — kept as a verified default.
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
# Freshness + cap for the comments selector (2026-12-09): only clips
# captured within comments_window_hours of the sweep time are
# attempted, newest first, at most comments_max_videos per sweep.
comments_max_videos = 30
comments_window_hours = 24
stories_enabled = true

[youtube_comments]
# Newest public comments per known YouTube video, via yt-dlp
# (slices/s02_sweep/youtube_comments.py). No key, no login, $0.
# The sweep's per-adapter cap also applies (see [sweep]).
max_videos = 30
max_comments_per_video = 50
# Freshness window for the store read (2026-12-09): only videos
# captured within window_hours of the sweep time are attempted,
# newest first (see freshness.py).
window_hours = 24

[reddit_comments]
# Freshness + cap + circuit breaker for Reddit comments via Arctic
# Shift (2026-12-09): only posts captured within window_hours of
# the sweep time are attempted, newest first, at most max_posts per
# sweep; after max_consecutive_timeouts server-timeout failures in
# a row the comments phase stops for this sweep.
window_hours = 24
max_posts = 30
max_consecutive_timeouts = 3

[mirrors]
# Public mirrors / RSS endpoints per surface, comma-separated.
# Empty means "no mirror configured — fall back to the bookmark queue".
# youtube entries are channel RSS feeds:
#   https://www.youtube.com/feeds/videos.xml?channel_id=<CHANNEL_ID>
youtube = https://www.youtube.com/feeds/videos.xml?channel_id=UCR0Myphu-wGUk68UaJgQ71g, https://www.youtube.com/feeds/videos.xml?channel_id=UCud90kujwIuVfxWUhzegBrQ, https://www.youtube.com/feeds/videos.xml?channel_id=UCLQgDsN2g0xm2ZM1vUIEg2Q, https://www.youtube.com/feeds/videos.xml?channel_id=UCw5z1bEMXv7uVyQ0gZ5VVJg, https://www.youtube.com/feeds/videos.xml?channel_id=UChIrj5Qb5V-TZIRrk0Df-Uw, https://www.youtube.com/feeds/videos.xml?channel_id=UC08VZNOIQjGzk1Ws1dyGMqQ, https://www.youtube.com/feeds/videos.xml?channel_id=UC4NQ7dQ171deDBPGAs24CEA, https://www.youtube.com/feeds/videos.xml?channel_id=UC-awjwg4N6lWu1TSK1ostjQ, https://www.youtube.com/feeds/videos.xml?channel_id=UCz0M2pV4jOUUQ88lOd2q08A, https://www.youtube.com/feeds/videos.xml?channel_id=UCAkywuuTOfDvVduDL-zdAmw, https://www.youtube.com/feeds/videos.xml?channel_id=UC7PiGuV-3D9WLCYrvQjYTYQ, https://www.youtube.com/feeds/videos.xml?channel_id=UC_c-RTowPbIlzMkIa_O7s6Q
# Third feed (Soomro Says): channel ID UCLQgDsN2g0xm2ZM1vUIEg2Q,
# verified live 2026-12-06 — feed title "Soomro Says", latest video
# 2026-11-30 ("INDIAN AND PAKISTANI STREAMERS SHOCKED ON HORAA
# ESPORTS ELIMINATION").
# Fourth feed (Awesamo Family = Raza Samo): channel ID
# UCw5z1bEMXv7uVyQ0gZ5VVJg, verified live 2026-12-07 — feed title
# "Awesamo Family", latest "SAMO UNFILTERED | Full Standup Comedy
# Special" (2026-08-27).
# Round 2 (2026-12-07, all RSS-verified live the same day):
# Shahveer Jafry UChIrj5Qb5V-TZIRrk0Df-Uw (latest 2026-12-06),
# Zulqarnain Sikandar UC08VZNOIQjGzk1Ws1dyGMqQ (2026-12-05),
# Ukhano UC4NQ7dQ171deDBPGAs24CEA (2026-11-27), Rahim Pardesi
# UC-awjwg4N6lWu1TSK1ostjQ (2026-10-24), Maaz Safder World
# UCz0M2pV4jOUUQ88lOd2q08A (2026-12-06), Ali Gul Pir
# UCAkywuuTOfDvVduDL-zdAmw (2026-12-04), Thugs of Pakistan
# UC7PiGuV-3D9WLCYrvQjYTYQ (2026-11-29), Ducky Bhai
# UC_c-RTowPbIlzMkIa_O7s6Q (2026-11-28). Desi Youtuberz was
# rejected: RSS latest 2025-01-14 (dormant).
instagram = duckybhai, shahmeershah, irfanjunejo, maazsafder, maazsafderworld, sistrology, ikhlas.ahmed, rajab.butt94, nadia.hussain, shehrmaindihat, ukhano, rahimpardesi, badlaabrother, ganjiswag, syedfahad, shahveerjafry, zulqarnainsikandar, mittified, soomrosays, majidkhancbm, jannatmirza_, tabishhashmi
# Added 2026-12-07 (all verified live via instagrapi user_info):
# mittified (Mittified Pakistan, 33k), soomrosays (Soomro Says,
# 2.4k), majidkhancbm (Majid Khan, 176k), jannatmirza_ (Jannat
# Mirza, 6.3M). Userids pre-filled in sessions/instagram_userids.json.
# Round 2 (2026-12-07): tabishhashmi (Tabish Ahmed Hashmi, 841k,
# 329 media, public). Rejected the same day: aroobjatoi and
# aligulpir (handles held by tiny 100-follower accounts, not the
# real creators), shehzadghias (private, 29 followers).
# News queries are creator-named ONLY since the 2026-12-08 relevance
# fix (Bushra: source accounts, not the generic internet): the broad
# "Pakistani YouTuber", "YouTuber FIR Pakistan" and "Indian YouTuber
# arrested" queries were dropped — they pulled Indian YouTubers
# (Jyoti Malhotra), general FIR stories and podcast politics into the
# admitted pool. Dawn home stays as the general backstop; the
# relevance gate quarantines its off-brief items at admission.
news = https://news.google.com/rss/search?q=Ducky+Bhai&hl=en-PK&gl=PK&ceid=PK:en, https://news.google.com/rss/search?q=Rajab+Butt&hl=en-PK&gl=PK&ceid=PK:en, https://www.dawn.com/feeds/home
x =
facebook =
tiktok =
reddit = Pakistan, PAK, Karachi
# Reddit via the Arctic Shift public archive API (no login, no key —
# see slices/s02_sweep/reddit_arctic.py). Values are subreddit NAMES,
# not URLs; the RSS loop skips this surface. Lahore left out: it
# 422-timed-out twice in live verification; re-add once stable.
podcasts = https://anchor.fm/s/d124a00/podcast/rss, https://anchor.fm/s/36c5ffa4/podcast/rss, https://rss.buzzsprout.com/1598179.rss
# Podcasts: The Pakistan Experience, Thought Behind Things (Muzamil Hasan),
# Crime Stories of Pakistan (kept: Pakistani long-form crime, FIR-adjacent).

[sessions]
# IG/FB STORIES ONLY — a Playwright storage_state.json from a ONE-TIME
# human login on a DEDICATED account (never Zubair's real YouTube /
# AdSense / Meta / Google logins — SOP task 3). The file is isolated
# under <data dir>/sessions/ and is never shared with other logins.
# Empty = anonymous (the default): the story adapters keep their
# current anonymous behaviour. The sweep NEVER writes this file,
# NEVER logs in, and NEVER creates an account — a human creates it
# once (see slices/s02_sweep/sessions.py) and the adapters only
# READ it. A relative path is resolved against the data dir.
storage_state =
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
