"""Login-session detection.

These encode a real failure: `machine_cookie` is Seeking Alpha's ANONYMOUS
device id, written on the first page load before any sign-in. Treating it as a
login marker made --login close its own window instantly, and would have let
scrape_ticker run against a signed-out session and tag every article
access="preview".
"""

import pytest

from src.scraper import session
from src.scraper.polite import BlockedError

# Captured from a real .browser-profile after an anonymous page load that never
# completed a sign-in. Not one of these means "logged in".
ANONYMOUS_COOKIES = [
    "machine_cookie", "_pxvid", "sailthru_pageviews", "_gcl_au", "sailthru_content",
    "sailthru_visitor", "_twpid", "__obref", "_ga", "dicbo_id", "_uetsid", "_fbp",
    "_uetvid", "hubspotutk", "_ga_KGRFF2R2C5", "userLocalData_mone_session_lastSession",
    "session_id", "_px3", "pxcts", "_pxde", "g_state", "__hstc", "__hssrc", "__hssc",
]


class StubContext:
    """Stands in for a Playwright BrowserContext.

    Exposes cookies() rather than document.cookie on purpose — context.cookies()
    is the only one of the two that can see HttpOnly cookies.
    """

    def __init__(self, names):
        self.names = list(names)
        self.cookies_called_with = []

    def cookies(self, url=None):
        self.cookies_called_with.append(url)
        return [{"name": n, "value": "x", "domain": ".seekingalpha.com"} for n in self.names]


# --- the regression --------------------------------------------------------

def test_machine_cookie_is_not_a_login_marker():
    """The bug in one line: machine_cookie is anonymous, set before sign-in."""
    assert "machine_cookie" not in session.SESSION_COOKIES


def test_has_session_false_for_a_real_anonymous_cookie_set():
    assert session.has_session(StubContext(ANONYMOUS_COOKIES)) is False


def test_has_session_false_for_machine_cookie_alone():
    assert session.has_session(StubContext(["machine_cookie"])) is False


def test_has_session_false_with_no_cookies():
    assert session.has_session(StubContext([])) is False


def test_require_session_raises_on_an_anonymous_cookie_set():
    with pytest.raises(BlockedError, match="--login"):
        session.require_session(StubContext(ANONYMOUS_COOKIES))


# --- the positive cases ----------------------------------------------------

def test_has_session_true_when_user_id_present():
    assert session.has_session(StubContext(ANONYMOUS_COOKIES + ["user_id"])) is True


@pytest.mark.parametrize("marker", list(session.SESSION_COOKIES))
def test_every_declared_marker_is_recognized(marker):
    assert session.has_session(StubContext(ANONYMOUS_COOKIES + [marker])) is True


def test_require_session_passes_once_logged_in():
    session.require_session(StubContext(ANONYMOUS_COOKIES + ["user_id"]))


# --- how the cookies are read ---------------------------------------------

def test_has_session_reads_from_the_context_not_document_cookie():
    """context.cookies() sees HttpOnly cookies; document.cookie does not."""
    ctx = StubContext(["user_id"])
    session.has_session(ctx)
    assert ctx.cookies_called_with, "has_session must go through context.cookies()"
    assert all("seekingalpha.com" in (url or "") for url in ctx.cookies_called_with)


def test_cookie_names_reports_what_was_actually_found():
    """When login can't be confirmed we print the real names, rather than guess again."""
    names = session.cookie_names(StubContext(["machine_cookie", "_px3"]))
    assert names == ["_px3", "machine_cookie"]


class ClosedContext:
    """A context whose browser window the user closed mid-login."""

    def cookies(self, url=None):
        raise RuntimeError("Target page, context or browser has been closed")


def test_has_session_false_when_the_context_is_gone():
    """Closing the window must report 'not signed in', not crash the CLI."""
    assert session.has_session(ClosedContext()) is False


def test_cookie_names_empty_when_the_context_is_gone():
    assert session.cookie_names(ClosedContext()) == []
