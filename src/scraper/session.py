"""Playwright persistent context.

One browser profile, logged in by hand once, reused for every run. Nothing here
forges cookies or bypasses a paywall — it drives a real browser that holds your
own Seeking Alpha session.
"""

from contextlib import contextmanager

from playwright.sync_api import sync_playwright

from .. import config
from .polite import BlockedError

LOGIN_URL = f"{config.SA_BASE}/login"
LOGIN_TIMEOUT_MS = 10 * 60 * 1000  # you may have to clear a captcha and 2FA

# Set once SA has authenticated the browser.
SESSION_COOKIES = ("machine_cookie", "user_id", "sapu")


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


def has_session(context) -> bool:
    """True when the profile holds a Seeking Alpha login cookie."""
    names = {c["name"] for c in context.cookies(config.SA_BASE)}
    return any(name in names for name in SESSION_COOKIES)


def run_login() -> bool:
    """Open a headed window and wait for the user to sign in by hand.

    Returns True once a session cookie appears. Credentials are never read,
    stored, or transmitted by this code — you type them into the browser.
    """
    with browser_context(headless=False) as context:
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(LOGIN_URL, timeout=config.NAV_TIMEOUT_MS)

        print(f"\nA browser window is open at {LOGIN_URL}.")
        print("Sign in to Seeking Alpha by hand — captcha and 2FA included.")
        print("This window will close on its own once your session is saved.\n")

        try:
            page.wait_for_function(
                "() => document.cookie.includes('user_id') || document.cookie.includes('machine_cookie')",
                timeout=LOGIN_TIMEOUT_MS,
            )
        except Exception:
            pass

        if has_session(context):
            print(f"Session saved to {config.PROFILE_DIR}. Future runs reuse it silently.")
            return True

        print(
            "No Seeking Alpha session cookie was found before the window timed out.\n"
            "Re-run `python -m src.main --login` and complete the sign-in."
        )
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
