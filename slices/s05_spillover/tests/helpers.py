"""Fixture loader for s05 tests. All fixtures use fictional handles only."""

import json
from pathlib import Path

from mittified_monitor.core.models import AssetPacket

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def load_packets(name: str) -> list[AssetPacket]:
    with open(FIXTURES / name, encoding="utf-8") as f:
        return [AssetPacket(**d) for d in json.load(f)]


def load_comments(name: str = "comments.json") -> dict:
    with open(FIXTURES / name, encoding="utf-8") as f:
        return json.load(f)


ROSTER = ["Creator Alpha", "Rival Gamma"]
