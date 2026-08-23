import pytest

from src import config
from src.scraper.polite import BlockedError, BudgetExceeded, RequestBudget, detect_challenge, jitter_sleep


class FakePage:
    """Stands in for a Playwright Page for challenge detection."""

    def __init__(self, content="", url="https://seekingalpha.com/symbol/NVDA/analysis", title=""):
        self._content = content
        self._url = url
        self._title = title

    def content(self):
        return self._content

    @property
    def url(self):
        return self._url

    def title(self):
        return self._title


# --- budget -------------------------------------------------------------

def test_budget_allows_up_to_the_cap():
    budget = RequestBudget(limit=6)
    for _ in range(6):
        budget.spend()
    assert budget.spent == 6


def test_budget_raises_on_the_seventh_load():
    budget = RequestBudget(limit=6)
    for _ in range(6):
        budget.spend()
    with pytest.raises(BudgetExceeded):
        budget.spend()


def test_budget_error_mentions_the_limit():
    budget = RequestBudget(limit=2)
    budget.spend()
    budget.spend()
    with pytest.raises(BudgetExceeded, match="2"):
        budget.spend()


def test_budget_default_limit_comes_from_config():
    assert RequestBudget().limit == config.PAGE_LOAD_BUDGET


def test_budget_remaining():
    budget = RequestBudget(limit=3)
    budget.spend()
    assert budget.remaining == 2


# --- jitter -------------------------------------------------------------

def test_jitter_sleep_stays_within_bounds(monkeypatch):
    slept = []
    monkeypatch.setattr("src.scraper.polite.time.sleep", slept.append)

    for _ in range(200):
        jitter_sleep((3.0, 8.0))

    assert len(slept) == 200
    assert all(3.0 <= s <= 8.0 for s in slept)


def test_jitter_sleep_actually_varies(monkeypatch):
    slept = []
    monkeypatch.setattr("src.scraper.polite.time.sleep", slept.append)
    for _ in range(20):
        jitter_sleep((3.0, 8.0))
    assert len(set(slept)) > 1


def test_jitter_sleep_returns_the_delay(monkeypatch):
    monkeypatch.setattr("src.scraper.polite.time.sleep", lambda s: None)
    delay = jitter_sleep((1.5, 4.0))
    assert 1.5 <= delay <= 4.0


# --- challenge detection ------------------------------------------------

def test_detect_challenge_passes_a_normal_page():
    page = FakePage(content="<html><body><article>Real analysis text</article></body></html>")
    detect_challenge(page)  # must not raise


def test_detect_challenge_fires_on_cloudflare_interstitial():
    html = """<html><head><title>Just a moment...</title></head>
    <body><div id="cf-challenge-running">Checking your browser before accessing seekingalpha.com</div></body></html>"""
    with pytest.raises(BlockedError):
        detect_challenge(FakePage(content=html, title="Just a moment..."))


def test_detect_challenge_fires_on_login_wall():
    html = '<html><body><div data-test-id="login-form">Sign in to continue</div></body></html>'
    with pytest.raises(BlockedError):
        detect_challenge(FakePage(content=html, url="https://seekingalpha.com/login?next=/symbol/NVDA"))


def test_detect_challenge_fires_when_redirected_to_login():
    with pytest.raises(BlockedError):
        detect_challenge(FakePage(content="<html><body>ok</body></html>",
                                  url="https://seekingalpha.com/login"))


def test_blocked_error_message_tells_user_to_relogin():
    with pytest.raises(BlockedError, match="--login"):
        detect_challenge(FakePage(content="<html><body>ok</body></html>",
                                  url="https://seekingalpha.com/login"))


def test_detect_challenge_fires_on_press_and_hold():
    html = "<html><body><p>Press &amp; Hold to confirm you are a human</p></body></html>"
    with pytest.raises(BlockedError):
        detect_challenge(FakePage(content=html))


def test_detect_challenge_does_not_false_positive_on_article_mentioning_cloudflare():
    """An article about Cloudflare the company is not a Cloudflare challenge."""
    html = """<html><head><title>NET: Cloudflare's Moat</title></head><body>
    <article>Cloudflare reported strong earnings. Analysts are checking your browser
    metaphors aside, the company grew 30%.</article></body></html>"""
    detect_challenge(FakePage(content=html, title="NET: Cloudflare's Moat"))


# --- challenge markers must be VISIBLE, not merely present ----------------
#
# The bug this pins: SA ships an empty, `hidden` #px-captcha container on every
# page, and matching the bare string rejected a perfectly good listing page. A
# Cloudflare false-positive test existed; PerimeterX had none, and PX is what
# bit. Every marker now gets both directions.

from src.scraper.polite import _CHALLENGE_ELEMENT_SELECTORS


def _markup(selector, extra_class=""):
    """Build a page containing `selector` as an id or class."""
    ident = selector.lstrip("#.")
    attr = f'id="{ident}"' if selector.startswith("#") else f'class="{ident} {extra_class}"'
    if selector.startswith("#") and extra_class:
        attr += f' class="{extra_class}"'
    return f'<html><body><div {attr}></div><main>real article text</main></body></html>'


@pytest.mark.parametrize("selector", _CHALLENGE_ELEMENT_SELECTORS)
def test_hidden_marker_does_not_fire(selector):
    """Present but hidden = a pre-rendered container, not a challenge."""
    page = FakePage(_markup(selector, extra_class="hidden"), title="NVDA Analysis | Seeking Alpha")
    detect_challenge(page)


@pytest.mark.parametrize("selector", _CHALLENGE_ELEMENT_SELECTORS)
@pytest.mark.parametrize("hider", ['style="display:none"', 'hidden', 'class="d-none"'])
def test_marker_hidden_by_other_means_does_not_fire(selector, hider):
    ident = selector.lstrip("#.")
    attr = f'id="{ident}"' if selector.startswith("#") else f'class="{ident}"'
    html = f'<html><body><div {attr} {hider}></div><main>text</main></body></html>'
    detect_challenge(FakePage(html, title="NVDA Analysis | Seeking Alpha"))


@pytest.mark.parametrize("selector", _CHALLENGE_ELEMENT_SELECTORS)
def test_marker_hidden_by_an_ancestor_does_not_fire(selector):
    """SA's real markup hides the WRAPPER, not the captcha div itself."""
    ident = selector.lstrip("#.")
    attr = f'id="{ident}"' if selector.startswith("#") else f'class="{ident}"'
    html = f'<html><body><div class="fixed hidden size-full"><div {attr}></div></div></body></html>'
    detect_challenge(FakePage(html, title="NVDA Analysis | Seeking Alpha"))


@pytest.mark.parametrize("selector", _CHALLENGE_ELEMENT_SELECTORS)
def test_visible_marker_does_fire(selector):
    """The other direction: an actual challenge must still be caught.

    Note these divs are EMPTY, matching how PerimeterX and Cloudflare ship them
    — the widget is injected by JS after load. Emptiness is therefore not usable
    as a discriminator; visibility is.
    """
    page = FakePage(_markup(selector), title="Access to this page has been denied")
    with pytest.raises(BlockedError):
        detect_challenge(page)
