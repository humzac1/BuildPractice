"""Playwright persistent context.

One browser profile, logged in by hand once, reused for every run. Nothing here
forges cookies or bypasses a paywall — it drives a real browser that holds your
own Seeking Alpha session.
"""

import select
import sys
import time
from contextlib import contextmanager

from playwright.sync_api import sync_playwright

from .. import config
from .polite import BlockedError

LOGIN_URL = f"{config.SA_BASE}/login"
LOGIN_TIMEOUT_S = 10 * 60  # you may have to clear a captcha and 2FA
POLL_INTERVAL_S = 2.0

# Cookies that exist ONLY after a successful sign-in.
#
# CONFIRMED by observation, not inferred. A real sign-in on 2026-08-23 wrote all
# three of these at 01:56:14 (alongside user_nick, user_devices, u_voc,
# has_paid_subscription, ever_pro, gk_user_access, _sapi_session_id), expiring
# 2027-09-27. Do not re-litigate these names without new evidence.
#
# `machine_cookie` is deliberately absent: it is SA's anonymous device
# identifier. In the same profile it is timestamped 01:46:43 — ten minutes
# BEFORE the login. Treating it as a login marker made --login close its own
# window instantly and would have let a scrape run signed-out, tagging every
# article access="preview". Anything added here must be absent before login.
#
# `user_remember_token` is HttpOnly, which is why has_session() must read
# through context.cookies() and not document.cookie.
SESSION_COOKIES = ("user_id", "user_remember_token", "sapu")


@contextmanager
def browser_context(headless: bool = False):
    """Yield a persistent Chromium context rooted at ``.browser-profile/``.

    Headed by default — SA's bot detection is noticeably harsher on headless.
    """
    config.PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(config.PROFILE_DIR),
            headless=headless,
            user_agent=config.USER_AGENT,
            locale=config.LOCALE,
            timezone_id=config.TIMEZONE_ID,
            viewport=config.VIEWPORT,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context.set_default_timeout(config.NAV_TIMEOUT_MS)
        try:
            yield context
        finally:
            context.close()


def cookie_names(context) -> list[str]:
    """Every Seeking Alpha cookie name in the profile, sorted.

    Returns empty if the context is gone — closing the browser window mid-login
    should read as "not signed in", not crash the CLI.
    """
    try:
        return sorted({c["name"] for c in context.cookies(config.SA_BASE)})
    except Exception as exc:  # the window was closed out from under us
        print(f"  (could not read cookies: {exc})", file=sys.stderr)
        return []


def has_session(context) -> bool:
    """True when the profile holds a Seeking Alpha login cookie.

    Reads through ``context.cookies()`` rather than ``document.cookie``: the
    latter cannot see HttpOnly cookies, so a session cookie set HttpOnly would
    be invisible to it.
    """
    names = set(cookie_names(context))
    return any(marker in names for marker in SESSION_COOKIES)


def _enter_pressed() -> bool:
    """True if the user has typed Enter, without blocking if they haven't."""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        ready, _, _ = select.select([sys.stdin], [], [], 0)
    except (OSError, ValueError):  # stdin closed or not selectable
        return False
    if not ready:
        return False
    sys.stdin.readline()
    return True


def run_login() -> bool:
    """Open a headed window and wait for the user to sign in by hand.

    Returns True once a login cookie appears. Credentials are never read,
    stored, or transmitted by this code — you type them into the browser.
    """
    with browser_context(headless=False) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(LOGIN_URL, timeout=config.NAV_TIMEOUT_MS)

        print(f"\nA browser window is open at {LOGIN_URL}.")
        print("Sign in to Seeking Alpha by hand — captcha and 2FA included.")
        print("The window closes on its own once your session is saved.")
        print("If it stays open after you have signed in, press Enter here.\n")

        deadline = time.monotonic() + LOGIN_TIMEOUT_S
        confirmed_by_user = False
        window_closed = False

        while time.monotonic() < deadline:
            if has_session(context):
                break

            if _enter_pressed():
                confirmed_by_user = True
                break

            if page.is_closed():
                window_closed = True
                break

            time.sleep(POLL_INTERVAL_S)

        if has_session(context):
            print(f"Session saved to {config.PROFILE_DIR}. Future runs reuse it silently.")
            return True

        # Report what is actually in the profile rather than guessing again at
        # which cookie SA uses.
        found = cookie_names(context)
        if confirmed_by_user:
            print("\nYou reported being signed in, but none of the expected login "
                  f"cookies {list(SESSION_COOKIES)} are present.")
        elif window_closed:
            print("\nThe browser window was closed before a login cookie appeared.")
        else:
            print(f"\nTimed out after {LOGIN_TIMEOUT_S // 60} minutes without a login cookie.")

        if found:
            print(f"\nSeeking Alpha cookies currently in the profile ({len(found)}):")
            print("  " + ", ".join(found))
            print("\nIf you ARE signed in, one of the names above is SA's login marker.")
            print("Add it to SESSION_COOKIES in src/scraper/session.py and re-run.")
        else:
            print("\nNo seekingalpha.com cookies at all — the page may not have loaded.")

        print("\nRe-run `python -m src.main --login` to try again.")
        return False


def open_page(context):
    """Return a page to drive, reusing the context's existing tab."""
    return context.pages[0] if context.pages else context.new_page()


def require_session(context) -> None:
    """Fail fast with a clear instruction when the profile has no login."""
    if not has_session(context):
        raise BlockedError(
            f"No Seeking Alpha session found in {config.PROFILE_DIR}. "
            "Run `python -m src.main --login` and sign in by hand first."
        )
