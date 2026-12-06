"""Live proof run for s06 comment analysis (phase 2).

Reads the REAL packets in ``data_live/packets.jsonl`` (413 packets:
youtube 30, news 253, podcasts 130) and runs the s06 detectors over
them. READ-ONLY on the live data dir — nothing is written there.

HONEST LABEL — read this before quoting any number below:
the live store holds NO comment text at all. RSS carries titles /
descriptions only (verified live 2026-12-06: the Khabri 2.0 channel
RSS fetch returned no comment content; a plain fetch of a real
YouTube watch page returned title + description + keywords and zero
comment text; an unauthenticated call to the commentThreads endpoint
returned HTTP 403). So every detector below runs over REAL packet
titles/descriptions, labelled ``input_kind="packet_text"`` — NOT
comment text. The numbers prove the detectors run end-to-end on real
live data and show what title-level signal exists; they prove
NOTHING about real comment sections. Real comment-level numbers
need either the YouTube Data API key (see youtube_api.py — key slot
empty) or a human Gemini Web read of a comment section (see
comment_gap.py).

Usage (from the project root, project venv):

    .venv/bin/python slices/s06_comments/live_proof.py [packets.jsonl]

Writes ``live_proof_report.json`` next to this script and prints a
summary. Exit code 0 when the run completed; the report itself
carries the (possibly zero) signal counts.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import importlib.util

_SLICE_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SLICE_DIR.parent.parent
sys.path.insert(0, str(_PROJECT_ROOT / "src"))
sys.path.insert(0, str(_SLICE_DIR.parent))

# Register this slice as the `s06_comments` package (same as tests/conftest.py)
# so its relative imports work when run as a script.
_spec = importlib.util.spec_from_file_location(
    "s06_comments", _SLICE_DIR / "__init__.py",
    submodule_search_locations=[str(_SLICE_DIR)])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["s06_comments"] = _pkg
_spec.loader.exec_module(_pkg)

from mittified_monitor.core.models import utcnow  # noqa: E402
from s06_comments.comment_models import Comment, CommentThread  # noqa: E402
from s06_comments.friction import verify_two_way_friction  # noqa: E402
from s06_comments.noise_pruning import (  # noqa: E402
    classify_comment, prune_comments)
from s06_comments.proof_requests import group_proof_requests  # noqa: E402
from s06_comments.temperature import tag_temperature  # noqa: E402

HONEST_ROUTE_EVIDENCE = {
    # Observed live 2026-12-06 by the phase-2 agent (see task report).
    "youtube_rss_comments": "NONE — live fetch of the Khabri 2.0 channel "
    "RSS (feeds/videos.xml?channel_id=UCud90kujwIuVfxWUhzegBrQ) returned "
    "no comment content; the native Atom feed carries title/link/date/"
    "thumbnail only.",
    "youtube_watch_page_text_fetch": "NONE — plain text fetch of "
    "https://www.youtube.com/watch?v=qSpcjOplmOQ returned title + "
    "description + keywords and zero comment text (comments load via "
    "JS/XHR).",
    "api_without_key": "HTTP 403 access denied — unauthenticated "
    "commentThreads request refused; a key is required.",
    "real_comment_text_available": False,
}


def load_packets(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def packet_to_comment(packet: dict, n: int) -> Comment:
    """One packet's real text as a stand-in Comment. The stand-in is
    labelled by the report's input_kind — never presented as a comment."""
    url = packet.get("source_url") or ""
    platform = (packet.get("platform") or packet.get("surface") or "").lower()
    return Comment(
        comment_id=f"packet-{n}",
        platform=platform if platform in (
            "youtube", "instagram", "x", "facebook", "tiktok", "news") else "news",
        post_url=url,
        post_id=url.rsplit("/", 1)[-1][:32],
        author_handle=packet.get("creator_handle") or "",
        text=packet.get("text") or "",
        created_at=packet.get("captured_at") or "",
        source="public",
    )


def run(packets_path: Path) -> dict:
    packets = load_packets(packets_path)
    comments = [packet_to_comment(p, n) for n, p in enumerate(packets)]
    surfaces = Counter(
        (p.get("platform") or p.get("surface") or "unknown") for p in packets)

    entities = sorted({(p.get("creator_handle") or "").strip()
                       for p in packets if (p.get("creator_handle") or "").strip()})

    # Task 49 spike phrases in real packet text.
    spike_hits: Counter = Counter()
    for c in comments:
        low = (c.text or "").lower()
        for phrase in ("views k liye", "views ke liye", "suboot", "saboot",
                       "fake", "scripted"):
            if phrase in low:
                spike_hits[phrase] += 1

    # Noise pruning per surface (task 55).
    kept_by_surface: dict[str, list] = {}
    dropped_by_surface: dict[str, list] = {}
    label_counts: Counter = Counter()
    for c in comments:
        label = classify_comment(c, entities)
        label_counts[label] += 1
    for surface in sorted(surfaces):
        surface_comments = [c for c, p in zip(comments, packets)
                            if (p.get("platform") or p.get("surface")) == surface]
        kept, dropped = prune_comments(surface_comments, entities)
        kept_by_surface[surface] = kept
        dropped_by_surface[surface] = dropped

    # Proof-request grouping (task 51): one 1-text thread per packet.
    threads = [
        CommentThread(thread_id=f"packet-thread-{n}", platform=c.platform,
                      post_url=c.post_url, post_id=c.post_id,
                      creator_handle=c.author_handle, comments=[c])
        for n, c in enumerate(comments)
    ]
    groups = group_proof_requests(threads)

    # Temperature per surface (task 58) from kept comments.
    temperature = {}
    for surface, kept in kept_by_surface.items():
        tag = tag_temperature(kept, entities)
        temperature[surface] = {
            "tag": tag.tag, "outrage": tag.outrage_score,
            "rivalry": tag.rivalry_score, "curiosity": tag.curiosity_score,
            "reason": tag.reason,
        }

    # Two-way friction (task 54): Mitti Fied vs KHABRI 2.0 sections.
    yt_comments = [c for c in comments if c.platform == "youtube"]
    side_a = [c for c in yt_comments
              if (c.author_handle or "").lower().startswith("mitti")]
    side_b = [c for c in yt_comments
              if "khabri" in (c.author_handle or "").lower()]
    friction = verify_two_way_friction(
        side_a, side_b, "Mitti Fied", "KHABRI 2.0")

    # -- diagnosis: WHY the label counts look the way they do --------------
    # The comment classifier was built for comment text, not headlines.
    # Two artifacts dominate when it runs over packet titles:
    # (a) "rival" fires on any entity substring: news headlines carry
    #     their outlet name ("- Dawn", "YouTube") so 222/224 rival
    #     labels are outlet-name substrings, not rival-naming;
    # (b) "accusation" fires on the substring "drama": YouTube titles
    #     are hashtag soup ("#pakistanidrama") so most YouTube
    #     "accusation" labels are the hashtag, not an accusation.
    # These counts are reported AND diagnosed — the diagnosis is the
    # finding, not a footnote to hide it.
    import re as _re
    _handle_re = _re.compile(r"@[\w.]{2,}")
    rival_via_at = 0
    rival_via_substring_only = 0
    accusation_via_drama_tag = 0
    accusation_other = 0
    for c in comments:
        low = (c.text or "").lower()
        if classify_comment(c, entities) == "rival":
            if _handle_re.search(c.text or ""):
                rival_via_at += 1
            else:
                rival_via_substring_only += 1
        if classify_comment(c, entities) == "accusation":
            if "#pakistanidrama" in low or "#drama" in low:
                accusation_via_drama_tag += 1
            else:
                accusation_other += 1
    diagnosis = {
        "rival_label_artifact": (
            f"{rival_via_substring_only}/{label_counts.get('rival', 0)} "
            "'rival' labels come from an entity substring (outlet name "
            "in a headline, e.g. '- Dawn', 'YouTube'), not from a "
            "comment naming a rival; only "
            f"{rival_via_at} come from an @-mention. On real comment "
            "text this artifact disappears (comments rarely carry the "
            "outlet name)."),
        "rival_via_at_mention": rival_via_at,
        "rival_via_entity_substring_only": rival_via_substring_only,
        "accusation_label_artifact": (
            f"{accusation_via_drama_tag}/{label_counts.get('accusation', 0)} "
            "'accusation' labels come from the '#pakistanidrama' hashtag "
            "matching the 'drama' accusation substring; only "
            f"{accusation_other} come from other accusation words "
            "(EXPOSED / SCRIPTED / Fraud / Fixing / lies / Scam in "
            "titles). The YouTube 'outrage' temperature tag is therefore "
            "a hashtag artifact, not measured audience outrage."),
        "accusation_via_drama_hashtag": accusation_via_drama_tag,
        "accusation_other_words": accusation_other,
        "genuine_title_level_findings": [
            "proof-request groups: 0 — no repeated proof demand "
            "('suboot dikhao', 'full clip?') appears in any of the 413 "
            "packet titles/descriptions.",
            "task-49 spike phrases in packet text: only 'scripted' x1 "
            "(a 'SCRIPTED?' video title); 'views k liye', 'suboot', "
            "'saboot', 'fake' x0.",
            "two-way friction Mitti Fied vs KHABRI 2.0: UNVERIFIED with "
            "0 targeting comments on both sides — correct, since no "
            "comment text exists to target with.",
        ],
    }

    report = {
        "generated_at": utcnow(),
        "input_kind": "packet_text_NOT_comment_text",
        "input_warning": "Live store holds NO comment text (see "
        "honest_route_evidence). All detector outputs below ran over "
        "REAL packet titles/descriptions — title-level signal only.",
        "packets_path": str(packets_path),
        "packet_count": len(packets),
        "packets_by_surface": dict(surfaces),
        "entities_seen": entities,
        "honest_route_evidence": HONEST_ROUTE_EVIDENCE,
        "task49_spike_phrases_in_packet_text": dict(spike_hits),
        "classification_labels": dict(label_counts),
        "diagnosis": diagnosis,
        "kept_signal_by_surface": {
            s: len(k) for s, k in kept_by_surface.items()},
        "dropped_noise_by_surface": {
            s: len(d) for s, d in dropped_by_surface.items()},
        "proof_request_groups": [
            {"signature": g.signature, "count": g.count,
             "brewing_score": g.brewing_score, "unanswered": g.unanswered,
             "platforms": g.platforms}
            for g in groups
        ],
        "temperature_by_surface": temperature,
        "friction_mitti_vs_khabri": {
            "verdict": friction.verdict,
            "side_a_targeting": friction.side_a_targeting,
            "side_b_targeting": friction.side_b_targeting,
            "blocked_reason": friction.blocked_reason,
        },
        "real_comment_text_available": False,
        "what_would_unlock_comment_numbers": (
            "1) YouTube Data API key (youtube_api.py — $0, key slot "
            "empty, setup steps in KEY_SETUP_STEPS); 2) a human Gemini "
            "Web first-50 read of a real comment section via "
            "comment_gap.py batches."),
    }
    return report


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent.parent
    default = root / "data_live" / "packets.jsonl"
    packets_path = Path(argv[1]) if len(argv) > 1 else default
    report = run(packets_path)
    out = Path(__file__).resolve().parent / "live_proof_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"packets: {report['packet_count']} "
          f"{report['packets_by_surface']}")
    print(f"labels: {report['classification_labels']}")
    print(f"kept signal: {report['kept_signal_by_surface']}")
    print(f"dropped noise: {report['dropped_noise_by_surface']}")
    print(f"spike phrases in packet text: "
          f"{report['task49_spike_phrases_in_packet_text']}")
    print(f"proof-request groups: {len(report['proof_request_groups'])}")
    temp_bits = ", ".join(
        f"{s}: {t['tag']}" for s, t in report["temperature_by_surface"].items())
    print(f"temperature: {{ {temp_bits} }}")
    print(f"friction Mitti Fied vs KHABRI 2.0: "
          f"{report['friction_mitti_vs_khabri']['verdict']} — "
          f"{report['friction_mitti_vs_khabri']['blocked_reason']}")
    print(f"real comment text available: "
          f"{report['real_comment_text_available']}")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
