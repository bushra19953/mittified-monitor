"""Foundation pipeline — wires tasks 1–10 into one bounded pass.

Order per surface: breaker gate -> pacing -> public fetch -> response
classification -> ban-risk ceiling (login wall drops the surface and
queues a human bookmark) -> lightweight change detection -> text-first
ingest. A surface that trips any gate stops there; other surfaces are
unaffected (registry containment, task 6).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ban_risk import BanRiskCeiling, classify_demand
from change_detection import ChangeDetector
from circuit_breaker import CircuitBreaker, classify_response
from feeds import FeedConfig, PublicFeedClient
from ingest import ingest_items
from pacing import Pacer


@dataclass
class PipelineResult:
    platform: str
    ok: bool
    skipped: bool = False
    fetched: int = 0
    changed: int = 0
    ingested: int = 0
    blocked_reason: str = ""
    error: str = ""


def run_surface_once(
    *,
    config: FeedConfig,
    client: PublicFeedClient,
    detector: ChangeDetector,
    breaker: CircuitBreaker,
    pacer: Pacer,
    ceiling: BanRiskCeiling,
    on_drop=None,
) -> PipelineResult:
    """One bounded collection pass for a single surface."""
    platform = config.platform

    if not breaker.allow():
        return PipelineResult(
            platform=platform,
            ok=False,
            skipped=True,
            blocked_reason=breaker.blocked_reason or f"{platform} paused by circuit breaker",
        )

    host = urlsplit(config.url).netloc
    pacer.wait(host)

    result = client.fetch(config)
    classification = classify_response(result.status, result.headers, result.body)

    if classification != "ok":
        breaker.record(classification)
        if classification == "login_wall":
            decision = ceiling.drop_surface(platform, classify_demand(response_class="login_wall"),
                                            source_url=config.url)
            if on_drop is not None:
                on_drop(platform, decision)
            return PipelineResult(
                platform=platform, ok=False, blocked_reason=decision.blocked_reason
            )
        return PipelineResult(
            platform=platform,
            ok=False,
            error=result.error or classification,
            blocked_reason=breaker.blocked_reason
            or f"{platform} paused: {classification} (task 9)",
        )

    breaker.record("ok")
    changed = detector.detect(result.items)
    detector.update(result.items)
    packets = ingest_items(changed, platform)
    return PipelineResult(
        platform=platform,
        ok=True,
        fetched=len(result.items),
        changed=len(changed),
        ingested=len(packets),
    )
