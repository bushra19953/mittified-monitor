"""1D Launch Card builder (SOP task 77).

A survivor is delivered as a 1-screen card on the core ``LaunchCard``:
one hook line, up to three timestamped exhibits each under 5 seconds, the
comment-gap angle, and verbatim Roman-Urdu/English text.

Validation is strict and names the offending field (contract: every gate
names its refusal reason):
  - hook_line: exactly one non-empty line.
  - exhibits: 1–3 items, each ``{"url", "start_s", "end_s", "caption"}``
    with ``0 <= start_s < end_s`` and ``end_s - start_s < 5.0``.
  - khabri_gap_angle: non-empty — the unanswered comment gap
    (e.g. "proof?", "full clip?", "biased") this card answers.
  - verbatim_text: non-empty and preserved EXACTLY — never rewritten,
    translated, or summarised by code.

``pick_exhibits`` selects candidate exhibits from packets (earliest primary
receipts first). Exact trim points are clip-prep's job (task 79); the
picker only proposes sub-5s windows.
"""

from __future__ import annotations

from mittified_monitor.core.models import AssetPacket, LaunchCard

from .evidence import classify_packet_evidence

MAX_EXHIBITS = 3
MAX_EXHIBIT_SECONDS = 5.0
DEFAULT_EXHIBIT_SECONDS = 4.5


def _validate_hook_line(hook_line: str) -> str:
    hook = (hook_line or "").strip()
    if not hook:
        raise ValueError("hook_line must not be empty")
    if "\n" in hook:
        raise ValueError("hook_line must be exactly one line")
    return hook


def _validate_exhibit(exhibit: dict, index: int) -> dict:
    url = (exhibit.get("url") or "").strip()
    if not url:
        raise ValueError(f"exhibits[{index}].url must not be empty")
    try:
        start = float(exhibit.get("start_s", 0.0))
        end = float(exhibit.get("end_s", 0.0))
    except (TypeError, ValueError):
        raise ValueError(f"exhibits[{index}] start_s/end_s must be numbers")
    if not 0.0 <= start < end:
        raise ValueError(
            f"exhibits[{index}] needs 0 <= start_s < end_s, got {start} / {end}"
        )
    if end - start >= MAX_EXHIBIT_SECONDS:
        raise ValueError(
            f"exhibits[{index}] is {end - start:.2f}s; exhibits must be < 5s"
        )
    return {
        "url": url,
        "start_s": start,
        "end_s": end,
        "caption": (exhibit.get("caption") or "").strip(),
    }


def build_launch_card(
    lead_id: str,
    hook_line: str,
    exhibits: list[dict],
    khabri_gap_angle: str,
    verbatim_text: str,
) -> LaunchCard:
    """Build a validated core LaunchCard. Raises ValueError naming the fault."""
    hook = _validate_hook_line(hook_line)
    if not exhibits:
        raise ValueError("exhibits must contain at least 1 exhibit")
    if len(exhibits) > MAX_EXHIBITS:
        raise ValueError(f"exhibits must contain at most {MAX_EXHIBITS} exhibits")
    clean_exhibits = [_validate_exhibit(e, i) for i, e in enumerate(exhibits)]
    gap = (khabri_gap_angle or "").strip()
    if not gap:
        raise ValueError("khabri_gap_angle must not be empty")
    verbatim = verbatim_text or ""
    if not verbatim.strip():
        raise ValueError("verbatim_text must not be empty")
    return LaunchCard(
        card_id=f"lc-{lead_id}",
        lead_id=lead_id,
        hook_line=hook,
        exhibits=clean_exhibits,
        khabri_gap_angle=gap,
        verbatim_text=verbatim,  # verbatim: never rewritten
    )


def pick_exhibits(packets: list[AssetPacket], max_n: int = MAX_EXHIBITS) -> list[dict]:
    """Pick up to ``max_n`` candidate exhibits from primary-receipt packets.

    Earliest first. Each candidate is a <5s window starting at 0.0s; the
    exact trim is clip-prep's job (task 79).
    """
    receipts = [
        p
        for p in sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
        if classify_packet_evidence(p) == "primary" and p.source_url
    ]
    exhibits = []
    for packet in receipts[:max_n]:
        exhibits.append(
            {
                "url": packet.source_url,
                "start_s": 0.0,
                "end_s": DEFAULT_EXHIBIT_SECONDS,
                "caption": (packet.text or "")[:80],
            }
        )
    return exhibits
