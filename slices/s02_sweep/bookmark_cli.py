"""Human-side bookmark queue CLI (SOP tasks 4, 12, 99).

Login-walled surfaces (Instagram, X, Facebook) are NEVER scraped and
never logged into by code. The human operator pastes a public post URL
into this queue by hand, the pipeline picks it up, and the scoring stage
exports it as a <= 5-item Gemini Web batch for the human to read in
their own browser (see s08_scoring.gemini_batch.bookmark_item and
HUMAN_WORKFLOW.md at the project root).

Run from the project root (or anywhere — the script bootstraps its own
sys.path from its location):

    python slices/s02_sweep/bookmark_cli.py enqueue --url <URL> \\
        --handle <handle> --surface instagram --reason "login wall"

    python slices/s02_sweep/bookmark_cli.py list
    python slices/s02_sweep/bookmark_cli.py resolve --item-id bm-00000001 \\
        --note "read in Gemini Web, nothing new"
    python slices/s02_sweep/bookmark_cli.py record --item-id bm-00000001 \\
        --verdict confirmed --summary "Ducky replied to Rajab on ..." \\
        --submitted-by zubair

Data dir: --base, else the MITTIFIED_DATA env var, else the app default
(core.models.data_dir). Nothing here touches the network, a login, or a
session: it only appends rows to bookmark_queue.jsonl (enqueue/resolve)
or records a Gemini Web finding (record, via s08).
"""

from __future__ import annotations

import argparse
import os
import sys

# Bootstrap sys.path so the CLI works as a plain script from anywhere:
# <root>/slices/s02_sweep/bookmark_cli.py -> root = dirname x3.
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (os.path.join(_ROOT, "src"), os.path.join(_ROOT, "slices"),
           os.path.dirname(os.path.abspath(__file__))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:  # top-level import (script run, or pytest with slice dir on path)
    from fallback import BookmarkQueue
except ImportError:  # package import (s02_sweep.bookmark_cli)
    from .fallback import BookmarkQueue

#: Surfaces the bookmark queue accepts. The three walled ones are the
#: point of this CLI (Instagram, X, Facebook); the rest are accepted so
#: a human can also queue a post from a surface whose collector failed.
SURFACES = ("youtube", "instagram", "news", "x", "facebook", "tiktok",
            "reddit", "podcasts")

#: The login-walled surfaces: no collector may ever touch these directly.
WALLED_SURFACES = ("instagram", "x", "facebook")


def validate_bookmark(url: str, handle: str, surface: str,
                      reason: str) -> None:
    """Refuse a bookmark that cannot be acted on. Raises ValueError."""
    if not (url or "").strip().startswith(("http://", "https://")):
        raise ValueError(
            f"bookmark url must start with http:// or https://, got {url!r}")
    if not (handle or "").strip():
        raise ValueError("bookmark handle must be non-empty (who posted it)")
    if (surface or "").strip().lower() not in SURFACES:
        raise ValueError(
            f"unknown surface {surface!r}; expected one of {', '.join(SURFACES)}")
    if not (reason or "").strip():
        raise ValueError("bookmark reason must be non-empty (why queue it)")


def enqueue_bookmark(base: str | None, url: str, handle: str, surface: str,
                     reason: str) -> dict:
    """Validate and append one bookmark. Returns the stored item."""
    validate_bookmark(url, handle, surface, reason)
    return BookmarkQueue(base=base).enqueue(
        url.strip(), handle.strip(), surface.strip().lower(), reason.strip())


def list_open(base: str | None) -> list[dict]:
    """Open (unresolved) bookmarks, oldest first."""
    return BookmarkQueue(base=base).open_items()


def resolve_bookmark(base: str | None, item_id: str, note: str = "") -> None:
    """Mark one bookmark resolved (append-only resolution record)."""
    BookmarkQueue(base=base).resolve(item_id, note=note)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bookmark_cli",
        description="Human-side bookmark queue for login-walled surfaces.")
    parser.add_argument("--base", default=None,
                        help="data dir (default: MITTIFIED_DATA or app default)")
    sub = parser.add_subparsers(dest="command", required=True)

    enq = sub.add_parser("enqueue", help="queue a public post URL by hand")
    enq.add_argument("--url", required=True, help="public post URL")
    enq.add_argument("--handle", required=True,
                     help="who posted it (handle / page name)")
    enq.add_argument("--surface", required=True,
                     help=f"one of: {', '.join(SURFACES)}")
    enq.add_argument("--reason", required=True,
                     help="why this post needs a human read, e.g. 'login wall'")

    sub.add_parser("list", help="show open (unresolved) bookmarks")

    res = sub.add_parser("resolve", help="mark a bookmark checked")
    res.add_argument("--item-id", required=True)
    res.add_argument("--note", default="", help="what the check found")

    rec = sub.add_parser(
        "record",
        help="record what Gemini Web found for a bookmarked post; "
             "a 'confirmed' verdict also writes a human-reading packet "
             "so the next pipeline run can gate it into a lead")
    rec.add_argument("--item-id", required=True)
    rec.add_argument("--verdict", required=True,
                     choices=["confirmed", "unconfirmed", "dead",
                              "not_a_story"],
                     help="confirmed: real post, worth tracking; "
                          "unconfirmed: could not verify; "
                          "dead: post deleted / unavailable; "
                          "not_a_story: read it, nothing there")
    rec.add_argument("--summary", required=True,
                     help="what the post actually says, in your own words "
                          "(what Gemini Web showed you)")
    rec.add_argument("--submitted-by", required=True,
                     help="who read it (provenance, task 59)")
    rec.add_argument("--receipt", action="append", default=[],
                     help="URL of a receipt inside the post (repeatable)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "enqueue":
            item = enqueue_bookmark(args.base, args.url, args.handle,
                                    args.surface, args.reason)
            print(f"queued {item['item_id']} [{item['surface']}] "
                  f"{item['url']} (handle {item['handle']})")
        elif args.command == "list":
            items = list_open(args.base)
            if not items:
                print("no open bookmarks")
            for item in items:
                print(f"{item['item_id']} [{item['surface']}] "
                      f"{item['handle']} {item['url']} — {item['reason']}")
        elif args.command == "resolve":
            resolve_bookmark(args.base, args.item_id, args.note)
            print(f"resolved {args.item_id}")
        elif args.command == "record":
            # Lazy import: recording a finding is s08's job; the enqueue /
            # list / resolve commands must work without it.
            from s08_scoring.gemini_findings import record_gemini_finding

            result = record_gemini_finding(
                base=args.base, item_id=args.item_id, verdict=args.verdict,
                summary=args.summary, submitted_by=args.submitted_by,
                receipts=args.receipt)
            print(f"recorded finding for {args.item_id} "
                  f"(verdict {args.verdict})")
            if result.get("packet_id"):
                print(f"human-reading packet written: "
                      f"{result['packet_id']} — next pipeline run gates it")
            else:
                print("no packet written (verdict is not 'confirmed'); "
                      "bookmark resolved")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
