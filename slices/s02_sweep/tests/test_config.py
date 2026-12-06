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
    assert cfg_list(cfg, "sweep", "surfaces") == [
        "youtube", "instagram", "news", "x", "facebook", "tiktok",
    ]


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
    assert cfg_list(cfg, "mirrors", "youtube") == []
