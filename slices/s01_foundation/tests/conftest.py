"""Slice test setup: slice dir + src/ on sys.path; MITTIFIED_DATA -> tmp."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "..", "src"))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MITTIFIED_DATA", str(tmp_path / "data"))
    return tmp_path / "data"


class FakeClock:
    """Controllable monotonic/time clock for pacing + breaker tests."""

    def __init__(self, start: float = 1000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingSleeper:
    """Records sleeps and advances the fake clock, like real sleeping."""

    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.sleeps: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.clock.advance(seconds)
