"""Corpus loaders — task 21.

The empirical corpus the SOP cites (451 titled videos, 1,368 unique
multi-word entities in `Table data.csv`, 78 comeback transcripts) lives on
`E:/Daily/Project-MzMongol/` and is NOT present in this workspace. These
loaders accept that corpus when it is present — pointed at by path, never
hardcoded — and fail loudly and clearly when it is absent. Small fixtures
under `fixtures/` stand in for tests. Never invent corpus data as real:
anything loaded from a fixture is labelled `fixture` in its node id.
"""

from __future__ import annotations

import csv
import json
import os
import re

from mittified_monitor.core.models import GraphNode

# Columns accepted for the entity name (first present wins).
ENTITY_NAME_COLUMNS = ("entity", "name", "creator", "channel")
CORPUS_NOT_PRESENT = (
    "corpus file not found at {path!r} — the 1,368-entity corpus lives on "
    "E:/Daily/Project-MzMongol/ and is not in this workspace. Export "
    "`Table data.csv` (or a transcript manifest) and pass its path, or use "
    "the fixtures under slices/s03_graph/fixtures/ as stand-ins."
)


def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return slug or "unknown"


def _to_int(value: object, default: int = 0) -> int:
    try:
        return int(float(str(value).strip().replace(",", "")))
    except (TypeError, ValueError):
        return default


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        return float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return default


def load_entities_csv(path: str, fixture: bool = False) -> list[GraphNode]:
    """Load entities from a `Table data.csv`-shaped export into GraphNodes.

    Required: one of the entity-name columns. Optional columns honoured when
    present: handle, platform, subscribers, baseline_median_views, aliases
    (semicolon-separated `platform:handle` pairs). Rows without a name are
    skipped and counted in the returned report's `skipped` field via the
    `load_report` attribute on the returned list (see `load_entities_report`).
    """
    nodes, _ = load_entities_report(path, fixture=fixture)
    return nodes


def load_entities_report(path: str, fixture: bool = False) -> tuple[list[GraphNode], dict]:
    """Same as `load_entities_csv` plus a load report dict."""
    if not os.path.exists(path):
        raise FileNotFoundError(CORPUS_NOT_PRESENT.format(path=path))
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError(f"{path!r} has no header row; expected one of {ENTITY_NAME_COLUMNS}")
        name_col = next((c for c in ENTITY_NAME_COLUMNS if c in reader.fieldnames), None)
        if name_col is None:
            raise ValueError(
                f"{path!r} has no entity-name column; header has {reader.fieldnames}, "
                f"expected one of {ENTITY_NAME_COLUMNS}")
        nodes: list[GraphNode] = []
        skipped = 0
        for row in reader:
            name = (row.get(name_col) or "").strip()
            if not name:
                skipped += 1
                continue
            handle = (row.get("handle") or "").strip()
            platform = (row.get("platform") or "").strip().lower()
            node_id = _slug(handle.lstrip("@")) if handle else _slug(name)
            if fixture:
                node_id = f"fixture_{node_id}"
            aliases: dict[str, str] = {}
            if handle and platform:
                aliases[platform] = handle
            for pair in (row.get("aliases") or "").split(";"):
                if ":" in pair:
                    plat, hdl = pair.split(":", 1)
                    if plat.strip() and hdl.strip():
                        aliases[plat.strip().lower()] = hdl.strip()
            nodes.append(GraphNode(
                node_id=node_id,
                canonical_name=name,
                aliases=aliases,
                subscribers=_to_int(row.get("subscribers")),
                baseline_median_views=_to_float(row.get("baseline_median_views")),
                state="cold",
            ))
    report = {"path": path, "loaded": len(nodes), "skipped": skipped, "fixture": fixture}
    return nodes, report


def load_transcript_manifest(path: str) -> list[dict]:
    """Load a transcript manifest: one JSON object per line, or a JSON list.

    Each record needs at least `transcript_id`; `title`, `platforms` (list),
    and `path` are carried through untouched. Missing file raises
    FileNotFoundError; malformed JSON raises ValueError naming the file.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(CORPUS_NOT_PRESENT.format(path=path))
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        return []
    try:
        if text.startswith("["):
            records = json.loads(text)
        else:
            records = [json.loads(line) for line in text.splitlines() if line.strip()]
    except json.JSONDecodeError as exc:
        raise ValueError(f"transcript manifest {path!r} is not valid JSON/JSONL: {exc}") from exc
    if not isinstance(records, list):
        raise ValueError(f"transcript manifest {path!r} must be a JSON list or JSONL records")
    for rec in records:
        if not isinstance(rec, dict) or not rec.get("transcript_id"):
            raise ValueError(f"transcript manifest {path!r}: every record needs a transcript_id")
    return records


def corpus_summary(nodes: list[GraphNode]) -> dict:
    """One-line summary of a loaded entity set (counts only, no content)."""
    states: dict[str, int] = {}
    for node in nodes:
        states[node.state] = states.get(node.state, 0) + 1
    return {
        "entities": len(nodes),
        "with_subscribers": sum(1 for n in nodes if n.subscribers > 0),
        "with_aliases": sum(1 for n in nodes if n.aliases),
        "states": states,
    }
