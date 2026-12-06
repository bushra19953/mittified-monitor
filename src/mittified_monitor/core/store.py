"""Append-only JSONL store. PARENT-OWNED — do not edit."""

from __future__ import annotations

import json
import os

from .models import data_dir


class JsonlStore:
    """One JSON object per line. Append-only; readers tolerate bad lines."""

    def __init__(self, name: str, base: str | None = None):
        self.path = os.path.join(base or data_dir(), f"{name}.jsonl")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)

    def append(self, record: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read_all(self) -> list[dict]:
        if not os.path.exists(self.path):
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out
