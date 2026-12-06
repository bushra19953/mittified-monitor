"""Gemini Web delta exporter + 1D Launch Card export (SOP tasks 77/78,
BLOCKER 5).

Export-only, NEVER a gate: this module never calls the pipeline, never
waits on Gemini Web or any human, and never writes to the store. It reads
``leads.jsonl`` / ``packets.jsonl`` / ``clusters.jsonl`` (plus the
``gated_stories.jsonl`` audit rows, same linkage as the scoring stage)
from a base dir and writes two things under an output dir:

  - ``batches/gemini-delta-story-*.json`` + ``.md`` — admitted delta
    survivors in <= 5-item batches for Gemini Web. Each item carries the
    story's Khabri 2.0 top-50 comments, ranked by likes, with unanswered
    "proof?/clip?" gaps surfaced.
  - ``cards/lc-<lead_id>.json`` + ``.md`` — one 1D Launch Card per story,
    built on the core ``LaunchCard`` schema (``core.models.LaunchCard``,
    never edited): hook line + <= 3 exhibits + gap angle + verbatim text,
    plus exporter-added ``sources`` / ``packet_ids`` / ``missing`` /
    ``khabri_comments`` so every URL and quote is traceable to a packet.

Store-only rule (task 80 spirit): every field comes from the store.
  - Comments are the store's YouTube ``kind="comment"`` packets ONLY,
    and only those on a Khabri 2.0 video (the comment's
    ``metrics["video_id"]`` must match a YouTube clip/reel packet whose
    ``creator_handle`` is Khabri 2.0). Another creator's comments are
    never substituted silently: a story with no Khabri 2.0 comments says
    so in its batch item and card.
  - Exhibit timestamps come from the store (``metrics["start_s"]`` /
    ``metrics["end_s"]`` when a packet carries them). The live store
    carries none, so exhibits say ``"timestamp": "missing"`` — never a
    guessed trim point. (That is why exporter cards are NOT routed
    through ``launch_card.build_launch_card``: its validator requires
    numeric trim points, and inventing them to satisfy it would break
    the never-invent rule. Exact trims remain clip-prep / human work.)
  - Hook line = the lead title verbatim (first line); verbatim text =
    the earliest receipt packet's text verbatim. A story with neither a
    title nor packet text is skipped loudly, not carded from nothing.

"Admitted delta survivors": leads whose status is not ``quarantined``
and which carry no ``blocked_reason``, ordered by score desc, that have
not been exported before. A ``export_state.json`` watermark in the
output dir records exported lead_ids; a re-run exports only the new
delta (``--all`` re-exports everything). The watermark lives in the
output dir, never in the store.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# Direct-script run (``python slices/s08_scoring/gemini_export.py ...``)
# from the repo root: make `src` + `slices` importable without relying
# on the caller's PYTHONPATH. Must run before the core/slice imports.
if __package__ in (None, ""):
    _REPO_ROOT = Path(__file__).resolve().parents[2]
    for _candidate in (_REPO_ROOT / "src", _REPO_ROOT / "slices"):
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))

from mittified_monitor.core.models import (
    AssetPacket,
    LaunchCard,
    data_dir,
    from_dict,
    to_dict,
)
from mittified_monitor.core.store import JsonlStore

try:  # package import (tests / pipeline): relative, like the siblings
    from .evidence import classify_packet_evidence, missing_receipt_types
    from .gemini_batch import build_batches, write_batch
    from .launch_card import MAX_EXHIBITS
    from .scoring import _latest_rows, _packets_for_lead, _resolve_lead_packets
except ImportError:  # direct-script run: same modules, absolute form
    from s08_scoring.evidence import (
        classify_packet_evidence,
        missing_receipt_types,
    )
    from s08_scoring.gemini_batch import build_batches, write_batch
    from s08_scoring.launch_card import MAX_EXHIBITS
    from s08_scoring.scoring import (
        _latest_rows,
        _packets_for_lead,
        _resolve_lead_packets,
    )

#: Normalised handle of the competitor whose comments this export mines.
KHABRI_2_HANDLE = "khabri 2.0"

#: Gemini Web batching rule (task 78): at most 5 items per batch.
MAX_BATCH_ITEMS = 5

#: Top-N comments per story (task 78: first-50-comment samples).
MAX_COMMENTS_PER_STORY = 50

#: Subdirectories of the output dir.
BATCH_SUBDIR = "batches"
CARD_SUBDIR = "cards"
STATE_FILENAME = "export_state.json"

#: What counts as an unanswered "proof?/clip?" gap in a comment.
#: Roman-Urdu proof words included; deliberately NOT a bare "video"
#: (every comment mentions video) — the gap is a request for proof, a
#: clip, a link, or where it is, or a bias challenge.
GAP_RE = re.compile(
    r"(proof|suboot|saboot|clip|receipt|\blink\b|kahan|kaha\b|dikhao|biased|full\s+video)",
    re.IGNORECASE,
)

_YOUTUBE_COMMENT_PREFIX = "youtube-comment-"


# --- store helpers ---------------------------------------------------------

def _normalize_handle(handle: str) -> str:
    return (handle or "").strip().lower()


def video_id_of_url(url: str) -> str | None:
    """YouTube video id from a watch / youtu.be / shorts / embed URL."""
    url = (url or "").strip()
    if not url:
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.netloc or "").lower()
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        return vid or None
    if "youtube.com" in host or "youtube-nocookie.com" in host:
        query = parse_qs(parsed.query)
        if query.get("v"):
            return query["v"][0]
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            return parts[1]
    return None


def comment_id_of_packet(packet_id: str) -> str | None:
    """YouTube comment id from a ``youtube-comment-<vid>-<cid>[.<reply]>`` id.

    Returns None for any other packet-id shape — the store carries no
    comment id for that packet, so its reply status is "unknown", never
    guessed.
    """
    pid = (packet_id or "").strip()
    if not pid.startswith(_YOUTUBE_COMMENT_PREFIX):
        return None
    rest = pid[len(_YOUTUBE_COMMENT_PREFIX):]
    if "-" not in rest:
        return None
    _vid, cid = rest.split("-", 1)
    cid = cid.split(".")[0].strip()
    return cid or None


def _like_count(packet) -> int:
    try:
        return int((packet.metrics or {}).get("like_count") or 0)
    except (TypeError, ValueError):
        return 0


def _khabri_video_handles(packets) -> dict[str, str]:
    """video_id -> normalised creator handle, for YouTube clip/reel packets.

    Built from the whole store: a comment's video may sit in a different
    cluster than the clip packet that proves whose video it is.
    """
    handles: dict[str, str] = {}
    for packet in packets:
        if packet.platform != "youtube" or packet.kind not in ("clip", "reel"):
            continue
        vid = video_id_of_url(packet.source_url or "")
        if vid and vid not in handles:
            handles[vid] = _normalize_handle(packet.creator_handle)
    return handles


def _is_gap(text: str) -> bool:
    return bool(GAP_RE.search(text or ""))


def khabri_comments_for_story(packets, video_handles: dict[str, str]) -> list[dict]:
    """Khabri 2.0's top-50 YouTube comments for one story, ranked by likes.

    Only the story's own YouTube ``kind="comment"`` packets whose
    ``metrics["video_id"]`` maps to a Khabri 2.0 video. A comment on any
    other creator's video is excluded, never substituted. Each entry
    carries its packet id, so every quote is traceable.
    """
    reply_parents = {
        (p.metrics or {}).get("parent_comment_id")
        for p in packets
        if p.platform == "youtube"
        and p.kind == "comment"
        and (p.metrics or {}).get("parent_comment_id")
    }
    comments: list[dict] = []
    for packet in packets:
        if packet.platform != "youtube" or packet.kind != "comment":
            continue
        vid = (packet.metrics or {}).get("video_id") or ""
        if video_handles.get(str(vid)) != KHABRI_2_HANDLE:
            continue
        cid = comment_id_of_packet(packet.packet_id)
        is_reply = bool((packet.metrics or {}).get("is_reply"))
        if is_reply or cid is None:
            answered: bool | str = "unknown" if cid is None else False
            # A reply packet itself is never a "gap" entry; it is the
            # evidence another comment was answered.
            if is_reply:
                answered = "n/a (reply)"
        else:
            answered = cid in reply_parents
        comments.append(
            {
                "packet_id": packet.packet_id,
                "author": packet.creator_handle or "",
                "text": packet.text or "",
                "likes": _like_count(packet),
                "video_id": str(vid),
                "source_url": packet.source_url or "",
                "is_reply": is_reply,
                "is_gap": _is_gap(packet.text or ""),
                "answered": answered,
            }
        )
    comments.sort(key=lambda c: (-c["likes"], c["packet_id"]))
    return comments[:MAX_COMMENTS_PER_STORY]


def unanswered_gaps(comments: list[dict]) -> list[dict]:
    """Top-level gap comments with no reply in the story's packet set."""
    return [
        c
        for c in comments
        if c["is_gap"] and not c["is_reply"] and c["answered"] is False
    ]


def gap_angle_for_story(comments: list[dict]) -> str:
    """The comment-gap angle for the card, derived only from the comments."""
    if not comments:
        return (
            "No Khabri 2.0 comments in the store for this story — "
            "no unanswered 'proof?'/'clip?' gap observed."
        )
    gaps = unanswered_gaps(comments)
    if gaps:
        top = gaps[0]
        quote = (top["text"] or "").strip().replace("\n", " ")
        if len(quote) > 120:
            quote = quote[:117] + "..."
        return (
            f"Viewers keep asking for proof/clip with no reply in the "
            f"store — e.g. {quote!r} ({top['likes']} likes, "
            f"{top['packet_id']}). {len(gaps)} unanswered gap "
            f"comment(s) in total."
        )
    asked = [c for c in comments if c["is_gap"] and not c["is_reply"]]
    if asked:
        return (
            "Proof/clip questions appear in the Khabri 2.0 comments, "
            "but each has a reply in the store — no unanswered gap."
        )
    return (
        "No 'proof?'/'clip?' gap in the Khabri 2.0 comments in the "
        "store for this story."
    )


# --- exhibits ---------------------------------------------------------------

def _packet_timestamp(packet) -> dict:
    """Exhibit timestamp from the store, or an honest 'missing'.

    A packet that carries numeric ``metrics["start_s"]`` / ``end_s``
    with a <5s window uses them; a start with no end reports the start
    and an end of missing. Anything else is ``timestamp: "missing"`` —
    the exporter never invents a trim point.
    """
    metrics = packet.metrics or {}
    try:
        start = metrics.get("start_s")
        start_f = float(start) if start is not None else None
    except (TypeError, ValueError):
        start_f = None
    try:
        end = metrics.get("end_s")
        end_f = float(end) if end is not None else None
    except (TypeError, ValueError):
        end_f = None
    if start_f is not None and end_f is not None and 0.0 <= start_f < end_f:
        if end_f - start_f < 5.0:
            return {
                "timestamp": f"{start_f:g}s-{end_f:g}s",
                "start_s": start_f,
                "end_s": end_f,
            }
        return {
            "timestamp": f"{start_f:g}s (start only; stored window "
            f">= 5s, end missing)",
            "start_s": start_f,
            "end_s": None,
        }
    if start_f is not None:
        return {
            "timestamp": f"{start_f:g}s (start only; end missing)",
            "start_s": start_f,
            "end_s": None,
        }
    return {"timestamp": "missing", "start_s": None, "end_s": None}


def exhibits_for_story(packets) -> list[dict]:
    """Up to 3 candidate <5s exhibits: earliest clip/reel packets first.

    An exhibit is a clip/reel with a source URL. Its timestamp is
    whatever the store carries — in practice "missing" (see
    :func:`_packet_timestamp`). No exhibit is ever built from a news
    post or a rumor post: those are sources, not <5s exhibits.
    """
    clips = [
        p
        for p in sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
        if p.kind in ("clip", "reel") and p.source_url
    ]
    exhibits = []
    for packet in clips[:MAX_EXHIBITS]:
        stamp = _packet_timestamp(packet)
        exhibits.append(
            {
                "packet_id": packet.packet_id,
                "url": packet.source_url,
                "timestamp": stamp["timestamp"],
                "start_s": stamp["start_s"],
                "end_s": stamp["end_s"],
                "caption": (packet.text or "")[:80],
                "platform": packet.platform,
                "creator_handle": packet.creator_handle or "",
            }
        )
    return exhibits


# --- launch card ------------------------------------------------------------

def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def hook_for_story(lead, packets) -> str:
    """Hook line: the lead title verbatim, else the earliest packet text."""
    hook = _first_line(lead.title or "")
    if hook:
        return hook
    ordered = sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
    for packet in ordered:
        hook = _first_line(packet.text or "")
        if hook:
            return hook
    raise ValueError(
        f"lead {lead.lead_id}: no title and no packet text — "
        "cannot write a hook without inventing one"
    )


def verbatim_for_story(lead, packets) -> str:
    """Verbatim text: earliest primary/corroboration receipt's text."""
    ordered = sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
    receipts = [p for p in ordered
                if classify_packet_evidence(p) in ("primary", "corroboration")
                and (p.text or "").strip()]
    source = receipts[0] if receipts else None
    if source is None:
        source = next((p for p in ordered if (p.text or "").strip()), None)
    if source is not None:
        return source.text
    if (lead.title or "").strip():
        return lead.title
    raise ValueError(
        f"lead {lead.lead_id}: no packet text and no title — "
        "cannot write verbatim text without inventing it"
    )


def build_launch_card_record(lead, packets, comments: list[dict]) -> dict:
    """Build the card dict for one story (core LaunchCard + traceability).

    The core ``LaunchCard`` fields carry the card itself; the exporter
    adds ``sources`` (every packet URL), ``packet_ids`` (every packet
    cited), ``khabri_comments`` (the top-50 entries) and ``missing``
    (everything the store did not have, named, never filled in).
    """
    exhibits = exhibits_for_story(packets)
    card = LaunchCard(
        card_id=f"lc-{lead.lead_id}",
        lead_id=lead.lead_id,
        hook_line=hook_for_story(lead, packets),
        exhibits=exhibits,
        khabri_gap_angle=gap_angle_for_story(comments),
        verbatim_text=verbatim_for_story(lead, packets),
    )
    record = to_dict(card)
    record["sources"] = [
        {
            "packet_id": p.packet_id,
            "platform": p.platform,
            "kind": p.kind,
            "creator_handle": p.creator_handle or "",
            "source_url": p.source_url or "",
            "captured_at": p.captured_at or "",
        }
        for p in sorted(packets, key=lambda p: (p.captured_at, p.packet_id))
        if p.source_url
    ]
    record["packet_ids"] = [p.packet_id for p in packets]
    record["khabri_comments"] = comments
    missing: list[str] = []
    for receipt in missing_receipt_types(packets):
        missing.append(
            f"{receipt}: no matching packet in the store for this story"
        )
    if not exhibits:
        missing.append(
            "exhibit: no clip/reel packet in the store — no <5s exhibit "
            "can be cut for this story"
        )
    elif all(e["timestamp"] == "missing" for e in exhibits):
        missing.append(
            "exhibit timestamp: missing for every exhibit — the store "
            "carries no trim point; exact cut is clip-prep / human work"
        )
    if not comments:
        missing.append(
            "khabri_2_comments: no Khabri 2.0 YouTube comment packet in "
            "the store for this story"
        )
    record["missing"] = missing
    record["generated_from"] = (
        "store only (leads/packets/clusters); anything the store did "
        "not carry is listed under 'missing', never invented"
    )
    return record


def card_to_markdown(record: dict) -> str:
    """Clean human-readable card: hook + exhibits + sources + verbatim."""
    lines = [
        f"# Launch Card {record['card_id']}",
        "",
        f"Lead: {record['lead_id']}",
        "",
        "## Hook",
        "",
        record["hook_line"],
        "",
        "## Exhibits (<5s each)",
        "",
    ]
    if record["exhibits"]:
        for i, exhibit in enumerate(record["exhibits"], start=1):
            lines.append(f"{i}. {exhibit['url']}")
            lines.append(f"   Timestamp: {exhibit['timestamp']}")
            lines.append(f"   Packet: {exhibit['packet_id']}")
            if exhibit.get("caption"):
                lines.append(f"   Caption: {exhibit['caption']}")
    else:
        lines.append("None in the store — no clip/reel packet for this "
                     "story, so no <5s exhibit can be cut.")
    lines.extend([
        "",
        "## Khabri 2.0 gap angle",
        "",
        record["khabri_gap_angle"],
        "",
        "## Verbatim text (from the packets, never rewritten)",
        "",
        record["verbatim_text"],
        "",
        "## Sources (every URL traceable to a packet)",
        "",
    ])
    for source in record["sources"]:
        lines.append(
            f"- [{source['platform']}/{source['kind']}] "
            f"{source['source_url']} (packet {source['packet_id']})"
        )
    if not record["sources"]:
        lines.append("- (none)")
    if record["missing"]:
        lines.extend(["", "## Missing (marked, never invented)", ""])
        lines.extend(f"- {item}" for item in record["missing"])
    lines.append("")
    return "\n".join(lines)


def write_card(record: dict, cards_dir: str | Path) -> dict:
    """Write ``<card_id>.json`` + ``<card_id>.md``. Returns the paths."""
    base = Path(cards_dir)
    base.mkdir(parents=True, exist_ok=True)
    json_path = base / f"{record['card_id']}.json"
    md_path = base / f"{record['card_id']}.md"
    json_path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md_path.write_text(card_to_markdown(record), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


# --- batch items ------------------------------------------------------------

def story_batch_item(lead, packets, comments: list[dict], card_id: str) -> dict:
    """One <= 5-batch story item for Gemini Web (kind "story").

    The ``text`` is the reading brief; ``khabri_comments`` carries the
    top-50 structured entries (packet ids included); ``source_url`` is
    the earliest receipt URL. A story with no Khabri 2.0 comments says
    so in the brief — it never borrows another creator's comments.
    """
    gaps = unanswered_gaps(comments)
    platforms = sorted({p.platform for p in packets})
    if comments:
        comments_note = (
            f"Khabri 2.0 comments in the store: {len(comments)} "
            f"(top 50 by likes attached); unanswered 'proof?/clip?' gaps: "
            f"{len(gaps)}."
        )
    else:
        comments_note = (
            "Khabri 2.0 comments in the store: none for this story — "
            "no comments attached, nothing substituted."
        )
    exhibits = exhibits_for_story(packets)
    if exhibits:
        exhibit_note = (
            f"Exhibits: {len(exhibits)} clip(s); timestamp: "
            f"{'; '.join(e['timestamp'] for e in exhibits)}."
        )
    else:
        exhibit_note = "Exhibits: none in the store (no clip/reel packet)."
    lines = [
        f"Story: {lead.title or lead.lead_id} (id {lead.lead_id})",
        f"Score: {lead.score} | SNR: {lead.signal_to_noise} | "
        f"packets: {len(packets)} | platforms: {', '.join(platforms) or '(none)'}",
        "",
        comments_note,
        exhibit_note,
        f"Launch card: {card_id}.json / .md (hook + exhibits + verbatim "
        f"text + sources, all traceable to packet ids).",
        "",
        "WHAT GEMINI WEB SHOULD DO: read the attached Khabri 2.0 "
        "comments (top 50 by likes) and the story packets, then say "
        "which unanswered 'proof?/clip?' gaps are real, what receipt "
        "would close each one, and whether the story is ready to cover. "
        "Do not guess — say what the packets show.",
    ]
    return {
        "item_id": lead.lead_id,
        "kind": "story",
        "text": "\n".join(lines),
        "source_url": lead.earliest_receipt_url or "",
        "khabri_comments": comments,
        "unanswered_gaps": gaps,
        "launch_card_id": card_id,
    }


# --- export runner ----------------------------------------------------------

def _load_state(out_dir: Path) -> dict:
    state_path = out_dir / STATE_FILENAME
    if not state_path.exists():
        return {"exported_lead_ids": []}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"exported_lead_ids": []}
    if not isinstance(state, dict):
        return {"exported_lead_ids": []}
    return state


def _save_state(out_dir: Path, exported: list[str]) -> None:
    from mittified_monitor.core.models import utcnow

    state_path = out_dir / STATE_FILENAME
    state_path.write_text(
        json.dumps(
            {"exported_lead_ids": sorted(set(exported)),
             "updated_at": utcnow()},
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )


def export_admitted_delta(
    base: str | None = None,
    out_dir: str | Path | None = None,
    lead_ids: list[str] | None = None,
    limit: int | None = None,
    include_exported: bool = False,
) -> dict:
    """Export admitted delta survivors: batches + launch cards.

    Reads only from ``base`` (default ``core.data_dir()``) and writes
    only under ``out_dir`` (default ``<base>/gemini_export``) — the
    store itself is never written. Returns a summary dict; stories that
    cannot be carded without inventing content are listed under
    ``skipped`` with the reason, and never fail the run.
    """
    from mittified_monitor.core.models import Lead

    base = base or data_dir()
    out = Path(out_dir) if out_dir is not None else Path(base) / "gemini_export"
    (out / BATCH_SUBDIR).mkdir(parents=True, exist_ok=True)
    (out / CARD_SUBDIR).mkdir(parents=True, exist_ok=True)

    lead_rows = _latest_rows(JsonlStore("leads", base=base), "lead_id")
    packet_rows = _latest_rows(JsonlStore("packets", base=base), "packet_id")
    packets_by_id = {}
    for pid, record in packet_rows.items():
        try:
            packets_by_id[pid] = from_dict(AssetPacket, record)
        except TypeError:
            continue
    video_handles = _khabri_video_handles(packets_by_id.values())
    cluster_packets = _resolve_lead_packets(base)

    leads: dict[str, Lead] = {}
    for lead_id, record in lead_rows.items():
        try:
            leads[lead_id] = from_dict(Lead, record)
        except TypeError:
            continue

    def _admitted(lead: Lead) -> str:
        if (lead.status or "").lower() == "quarantined":
            return "quarantined"
        if lead.blocked_reason:
            return f"blocked: {lead.blocked_reason}"
        return ""

    state = _load_state(out)
    already_exported = set(state.get("exported_lead_ids") or [])

    if lead_ids is not None:
        wanted = list(dict.fromkeys(str(lid) for lid in lead_ids))
        ordered = []
        skipped: list[dict] = []
        for lid in wanted:
            lead = leads.get(lid)
            if lead is None:
                skipped.append({"lead_id": lid, "reason": "not in leads.jsonl"})
                continue
            reason = _admitted(lead)
            if reason:
                skipped.append({"lead_id": lid, "reason": reason})
                continue
            ordered.append(lead)
    else:
        ordered = [lead for lead in leads.values() if not _admitted(lead)]
        ordered.sort(
            key=lambda l: (-float(l.score or 0.0),
                           l.earliest_receipt_at or "",
                           l.lead_id)
        )
        skipped = []
        if not include_exported:
            ordered = [l for l in ordered if l.lead_id not in already_exported]
        if limit is not None:
            ordered = ordered[: max(0, limit)]

    items: list[dict] = []
    batch_files: list[str] = []
    card_files: list[str] = []
    exported: list[str] = []
    stories_with_no_khabri_comments = 0
    stories_with_no_exhibits = 0
    khabri_comments_total = 0

    for lead in ordered:
        packets = _packets_for_lead(lead, packets_by_id, cluster_packets)
        comments = khabri_comments_for_story(packets, video_handles)
        try:
            record = build_launch_card_record(lead, packets, comments)
        except ValueError as exc:
            skipped.append({"lead_id": lead.lead_id, "reason": str(exc)})
            continue
        card_files.extend(
            write_card(record, out / CARD_SUBDIR).values()
        )
        items.append(
            story_batch_item(lead, packets, comments, record["card_id"])
        )
        exported.append(lead.lead_id)
        khabri_comments_total += len(comments)
        if not comments:
            stories_with_no_khabri_comments += 1
        if not record["exhibits"]:
            stories_with_no_exhibits += 1

    batches = (
        build_batches(items, kind="story", batch_prefix="gemini-delta")
        if items else []
    )
    for batch in batches:
        batch_files.extend(
            write_batch(batch, out / BATCH_SUBDIR).values()
        )

    if exported:
        _save_state(out, sorted(already_exported | set(exported)))

    return {
        "base": str(base),
        "out_dir": str(out),
        "stories_exported": len(exported),
        "exported_lead_ids": exported,
        "batches": len(batches),
        "batch_files": sorted(batch_files),
        "card_files": sorted(card_files),
        "khabri_comments_total": khabri_comments_total,
        "stories_with_no_khabri_comments": stories_with_no_khabri_comments,
        "stories_with_no_exhibits": stories_with_no_exhibits,
        "skipped": skipped,
    }


# --- CLI ---------------------------------------------------------------------

def main(argv: list[str] | None = None) -> dict:
    """CLI: ``python slices/s08_scoring/gemini_export.py --base ... --out ...``.

    Standalone entry point. Reads the store, writes batches + cards,
    prints the summary as JSON. Never writes to the store, never calls
    the pipeline, never touches the network.
    """
    parser = argparse.ArgumentParser(
        description="Export admitted delta survivors as Gemini Web "
        "<=5-item batches + 1D Launch Cards (export-only)."
    )
    parser.add_argument("--base", default=None,
                        help="store dir (default: core data_dir())")
    parser.add_argument("--out", default=None,
                        help="output dir (default: <base>/gemini_export)")
    parser.add_argument("--lead-ids", nargs="*", default=None,
                        help="export exactly these lead ids (must be admitted)")
    parser.add_argument("--limit", type=int, default=None,
                        help="cap the number of stories exported")
    parser.add_argument("--all", dest="include_exported", action="store_true",
                        help="re-export leads already in the watermark")
    args = parser.parse_args(argv)
    summary = export_admitted_delta(
        base=args.base,
        out_dir=args.out,
        lead_ids=args.lead_ids,
        limit=args.limit,
        include_exported=args.include_exported,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == "__main__":
    main()
