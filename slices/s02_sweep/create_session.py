#!/usr/bin/env python3
"""Create the isolated read-only session file for IG/FB stories.

ONE-TIME HUMAN STEP (Bushra's pick, 2026-12-06): the sweep needs a
logged-in session for Instagram and Facebook stories — an isolated,
read-only ``storage_state.json`` from a ONE-TIME human login on a
DEDICATED account. This script is the mechanism that turns that
logged-in browser into the file. Run it on a machine with a display:

    python slices/s02_sweep/create_session.py

It opens a headed browser window. Log in to Instagram (and Facebook)
in that window with the DEDICATED account — never a personal login,
never Zubair's real YouTube / AdSense / Meta / Google logins (SOP
task 3). The script only watches for the session cookie
(``sessionid`` on instagram.com, ``c_user`` on facebook.com); it
never sees, asks for, or stores any username or password — there is
no credential anywhere in this file, in its arguments, or in its
output. When a site's session cookie appears, the script moves on;
at the end it saves the browser context's storage state to
``<data dir>/sessions/storage_state.json`` (``[sessions]
storage_state`` in config.ini) and verifies the file loads with the
sweep's own loader. The sweep only ever READS that file and never
writes it back.

What this script does NOT do: it never logs in by itself, never
creates an account, never retries a failed login, never touches
anti-detect / proxy / rotation of any kind. If a login fails or the
site shows a captcha, close the window and try again later by hand
— the script exits without writing a file for that site.

Exit codes: 0 = at least one site logged in and the file saved +
verified; 2 = no site logged in within the timeout (nothing
written); 3 = the browser library is not installed (install it,
then re-run — see the error message).
"""

from __future__ import annotations

import argparse
import os
import sys
import time

# The browser library is imported LAZILY inside main() (same pattern
# as sessions.SessionBrowser): the packaging test forbids a static
# browser import in any slice module, and this script must stay
# importable (for its unit tests) on machines without the library.

# site -> (session cookie name, cookie domain suffix)
SESSION_COOKIES = {
    "instagram": ("sessionid", "instagram.com"),
    "facebook": ("c_user", "facebook.com"),
}

SITE_URLS = {
    "instagram": "https://www.instagram.com/",
    "facebook": "https://www.facebook.com/",
}

DEFAULT_TIMEOUT_MINUTES = 10


def default_data_dir() -> str:
    """The sweep's data dir: MITTIFIED_DATA, else the platform default."""
    return os.environ.get(
        "MITTIFIED_DATA",
        os.path.join(os.environ.get("LOCALAPPDATA",
                                    os.path.expanduser("~")),
                     "MittifiedMonitor"))


def default_session_path(data_dir: str | None = None) -> str:
    """Default isolated session path: ``<data dir>/sessions/`` + file."""
    base = data_dir or default_data_dir()
    return os.path.join(base, "sessions", "storage_state.json")


def site_logged_in(cookies, site: str) -> bool:
    """True when the cookie list carries `site`'s session cookie.

    ``cookies`` is a list of cookie dicts (name + domain), as returned
    by a browser context's ``cookies()``. Pure function, no browser
    needed — the unit tests cover it with fake cookie lists.
    """
    name, domain = SESSION_COOKIES[site]
    for cookie in cookies or []:
        if not isinstance(cookie, dict):
            continue
        cname = str(cookie.get("name") or "")
        cdom = str(cookie.get("domain") or "").lstrip(".").lower()
        if cname == name and (cdom == domain or cdom.endswith("." + domain)):
            return True
    return False


def save_storage_state(context, path: str) -> int:
    """Save a logged-in context's storage state to `path` and verify it.

    Creates the parent dir, calls ``context.storage_state(path=...)``,
    then loads the file back through the sweep's own
    :func:`sessions.load_session_state` so a bad file is caught here,
    not at sweep time. Returns the number of cookies in the saved
    file. Raises whatever the save or the load raises — a failure is
    loud, never a silent half-written file.
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    if os.path.exists(path):
        backup = path + ".bak"
        os.replace(path, backup)
        print(f"existing session file backed up to {backup}")
    context.storage_state(path=path)
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    from sessions import load_session_state

    state = load_session_state(path)
    return len(state.cookies)


def wait_for_login(context, site: str, timeout_s: float,
                   poll_s: float = 5.0, sleep=time.sleep) -> bool:
    """Wait until `site`'s session cookie appears (or the timeout).

    Polls ``context.cookies()`` every `poll_s` seconds. Returns True
    the moment the session cookie is present, False on timeout. The
    human logs in by hand in the browser window meanwhile — this
    function never types, clicks, or fills anything.
    """
    deadline = time.monotonic() + max(0.0, timeout_s)
    while True:
        try:
            cookies = context.cookies()
        except Exception:
            cookies = []
        if site_logged_in(cookies, site):
            return True
        if time.monotonic() >= deadline:
            return False
        sleep(min(poll_s, max(0.0, deadline - time.monotonic())))


def _load_browser_library():
    """The browser library's sync API, imported lazily.

    Raises ImportError with install instructions when it is missing
    (the library is deliberately NOT in requirements.txt).
    """
    try:
        import importlib

        return importlib.import_module(
            "playwright.sync_api").sync_playwright
    except ImportError as exc:
        raise ImportError(
            "the browser library is not installed: run "
            "`pip install playwright` then "
            "`playwright install chromium`, and re-run this script"
        ) from exc


def create_session(sites, data_dir: str | None = None,
                   timeout_minutes: float = DEFAULT_TIMEOUT_MINUTES,
                   storage_state_path: str | None = None,
                   sleep=time.sleep) -> dict:
    """Run the one-time login flow; return {site: logged_in}.

    Opens ONE headed browser context, visits each site in turn, and
    waits for the human to log in (see module docstring). When at
    least one site is logged in, saves the context's storage state
    to the configured path and verifies it. Returns a per-site
    logged-in map; the caller decides the exit code. No credential
    is ever read, printed, or stored here.
    """
    unknown = [s for s in sites if s not in SESSION_COOKIES]
    if unknown:
        raise ValueError(f"unknown site(s): {', '.join(unknown)} "
                         f"(supported: {', '.join(SESSION_COOKIES)})")
    sync_playwright = _load_browser_library()
    target = storage_state_path or default_session_path(data_dir)
    if storage_state_path and not os.path.isabs(storage_state_path):
        target = os.path.join(data_dir or default_data_dir(),
                              storage_state_path)
    logged_in: dict[str, bool] = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            context = browser.new_context()
            try:
                for site in sites:
                    page = context.new_page()
                    print(f"[{site}] opening {SITE_URLS[site]} — log in "
                          "in the browser window with the DEDICATED "
                          "account (this script never sees your login).")
                    page.goto(SITE_URLS[site],
                              wait_until="domcontentloaded")
                    ok = wait_for_login(
                        context, site,
                        timeout_s=timeout_minutes * 60.0, sleep=sleep)
                    logged_in[site] = ok
                    print(f"[{site}] "
                          + ("logged in — session cookie seen."
                             if ok else
                             "NOT logged in within the timeout — "
                             "skipping this site."))
                    try:
                        page.close()
                    except Exception:
                        pass
            finally:
                if any(logged_in.values()):
                    count = save_storage_state(context, target)
                    print(f"saved {count} cookies to {target}")
                    print("verify: the sweep reads this file only — "
                          "never share it, never commit it.")
                else:
                    print("no site logged in — nothing written.")
        finally:
            browser.close()
    return logged_in


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="One-time human login -> isolated read-only "
                    "storage_state.json for IG/FB stories.")
    parser.add_argument(
        "--data-dir", default=None,
        help="data dir holding sessions/ (default: MITTIFIED_DATA or "
             "%LOCALAPPDATA%/MittifiedMonitor)")
    parser.add_argument(
        "--sites", default="instagram,facebook",
        help="comma-separated sites to log in to "
             "(default: instagram,facebook)")
    parser.add_argument(
        "--timeout-minutes", type=float,
        default=DEFAULT_TIMEOUT_MINUTES,
        help="minutes to wait for each site's login "
             "(default: %(default)s)")
    parser.add_argument(
        "--storage-state", default=None,
        help="session file path (absolute, or relative to the data "
             "dir; default: <data dir>/sessions/storage_state.json)")
    args = parser.parse_args(argv)
    sites = [s.strip().lower() for s in args.sites.split(",") if s.strip()]
    if not sites:
        print("no sites requested — nothing to do.")
        return 2
    try:
        logged_in = create_session(
            sites, data_dir=args.data_dir,
            timeout_minutes=args.timeout_minutes,
            storage_state_path=args.storage_state)
    except ImportError as exc:
        print(f"error: {exc}")
        return 3
    except ValueError as exc:
        print(f"error: {exc}")
        return 2
    if not any(logged_in.values()):
        print("no session created.")
        return 2
    missing = [s for s, ok in logged_in.items() if not ok]
    if missing:
        print(f"note: not logged in (still anonymous): "
              f"{', '.join(missing)}")
    print("done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
