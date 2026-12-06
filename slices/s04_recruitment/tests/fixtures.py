"""Shared fixtures for s04_recruitment tests.

ALL handles/names here are fictional (fixture_alpha, fixture_beta, ...).
Never use real creator handles, phones, or personal data in tests.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mittified_monitor.core.models import GraphEdge, GraphNode, Lead

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def ts(days_ago: float = 0.0) -> str:
    return (NOW - timedelta(days=days_ago)).isoformat(timespec="seconds")


def node(
    node_id: str,
    name: str | None = None,
    subscribers: int = 0,
    baseline: float = 0.0,
    state: str = "cold",
    aliases: dict | None = None,
    last_seen_days_ago: float = 0.0,
) -> GraphNode:
    return GraphNode(
        node_id=node_id,
        canonical_name=name or node_id,
        aliases=aliases or {},
        subscribers=subscribers,
        baseline_median_views=baseline,
        state=state,
        last_seen_at=ts(last_seen_days_ago),
    )


def edge(a: str, b: str, weight: float = 1.0) -> GraphEdge:
    return GraphEdge(src=a, dst=b, weight=weight, last_bump_at=ts(0))


def verified_lead(lead_id: str = "lead-001", entities=None) -> Lead:
    return Lead(
        lead_id=lead_id,
        title="Fixture lead about two fictional creators",
        entities=list(entities) if entities is not None else ["fixture_alpha", "fixture_beta"],
        platforms=["youtube", "instagram"],
        earliest_receipt_at=ts(0),
        earliest_receipt_url="https://example.invalid/receipt/1",
        status="new",
        created_at=ts(0),
    )


def daily_sets(days: int = 7, shared: int = 12, fresh_per_day: int = 3):
    """7 daily active-handle sets sharing `shared` handles every day, plus
    `fresh_per_day` new handles per day. Fictional handles only."""
    core = {f"fixture_core_{i:02d}" for i in range(shared)}
    out = []
    for d in range(days):
        fresh = {f"fixture_day{d}_new_{i}" for i in range(fresh_per_day)}
        out.append(core | fresh)
    return out
