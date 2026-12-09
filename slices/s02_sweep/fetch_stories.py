"""Instagram story downloader CLI — put in a username, get every live
story right now, downloaded.

Uses the repo's own proven session chain
(``slices/s02_sweep/stories.py``: mobile reels_media -> Polaris ->
legacy query_hash) with the logged-in session file — the same chain
the sweep uses. It never logs in, never creates an account, and
never touches the session file (read-only). No mocks on the live
path: a session that is refused/expired stops the run with a plain
message, and a handle with zero live stories prints that as a real
result, not an error.

Run from the project root (or anywhere — the script bootstraps its
own sys.path from its location):

    .venv/bin/python slices/s02_sweep/fetch_stories.py duckybhai
    .venv/bin/python slices/s02_sweep/fetch_stories.py duckybhai \\
        mittified --out data_live/stories

Downloads land in ``<out>/<YYYY-MM-DD>/<handle>/`` with one file
per story item plus a ``manifest.json`` for the handle. The session
defaults to ``<data dir>/sessions/storage_state.json`` (``--session``
overrides it); the data dir defaults to MITTIFIED_DATA, else the
repo's ``data_live/`` when it exists, else the app default.
"""

from __future__ import annotations

import argparse
import configparser
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

# Bootstrap sys.path so the CLI works as a plain script from anywhere:
# <root>/slices/s02_sweep/fetch_stories.py -> root = dirname x3.
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _p in (os.path.join(_ROOT, "src"), os.path.join(_ROOT, "slices"),
           os.path.dirname(os.path.abspath(__file__))):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:  # top-level import (script run, or pytest with slice dir on path)
    from instagram import InstaloaderLoader
    from sessions import (SessionFileError, load_session_state,
                          session_state_from_config)
    from stories import (_RealStoriesLoader, _load_userid_cache,
                         _userid_cache_path)
except ImportError:  # package import (s02_sweep.fetch_stories)
    from s02_sweep.instagram import InstaloaderLoader
    from s02_sweep.sessions import (SessionFileError, load_session_state,
                                    session_state_from_config)
    from s02_sweep.stories import (_RealStoriesLoader, _load_userid_cache,
                                   _userid_cache_path)

# Exception names that stop the whole run (session refused / pushed
# back). Matched by NAME, not identity — same convention as the
# stories adapter, so fakes work in tests.
_STOP_EXCEPTION_NAMES = frozenset({
    "LoginRequiredException",
    "TooManyRequestsException",
    "SessionHaltError",
})

_DOWNLOAD_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")

_CHUNK_SIZE = 65536


def resolve_data_dir(cli_value: str | None) -> str:
    """Data dir: --data-dir, else MITTIFIED_DATA, else the repo's
    data_live/ when it exists, else the app default."""
    if cli_value:
        return os.path.abspath(cli_value)
    env = os.environ.get("MITTIFIED_DATA", "").strip()
    if env:
        return os.path.abspath(env)
    repo_data_live = os.path.join(_ROOT, "data_live")
    if os.path.isdir(repo_data_live):
        return repo_data_live
    try:
        from mittified_monitor.core.models import data_dir

        return data_dir()
    except Exception:
        return os.path.abspath("data_live")


def resolve_session(data_dir: str, cli_value: str | None):
    """Loaded SessionState, or None when no session file is present.

    An explicit --session path that is missing or broken raises
    (FileNotFoundError / SessionFileError) — a broken session file
    can never silently degrade to anonymous. A config.ini in the
    data dir is honoured when it sets [sessions] storage_state.
    """
    if cli_value:
        return load_session_state(cli_value)
    cfg = None
    ini = os.path.join(data_dir, "config.ini")
    if os.path.isfile(ini):
        cfg = configparser.ConfigParser()
        cfg.read(ini, encoding="utf-8")
    return session_state_from_config(cfg, data_dir)


def _instagrapi_client(session_state):
    """instagrapi Client logged in with OUR OWN sessionid cookie.

    Returns None when there is no sessionid cookie to log in with.
    The client is built lazily — only on a userid-cache miss — so a
    fully cached roster never imports instagrapi at all.
    """
    from instagrapi import Client

    sessionid = next(
        (c.value for c in session_state.cookies
         if c.name == "sessionid" and c.value),
        None)
    if not sessionid:
        return None
    client = Client()
    client.login_by_sessionid(sessionid)
    return client


def resolve_userid(loader, session_state, handle: str,
                   client_factory=_instagrapi_client):
    """(userid, is_private, source) for a handle.

    Cache first, instagrapi second (exact-username confirmation),
    the loader's own fallbacks last. A cache miss that instagrapi
    resolves is written back through the loader's _remember_userid
    (viewer-id guard + persist), so the next run hits the cache.
    """
    handle = handle.lstrip("@").strip()
    cache = _load_userid_cache(_userid_cache_path(session_state))
    hit = cache.get(handle.lower())
    if hit is not None:
        return str(hit["userid"]), bool(hit.get("is_private", False)), \
            "cache"
    client = None
    try:
        client = client_factory(session_state)
    except Exception:
        client = None
    if client is not None:
        try:
            uid = client.user_id_from_username(handle)
            info = client.user_info(uid)
            if str(getattr(info, "username", "") or "").lower() \
                    == handle.lower():
                loader._remember_userid(handle, str(uid))
                return str(uid), False, "instagrapi"
        except Exception:
            pass
    profile = loader.profile(handle)
    return (str(getattr(profile, "userid", "")),
            bool(getattr(profile, "is_private", False)), "loader")


def _default_http_get(url: str, timeout: int = 30):
    """Plain GET for a story CDN URL (no auth — fbcdn URLs are
    self-contained)."""
    import requests

    return requests.get(url, headers={"User-Agent": _DOWNLOAD_USER_AGENT},
                        timeout=timeout, stream=True)


def _extension_for(item, url: str, content_type: str) -> str:
    """File extension for a downloaded item: the URL's suffix when
    it is a known media suffix, else the response Content-Type,
    else the item kind."""
    ext = os.path.splitext(urlsplit(url).path)[1].lower().lstrip(".")
    if ext in ("jpg", "jpeg", "png", "mp4", "mov", "webp"):
        return "jpg" if ext == "jpeg" else ext
    ctype = (content_type or "").lower()
    if "video/mp4" in ctype or "video/" in ctype:
        return "mp4"
    if "image/png" in ctype:
        return "png"
    if "image/webp" in ctype:
        return "webp"
    if "image/" in ctype:
        return "jpg"
    return "mp4" if getattr(item, "is_video", False) else "jpg"


def _taken_stamp(item) -> str:
    taken = getattr(item, "date_utc", None)
    if isinstance(taken, datetime):
        return taken.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return "notimestamp"


def download_item(item, dest_dir: Path, http_get=_default_http_get):
    """Download one story item's media into dest_dir.

    Returns (filename, size_bytes) on success, or None when the
    item carries no usable media URL (reported as skipped by the
    caller, never an error). A failed HTTP fetch raises — the
    caller records it per item and moves on.
    """
    url = str(getattr(item, "media_url", "") or "").strip()
    if not url:
        alt = getattr(item, "url", "")
        if isinstance(alt, str):
            url = alt.strip()
    if not url:
        return None
    media_id = str(getattr(item, "mediaid", "") or "").strip()
    ext = ""
    with http_get(url) as resp:
        status = getattr(resp, "status_code", 200)
        if status != 200:
            raise RuntimeError(f"HTTP {status} for {url}")
        ext = _extension_for(
            item, url, (getattr(resp, "headers", {}) or {}).get(
                "Content-Type", ""))
        filename = f"{_taken_stamp(item)}_{media_id or 'noid'}.{ext}"
        target = dest_dir / filename
        size = 0
        with open(target, "wb") as fh:
            for chunk in resp.iter_content(_CHUNK_SIZE):
                if not chunk:
                    continue
                fh.write(chunk)
                size += len(chunk)
    return filename, size


def _iso(value) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return ""


def fetch_handle(loader, session_state, handle: str, out_root: str,
                 http_get=_default_http_get,
                 date_str: str | None = None) -> dict:
    """Fetch + download one handle's currently live stories.

    Returns a summary dict (handle, userid, source, story/image/
    video counts, downloaded files + sizes, skipped items, out dir,
    total bytes, error). Login-refusal / halt exceptions propagate
    — they stop the whole run. Any other failure is recorded in
    ``error`` and the handle is skipped, never fatal.
    """
    handle = handle.lstrip("@").strip()
    day = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    dest = Path(out_root) / day / handle
    summary = {
        "handle": handle, "userid": "", "source": "",
        "stories": 0, "images": 0, "videos": 0,
        "downloaded": [], "skipped": [], "out_dir": str(dest),
        "total_bytes": 0, "error": "",
    }
    userid, is_private, source = resolve_userid(
        loader, session_state, handle)
    summary["userid"] = userid
    summary["source"] = source
    if is_private:
        summary["error"] = "private profile — stories not collected"
        return summary
    stories = loader.get_stories([userid])
    items = []
    for story in stories or []:
        for item in story.get_items():
            items.append(item)
    summary["stories"] = len(items)
    summary["images"] = sum(
        1 for it in items if not getattr(it, "is_video", False))
    summary["videos"] = sum(
        1 for it in items if getattr(it, "is_video", False))
    if not items:
        return summary
    dest.mkdir(parents=True, exist_ok=True)
    for item in items:
        media_id = str(getattr(item, "mediaid", "") or "")
        kind = "video" if getattr(item, "is_video", False) else "image"
        try:
            got = download_item(item, dest, http_get=http_get)
        except Exception as exc:
            summary["skipped"].append({
                "media_id": media_id, "kind": kind,
                "reason": f"{type(exc).__name__}: {exc}",
            })
            continue
        if got is None:
            summary["skipped"].append({
                "media_id": media_id, "kind": kind,
                "reason": "no media URL in story item",
            })
            continue
        filename, size = got
        summary["downloaded"].append({
            "media_id": media_id, "kind": kind, "filename": filename,
            "size_bytes": size,
            "published": _iso(getattr(item, "date_utc", None)),
            "expires_at": _iso(getattr(item, "expiring_utc", None)),
            "source_url": (f"https://www.instagram.com/stories/"
                           f"{handle}/{media_id}/"),
        })
        summary["total_bytes"] += size
    with open(dest / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump({
            "handle": handle, "userid": userid,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "stories": summary["stories"],
            "images": summary["images"], "videos": summary["videos"],
            "downloaded": summary["downloaded"],
            "skipped": summary["skipped"],
            "total_bytes": summary["total_bytes"],
        }, fh, indent=2)
    return summary


def format_bytes(n: int) -> str:
    """123 -> '123 B'; 1234 -> '1.2 KB'; 1234567 -> '1.2 MB'."""
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" \
                else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def print_summary(summary: dict) -> None:
    """One handle's result in plain words."""
    handle = summary["handle"]
    if summary["error"]:
        print(f"@{handle}: {summary['error']}")
        return
    if summary["stories"] == 0:
        print(f"@{handle}: no live stories right now")
        return
    print(f"@{handle}: {summary['stories']} live "
          f"{'story' if summary['stories'] == 1 else 'stories'} "
          f"({summary['videos']} video, {summary['images']} image) "
          f"-> {summary['out_dir']}")
    for entry in summary["downloaded"]:
        print(f"  {entry['filename']} "
              f"({format_bytes(entry['size_bytes'])})")
    for skipped in summary["skipped"]:
        print(f"  skipped {skipped['media_id'] or 'unknown'} "
              f"({skipped['kind']}): {skipped['reason']}")
    print(f"  total {format_bytes(summary['total_bytes'])}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fetch_stories",
        description="Download every currently live Instagram story "
                    "for one or more usernames, using the logged-in "
                    "session file (read-only).")
    parser.add_argument("usernames", nargs="+",
                        help="Instagram handle(s), with or without @")
    parser.add_argument("--out", default=None,
                        help="download root (default: "
                             "<data dir>/stories)")
    parser.add_argument("--session", default=None,
                        help="storage_state.json path (default: "
                             "<data dir>/sessions/storage_state.json)")
    parser.add_argument("--data-dir", default=None,
                        help="data dir (default: MITTIFIED_DATA, else "
                             "the repo's data_live/, else app default)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    data_dir = resolve_data_dir(args.data_dir)
    out_root = args.out or os.path.join(data_dir, "stories")
    try:
        session_state = resolve_session(data_dir, args.session)
    except FileNotFoundError as exc:
        print(f"error: session file not found: {exc}", file=sys.stderr)
        return 2
    except SessionFileError as exc:
        print(f"error: session file unusable: {exc}", file=sys.stderr)
        return 2
    if session_state is None:
        print("error: no session file — stories need a logged-in "
              "session; create one (see slices/s02_sweep/sessions.py) "
              "or pass --session <storage_state.json>",
              file=sys.stderr)
        return 2
    loader = _RealStoriesLoader(InstaloaderLoader(),
                                session_state=session_state)
    try:
        loader.apply_session()
    except SessionFileError as exc:
        print(f"error: session file unusable: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"error: session could not be applied: "
              f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    total_stories = 0
    total_files = 0
    for handle in args.usernames:
        try:
            summary = fetch_handle(loader, session_state, handle,
                                   out_root)
        except Exception as exc:
            if type(exc).__name__ in _STOP_EXCEPTION_NAMES:
                print(f"stopped: {type(exc).__name__}: {exc}",
                      file=sys.stderr)
                return 1
            print(f"@{handle.lstrip('@')}: "
                  f"{type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        print_summary(summary)
        total_stories += summary["stories"]
        total_files += len(summary["downloaded"])
    print(f"done: {len(args.usernames)} handle(s), "
          f"{total_stories} live "
          f"{'story' if total_stories == 1 else 'stories'}, "
          f"{total_files} downloaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
