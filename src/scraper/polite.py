"""Anti-blocking budget: jitter, a hard per-run request cap, and a block detector.

The point is restraint, not evasion. A run gets a fixed number of page loads and
waits like a person between them; when the site pushes back we stop rather than
retry into it.
"""

import html
import random
import re
import time

from bs4 import BeautifulSoup

from .. import config


class BlockedError(RuntimeError):
    """Raised when Seeking Alpha serves a challenge or a login wall."""


class BudgetExceeded(RuntimeError):
    """Raised when a run tries to exceed its page-load budget."""


class RequestBudget:
    """A hard cap on page loads for one run."""

    def __init__(self, limit: int | None = None):
        self.limit = config.PAGE_LOAD_BUDGET if limit is None else limit
        self.spent = 0

    @property
    def remaining(self) -> int:
        return self.limit - self.spent

    def spend(self, n: int = 1) -> None:
        if self.spent + n > self.limit:
            raise BudgetExceeded(
                f"page-load budget of {self.limit} exhausted "
                f"(already spent {self.spent}); refusing to keep loading pages"
            )
        self.spent += n


def jitter_sleep(bounds: tuple[float, float]) -> float:
    """Sleep for a uniformly random interval inside ``bounds``; return the delay."""
    low, high = bounds
    delay = random.uniform(low, high)
    time.sleep(delay)
    return delay


# Scripts and tokens that only ever load on an actual challenge page.
_CHALLENGE_SCRIPT_MARKERS = (
    "cf_chl_opt",
    "__cf_chl",
    "/cdn-cgi/challenge-platform",
)
# `cf-browser-verification` is deliberately NOT here: it is an element class,
# so it belongs to the visibility-gated selector path below. Matching it as a
# bare string is the same mistake that made px-captcha reject good pages.

# Challenge widgets. Presence alone is NOT enough: Seeking Alpha ships an empty,
# `hidden` #px-captcha container on EVERY page, ready to be revealed if
# PerimeterX decides to challenge. Matching the bare string rejected a perfectly
# good listing page. These fire only when the element is actually visible.
_CHALLENGE_ELEMENT_SELECTORS = (
    "#px-captcha",
    "#px-captcha-wrapper",
    "#cf-challenge-running",
    ".cf-browser-verification",
    ".cf-turnstile",
    "#distil_r_captcha",
    ".g-recaptcha",
    "#challenge-form",
)

_HIDDEN_CLASSES = {"hidden", "invisible", "d-none", "sr-only"}

_CHALLENGE_TITLES = (
    "just a moment",
    "attention required",
    "access denied",
    "security check",
)

_CHALLENGE_PHRASES = (
    "press & hold",
    "verify you are a human",
    "enable javascript and cookies to continue",
)

_LOGIN_MARKERS = (
    'data-test-id="login-form"',
    'data-test-id="sign-in-form"',
    'id="login-form"',
)

_LOGIN_URL_RE = re.compile(r"seekingalpha\.com/(login|signin|sign-in)\b")

_RELOGIN_HINT = (
    "Re-run `python -m src.main --login` and sign in to Seeking Alpha by hand, "
    "then try again."
)


def _is_hidden(node) -> bool:
    """True if the node or any ancestor is hidden from the user."""
    current = node
    while current is not None and getattr(current, "attrs", None) is not None:
        classes = set(current.get("class") or [])
        if classes & _HIDDEN_CLASSES:
            return True
        if current.has_attr("hidden"):
            return True
        style = (current.get("style") or "").replace(" ", "").lower()
        if "display:none" in style or "visibility:hidden" in style:
            return True
        current = current.parent
    return False


def _visible_challenge_selector(html_text: str) -> str | None:
    """Return the selector of a visible challenge widget, if there is one."""
    if not any(sel.lstrip("#.") in html_text for sel in _CHALLENGE_ELEMENT_SELECTORS):
        return None

    soup = BeautifulSoup(html_text, "html.parser")
    for selector in _CHALLENGE_ELEMENT_SELECTORS:
        for node in soup.select(selector):
            if not _is_hidden(node):
                return selector
    return None


def detect_challenge(page) -> None:
    """Raise :class:`BlockedError` if the page is a challenge or a login wall.

    Called after every navigation. Never retries — a block means stop.
    """
    url = (getattr(page, "url", "") or "").lower()
    if _LOGIN_URL_RE.search(url):
        raise BlockedError(
            f"Seeking Alpha redirected to a login page ({page.url}). "
            f"The saved session is missing or expired. {_RELOGIN_HINT}"
        )

    try:
        title = (page.title() or "").lower()
    except Exception:  # pragma: no cover - a page too broken to report a title
        title = ""
    if any(marker in title for marker in _CHALLENGE_TITLES):
        raise BlockedError(
            f"Bot challenge page detected (title: {page.title()!r}). "
            f"Stopping rather than retrying into a block. {_RELOGIN_HINT}"
        )

    try:
        content = page.content() or ""
    except Exception:  # pragma: no cover - navigation destroyed the frame
        content = ""
    lowered = content.lower()

    for marker in _CHALLENGE_SCRIPT_MARKERS:
        if marker in lowered:
            raise BlockedError(
                f"Bot challenge page detected (marker: {marker!r}). "
                f"Stopping rather than retrying into a block. {_RELOGIN_HINT}"
            )

    visible = _visible_challenge_selector(content)
    if visible:
        raise BlockedError(
            f"Bot challenge page detected (visible widget: {visible}). "
            f"Stopping rather than retrying into a block. {_RELOGIN_HINT}"
        )

    unescaped = html.unescape(lowered)
    for phrase in _CHALLENGE_PHRASES:
        if phrase in unescaped:
            raise BlockedError(
                f"Bot challenge page detected (phrase: {phrase!r}). "
                f"Stopping rather than retrying into a block. {_RELOGIN_HINT}"
            )

    for marker in _LOGIN_MARKERS:
        if marker in lowered:
            raise BlockedError(
                f"Seeking Alpha served a login wall instead of content. {_RELOGIN_HINT}"
            )


def guard_or_dump(page, label: str, dump_html: bool = False) -> str:
    """Run challenge detection, leaving the page on disk if it fires.

    A BlockedError with no artifact is undiagnosable without another live page
    load, and every live retry spends budget and raises block risk. The dump
    also settles whether a detection was a genuine challenge or a false
    positive in the detector itself.
    """
    from .article import dump_page

    try:
        html = page.content()
    except Exception:
        html = ""

    try:
        detect_challenge(page)
    except BlockedError as exc:
        if html:
            path = dump_page(html, f"blocked_{label}.html")
            raise BlockedError(f"{exc}\n\nThe blocking page was saved to {path}") from exc
        raise

    if dump_html and html:
        dump_page(html, f"{label}.html")
    return html
