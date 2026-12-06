"""Record what Gemini Web found for a bookmarked post (SOP tasks 78, 99).

This is the RETURN leg of the human-side loop. The human opens the
Gemini Web batch export in their own browser, reads the bookmarked
post there, and pastes back — in their own words — what the post
actually says. Nothing here calls any AI API and nothing here fetches
the post: the summary is human-supplied, and it is stored as such.

What happens to a finding:

- It is appended to ``gemini_findings.jsonl`` (append-only, with the
  bookmark item id, the verdict, the human summary, the submitter for
  provenance, and any receipt URLs the human saw inside the post).
- The bookmark is resolved, so the next pipeline run stops exporting
  it — a resolved bookmark never re-appears in a batch.
- Verdict ``confirmed`` ONLY: a human-reading packet is appended to
  ``packets.jsonl`` (platform = the bookmark's surface, source_url =
  the bookmarked URL verbatim, text = the human summary). The packet
  is marked ``metrics["evidence"] = "rumor"`` and
  ``metrics["origin"] = "gemini_web_human_reading"`` on purpose: a
  human summary is chatter-level evidence, NEVER a primary receipt, so
  it can never inflate a lead's signal-to-noise (see
  ``evidence.classify_packet_evidence``: kind "post" + evidence
  "rumor" counts as rumor). The next pipeline run clusters and gates
  it like any other packet — it becomes a lead only if the gates pass
  (e.g. corroborated from another surface), never automatically.
- Any other verdict (``unconfirmed`` / ``dead`` / ``not_a_story``)
  writes no packet: there is nothing real to track.

Guards: a finding for an already-recorded item is refused (no
double-counting), a finding for an unknown item id is refused (no
orphan findings), and a ``confirmed`` packet is written once —
re-recording the same item is refused before any packet is appended,
and an existing packet id is never appended twice.
"""

from __future__ import annotations

from mittified_monitor.core.models import AssetPacket, to_dict, utcnow
from mittified_monitor.core.store import JsonlStore

from .bookmarks import open_bookmarks, resolve_bookmark

VERDICTS = ("confirmed", "unconfirmed", "dead", "not_a_story")

#: A human summary is chatter-level evidence, never a primary receipt.
HUMAN_READING_ORIGIN = "gemini_web_human_reading"


def _finding_store(base: str | None) -> JsonlStore:
    return JsonlStore("gemini_findings", base=base)


def _packet_store(base: str | None) -> JsonlStore:
    return JsonlStore("packets", base=base)


def record_gemini_finding(
    *,
    base: str | None = None,
    item_id: str,
    verdict: str,
    summary: str,
    submitted_by: str,
    receipts: list[str] | None = None,
    now: str | None = None,
) -> dict:
    """Record one Gemini Web reading. Returns the finding (+ packet id).

    Raises ValueError on a bad verdict, an empty summary, missing
    provenance (``submitted_by``), an unknown bookmark item, or a
    duplicate finding for the same item.
    """
    if verdict not in VERDICTS:
        raise ValueError(
            f"unknown verdict {verdict!r}; expected one of "
            f"{', '.join(VERDICTS)}")
    if not (summary or "").strip():
        raise ValueError("finding summary must be non-empty")
    if not (submitted_by or "").strip():
        raise ValueError(
            "finding requires a submitter (provenance, task 59)")
    open_items = {b["item_id"]: b for b in open_bookmarks(base)}
    findings = _finding_store(base)
    # Duplicate first: a finding always resolves its bookmark, so a
    # second record for the same item is a duplicate, not an unknown.
    if any(isinstance(r, dict) and r.get("item_id") == item_id
           for r in findings.read_all()):
        raise ValueError(f"finding already recorded for {item_id!r}")
    bookmark = open_items.get(item_id)
    if bookmark is None:
        raise ValueError(
            f"no open bookmark {item_id!r}: it may already be resolved "
            "or never have been queued")

    now = now or utcnow()
    finding = {
        "type": "gemini_finding",
        "item_id": item_id,
        "bookmark_url": bookmark.get("url", ""),
        "surface": bookmark.get("surface", ""),
        "handle": bookmark.get("handle", ""),
        "verdict": verdict,
        "summary": summary.strip(),
        "receipts": [str(r).strip() for r in (receipts or []) if str(r).strip()],
        "submitted_by": submitted_by.strip(),
        "recorded_at": now,
    }
    findings.append(finding)

    packet_id = None
    if verdict == "confirmed":
        packet_id = f"pkt-gemini-{item_id}"
        packets = _packet_store(base)
        already = any(
            isinstance(r, dict) and r.get("packet_id") == packet_id
            for r in packets.read_all())
        if not already:
            packets.append(to_dict(AssetPacket(
                packet_id=packet_id,
                source_url=bookmark.get("url", ""),
                captured_at=now,
                creator_handle=bookmark.get("handle", ""),
                platform=bookmark.get("surface", ""),
                kind="post",
                text=summary.strip(),
                metrics={
                    "evidence": "rumor",
                    "origin": HUMAN_READING_ORIGIN,
                    "bookmark_item_id": item_id,
                },
            )))
    resolve_bookmark(base, item_id,
                     note=f"gemini finding: {verdict} by "
                          f"{submitted_by.strip()}")
    return {"finding": finding, "packet_id": packet_id}
