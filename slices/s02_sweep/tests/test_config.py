"""Task 16 tests — plain-text config."""

import os

from config import (
    cfg_list,
    default_config,
    load_config,
    reset_config,
    save_config,
    validate_config,
)


def test_defaults_validate():
    cfg = default_config()
    assert validate_config(cfg) == []
    # Defaults are the REAL 8-surface feed list, verified live
    # 2026-12-06 (packaging fix 2026-12-06): reddit + podcasts included.
    # Order is Bushra's source priority (2026-12-09).
    assert cfg_list(cfg, "sweep", "surfaces") == [
        "youtube", "instagram", "tiktok", "x", "facebook", "news",
        "reddit", "podcasts",
    ]
    assert cfg.getint("sweep", "max_items_total") == 1000


def test_load_creates_file_when_missing(tmp_path):
    path = str(tmp_path / "config.ini")
    cfg = load_config(path)
    assert os.path.exists(path)
    assert validate_config(cfg) == []


def test_override_persists_across_reload(tmp_path):
    path = str(tmp_path / "config.ini")
    cfg = load_config(path)
    cfg.set("retention", "clip_cache_days", "7")
    cfg.set("thresholds", "dead_handle_zero_cycles", "5")
    save_config(cfg, path)
    reloaded = load_config(path)
    assert reloaded.getint("retention", "clip_cache_days") == 7
    assert reloaded.getint("thresholds", "dead_handle_zero_cycles") == 5


def test_reset_restores_defaults(tmp_path):
    path = str(tmp_path / "config.ini")
    cfg = load_config(path)
    cfg.set("retention", "clip_cache_days", "7")
    save_config(cfg, path)
    reset = reset_config(path)
    assert reset.getint("retention", "clip_cache_days") == 30
    assert validate_config(reset) == []


def test_validate_catches_bad_values():
    cfg = default_config()
    cfg.set("pacing", "cycle_min_minutes", "180")
    cfg.set("pacing", "cycle_max_minutes", "60")
    problems = validate_config(cfg)
    assert any("cycle_min_minutes exceeds cycle_max_minutes" in p
               for p in problems)


def test_validate_catches_negative_retention():
    cfg = default_config()
    cfg.set("retention", "clip_cache_days", "-1")
    problems = validate_config(cfg)
    assert any("clip_cache_days" in p for p in problems)


def test_validate_catches_missing_key():
    cfg = default_config()
    cfg.remove_option("sweep", "max_items_total")
    problems = validate_config(cfg)
    assert any("max_items_total" in p for p in problems)


def test_cfg_list_empty_value():
    cfg = default_config()
    # The shipped defaults now carry the REAL verified YouTube feeds
    # (Mittified + Khabri 2.0 + Soomro Says channel RSS — the third
    # feed, UCLQgDsN2g0xm2ZM1vUIEg2Q, was verified live 2026-12-06;
    # the fourth, Awesamo Family / Raza Samo UCw5z1bEMXv7uVyQ0gZ5VVJg,
    # was verified live 2026-12-07; round 2 the same day added eight
    # more, all RSS-verified live: Shahveer Jafry, Zulqarnain
    # Sikandar, Ukhano, Rahim Pardesi, Maaz Safder World, Ali Gul
    # Pir, Thugs of Pakistan, Ducky Bhai); an explicitly empty value
    # still parses as [].
    assert cfg_list(cfg, "mirrors", "youtube") == [
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCR0Myphu-wGUk68UaJgQ71g",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCud90kujwIuVfxWUhzegBrQ",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCLQgDsN2g0xm2ZM1vUIEg2Q",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCw5z1bEMXv7uVyQ0gZ5VVJg",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UChIrj5Qb5V-TZIRrk0Df-Uw",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC08VZNOIQjGzk1Ws1dyGMqQ",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC4NQ7dQ171deDBPGAs24CEA",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC-awjwg4N6lWu1TSK1ostjQ",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCz0M2pV4jOUUQ88lOd2q08A",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCAkywuuTOfDvVduDL-zdAmw",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC7PiGuV-3D9WLCYrvQjYTYQ",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UC_c-RTowPbIlzMkIa_O7s6Q",
    ]
    assert cfg_list(cfg, "mirrors", "x") == []
    cfg.set("mirrors", "youtube", "")
    assert cfg_list(cfg, "mirrors", "youtube") == []


def test_news_feeds_are_creator_named_only():
    # Relevance fix (Bushra, 2026-12-08): the broad news queries are
    # gone — "Pakistani YouTuber", "YouTuber FIR Pakistan" and
    # "Indian YouTuber arrested" pulled Indian YouTubers, general FIR
    # stories and podcast politics into the admitted pool. Only
    # creator-named queries (Ducky Bhai, Rajab Butt) plus the Dawn
    # home backstop remain; the relevance gate quarantines Dawn's
    # off-brief items at admission.
    cfg = default_config()
    news = cfg_list(cfg, "mirrors", "news")
    assert len(news) == 3
    assert news[0].startswith(
        "https://news.google.com/rss/search?q=Ducky+Bhai")
    assert news[1].startswith(
        "https://news.google.com/rss/search?q=Rajab+Butt")
    assert news[2] == "https://www.dawn.com/feeds/home"
    joined = " ".join(news)
    assert "Pakistani+YouTuber" not in joined
    assert "YouTuber+FIR" not in joined
    assert "Indian+YouTuber" not in joined
