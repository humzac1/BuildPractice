"""Anti-blocking budget: jitter, a hard per-run request cap, and a block detector.

The point is restraint, not evasion. A run gets a fixed number of page loads and
waits like a person between them; when the site pushes back we stop rather than
retry into it.
"""

import html
import random
import re
import time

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


# Structural markers only — matching prose like "checking your browser" would
# fire on any article that happens to discuss bot detection.
_CHALLENGE_MARKERS = (
    "cf-challenge",
    "cf_chl_opt",
    "__cf_chl",
    "challenge-platform",
    "cf-browser-verification",
    "cf-turnstile",
    "px-captcha",
    "distil_r_captcha",
    "g-recaptcha",
)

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

    for marker in _CHALLENGE_MARKERS:
        if marker in lowered:
            raise BlockedError(
                f"Bot challenge page detected (marker: {marker!r}). "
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
