"""Build first-50 comment-gap batches for Gemini Web (SOP tasks 65/78/96).

Human route: the app never sees the comments. This script only turns
video URLs the sweep already holds into <= 5-item paste-ready batches
(URL + per-video checklist from :mod:`s06_comments.comment_gap`).
The operator opens each URL in their own browser, reads the first 50
comments in Gemini Web, and records the answer with
:func:`comment_gap.record_human_gap_reading`.

Usage (from the project root, project venv):

    # Dry run over the live Khabri 2.0 videos (15 real video ids from
    # data_live/packets.jsonl — no comments held, URL + checklist only):
    .venv/bin/python slices/s06_comments/build_gap_batch.py \\
        --from-packets data_live/packets.jsonl --creator "KHABRI 2.0" \\
        --out-dir slices/s06_comments/gap_batches_dryrun

    # Explicit video ids (Khapri-covered by definition when they are
    # Khabri 2.0's own uploads; pass --dormant-khabri-yt for task 96):
    .venv/bin/python slices/s06_comments/build_gap_batch.py \\
        --video-ids tpoiZdayr_0 OEGqMbG6yGw --out-dir <data-dir>/gemini_batches

    # A video id may also be passed as --khabri-covered to mark a
    # non-Khabri video as already covered by Khabri (task 65).
    # Anything not covered/dormant is listed as skipped, never mined.

Writes ``<batch_id>.json`` + ``<batch_id>.md`` per batch (at most 5
items each) and prints the item/skip counts. Exit code 0 on success.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SLICE_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SLICE_DIR.parent.parent
sys.path.insert(0, str(_PROJECT_ROOT / "src"))
sys.path.insert(0, str(_SLICE_DIR.parent))

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "s06_comments", _SLICE_DIR / "__init__.py",
    submodule_search_locations=[str(_SLICE_DIR)])
_pkg = importlib.util.module_from_spec(_spec)
sys.modules["s06_comments"] = _pkg
_spec.loader.exec_module(_pkg)

from mittified_monitor.core.models import utcnow  # noqa: E402
from s06_comments.comment_gap import (  # noqa: E402
    build_gap_items, chunk_gap_items, gap_batch_markdown)
from s06_comments.comment_models import CommentThread  # noqa: E402
from s06_comments.youtube_api import video_id_from_url  # noqa: E402

_VIDEO_RE = re.compile(r"^[\w-]{11}$")


def _thread_for_video(video_id: str, creator_handle: str = "") -> CommentThread:
    """An empty thread: URL only, zero comments held (human route)."""
    return CommentThread(
        thread_id=f"gap-{video_id}",
        platform="youtube",
        post_url=f"https://www.youtube.com/watch?v={video_id}",
        post_id=video_id,
        creator_handle=creator_handle,
        comments=[],
    )


def _ids_from_packets(path: Path, creator: str) -> list[tuple[str, str]]:
    """(video_id, creator_handle) for one creator in a packets file."""
    seen: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        packet = json.loads(line)
        if (packet.get("platform") or "") != "youtube":
            continue
        if (packet.get("creator_handle") or "") != creator:
            continue
        try:
            video_id = video_id_from_url(packet.get("source_url") or "")
        except ValueError:
            continue
        seen.setdefault(video_id, packet.get("creator_handle") or "")
    return sorted(seen.items())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build first-50 comment-gap batches for Gemini Web.")
    parser.add_argument("--video-ids", nargs="*", default=[],
                        help="YouTube video ids to mine.")
    parser.add_argument("--from-packets", type=Path, default=None,
                        help="Packets JSONL to take video ids from.")
    parser.add_argument("--creator", default="",
                        help="With --from-packets: only this creator.")
    parser.add_argument("--khabri-covered", nargs="*", default=[],
                        help="Video ids Khabri 2.0 already covered (task 65).")
    parser.add_argument("--dormant-khabri-yt", nargs="*", default=[],
                        help="Dormant Khabri YT video ids (task 96).")
    parser.add_argument("--out-dir", type=Path, required=True,
                        help="Directory to write <batch_id>.json/.md into.")
    parser.add_argument("--batch-prefix", default="gemini-comment_gap",
                        help="Prefix for batch ids.")
    args = parser.parse_args(argv)

    entries: dict[str, str] = {}
    for video_id in args.video_ids:
        video_id = video_id.strip()
        if not _VIDEO_RE.match(video_id):
            parser.error(f"not a YouTube video id: {video_id!r}")
        entries.setdefault(video_id, "")
    if args.from_packets:
        if not args.creator:
            parser.error("--from-packets requires --creator")
        for video_id, handle in _ids_from_packets(args.from_packets, args.creator):
            entries.setdefault(video_id, handle)

    if not entries:
        print("no videos given: nothing to mine.")
        return 0

    # Videos taken from Khabri 2.0's own uploads are Khabri-covered by
    # definition (task 65: mine the gap in a story they published).
    covered = set(args.khabri_covered)
    if args.from_packets and args.creator.strip().upper().startswith("KHABRI"):
        covered |= set(entries)
    dormant = set(args.dormant_khabri_yt)

    threads = [_thread_for_video(v, h) for v, h in sorted(entries.items())]
    items, skipped = build_gap_items(
        threads, khabri_covered_ids=covered, dormant_khabri_yt_ids=dormant)
    chunks = chunk_gap_items(items)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for index, chunk in enumerate(chunks, start=1):
        batch_id = f"{args.batch_prefix}-{index:03d}"
        batch = {"batch_id": batch_id, "kind": "comment_gap",
                 "created_at": utcnow(), "items": chunk}
        (args.out_dir / f"{batch_id}.json").write_text(
            json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
        (args.out_dir / f"{batch_id}.md").write_text(
            gap_batch_markdown(batch_id, chunk), encoding="utf-8")
        print(f"{batch_id}: {len(chunk)} items -> {args.out_dir}")
    for skip in skipped:
        print(f"skipped {skip['video_id']}: {skip['reason']}")
    print(f"items: {len(items)} in {len(chunks)} batches; "
          f"skipped: {len(skipped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
