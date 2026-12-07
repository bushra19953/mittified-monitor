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
    assert cfg_list(cfg, "sweep", "surfaces") == [
        "youtube", "instagram", "news", "x", "facebook", "tiktok",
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
    # was verified live 2026-12-07); an explicitly empty value
    # still parses as [].
    assert cfg_list(cfg, "mirrors", "youtube") == [
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCR0Myphu-wGUk68UaJgQ71g",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCud90kujwIuVfxWUhzegBrQ",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCLQgDsN2g0xm2ZM1vUIEg2Q",
        "https://www.youtube.com/feeds/videos.xml?channel_id=UCw5z1bEMXv7uVyQ0gZ5VVJg",
    ]
    assert cfg_list(cfg, "mirrors", "x") == []
    cfg.set("mirrors", "youtube", "")
    assert cfg_list(cfg, "mirrors", "youtube") == []
