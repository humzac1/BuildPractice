"""Tests against REAL Seeking Alpha HTML captured 2026-08-22.

tests/fixtures/real_analysis_listing_NVDA.html is an actual capture of
/symbol/NVDA/analysis from a logged-in session — not synthetic. These are the
tests that prove the selectors match the live site.

Two live bugs are pinned here:
  1. detect_challenge fired on this page because SA ships an EMPTY, HIDDEN
     `#px-captcha` container on every page. The page was fine; the detector
     killed it.
  2. The listing has no <time> tags at all. Dates are relative text
     ("Today, 10:47 AM") inside [data-test-id="post-list-date"].
"""

from datetime import datetime, timezone

import pytest

from src.config import FIXTURES_DIR
from src.scraper.article import parse_listing_date
from src.scraper.discover import parse_listing
from src.scraper.polite import BlockedError, detect_challenge

REAL_LISTING = (FIXTURES_DIR / "real_analysis_listing_NVDA.html").read_text()


class FakePage:
    def __init__(self, content, url="https://seekingalpha.com/symbol/NVDA/analysis", title=""):
        self._c, self._u, self._t = content, url, title

    def content(self):
        return self._c

    @property
    def url(self):
        return self._u

    def title(self):
        return self._t


# --- bug 1: the false-positive block --------------------------------------

def test_real_listing_page_is_not_treated_as_a_challenge():
    """The regression. This page loaded fine and was rejected anyway."""
    page = FakePage(REAL_LISTING,
                    title="NVIDIA Corporation (NVDA) Latest Stock Analysis | Seeking Alpha")
    detect_challenge(page)  # must not raise


def test_hidden_px_captcha_container_is_not_a_challenge():
    html = """<html><body>
    <div class="fixed left-0 top-0 z-popover hidden size-full" id="px-captcha-wrapper">
      <div id="px-captcha"></div>
    </div>
    <main>real content</main></body></html>"""
    detect_challenge(FakePage(html, title="NVDA Analysis | Seeking Alpha"))


def test_visible_px_captcha_container_IS_a_challenge():
    """When PX actually challenges, the wrapper loses `hidden`."""
    html = """<html><body>
    <div class="fixed left-0 top-0 z-popover size-full" id="px-captcha-wrapper">
      <div id="px-captcha"></div>
    </div></body></html>"""
    with pytest.raises(BlockedError):
        detect_challenge(FakePage(html, title="Access to this page has been denied"))


def test_cloudflare_fixture_still_fires():
    page = FakePage((FIXTURES_DIR / "cloudflare_challenge.html").read_text(),
                    title="Just a moment...")
    with pytest.raises(BlockedError):
        detect_challenge(page)


# --- bug 2: relative dates on the listing ---------------------------------

NOW = datetime(2026, 8, 22, 14, 0, tzinfo=timezone.utc)  # 10:00 ET


@pytest.mark.parametrize("text,expected_date", [
    ("Today, 10:47 AM", "2026-08-22"),
    ("Today, 9:48 AM", "2026-08-22"),
    ("Yesterday, 3:33 PM", "2026-08-21"),
    ("Yesterday, 8:00 AM", "2026-08-21"),
    ("Aug. 19, 2026, 1:05 PM", "2026-08-19"),
    ("Aug. 19, 2026", "2026-08-19"),
    ("Jul. 30, 2026, 11:00 AM", "2026-07-30"),
])
def test_parse_listing_date(text, expected_date):
    got = parse_listing_date(text, now=NOW)
    assert got is not None, f"failed to parse {text!r}"
    assert got.startswith(expected_date), f"{text!r} -> {got}, wanted {expected_date}"
    assert got.endswith("Z")


def test_parse_listing_date_returns_none_on_junk():
    assert parse_listing_date("", now=NOW) is None
    assert parse_listing_date("sometime last week", now=NOW) is None


# --- the listing parses end to end ----------------------------------------

def test_real_listing_yields_three_refs_with_ids_titles_and_dates():
    refs = parse_listing(REAL_LISTING, limit=3)

    assert len(refs) == 3
    assert [r.article_id for r in refs] == ["4939363", "4939359", "4939219"]
    assert refs[0].title == "Nvidia's Real Test Comes After Earnings"
    assert refs[0].slug.startswith("nvidia-real-test-comes-after-earnings")

    for r in refs:
        assert r.url.startswith("https://seekingalpha.com/article/")
        assert "#" not in r.url, "tracking fragment must not reach the stored URL"
        assert r.published_at, f"{r.article_id} has no publish date"
        assert r.published_at.endswith("Z")


def test_real_listing_refs_are_newest_first():
    refs = parse_listing(REAL_LISTING, limit=5)
    dates = [r.published_at for r in refs]
    assert dates == sorted(dates, reverse=True), dates


def test_real_listing_dedupes_the_comments_link():
    """Each item links the same article twice (title + comments anchor)."""
    refs = parse_listing(REAL_LISTING, limit=20)
    ids = [r.article_id for r in refs]
    assert len(ids) == len(set(ids))


def test_real_listing_titles_are_not_empty():
    for r in parse_listing(REAL_LISTING, limit=10):
        assert r.title.strip(), f"{r.article_id} has an empty title"


# --- real article pages ---------------------------------------------------
# Captured 2026-08-22 from a logged-in session with a Premium entitlement.
#
# Pins a third live bug: SA renders FOUR [data-test-id="content-container"]
# nodes per article — a portfolio promo (77 chars), the article body (7k), the
# author bio, and the disclosure. select_one() took the first, so every article
# was stored with a ~37-word body that looked like a paywall truncation.

from src.scraper.article import parse_article

REAL_ARTICLES = {
    "4939363": "Nvidia's Real Test Comes After Earnings",
    "4939359": "Nvidia: It's All About SpaceX Now",
    "4939219": "Nvidia: 500 Billion Reasons Why This Is A Strong Buy",
}


def load_real_article(article_id):
    html = (FIXTURES_DIR / f"article_{article_id}.html").read_text()
    return parse_article(html, ticker="NVDA",
                         url=f"https://seekingalpha.com/article/{article_id}-nvidia-x")


@pytest.mark.parametrize("article_id,title", REAL_ARTICLES.items())
def test_real_article_body_is_the_whole_article(article_id, title):
    a = load_real_article(article_id)
    assert a.word_count > 800, f"{article_id} body is only {a.word_count} words"
    assert len(a.body) > 4000


@pytest.mark.parametrize("article_id", REAL_ARTICLES)
def test_real_article_body_excludes_chrome(article_id):
    a = load_real_article(article_id)
    assert "Set up your Seeking Alpha portfolio" not in a.body
    assert "Analyst’s Disclosure" not in a.body
    assert "Seeking Alpha's Disclosure" not in a.body


@pytest.mark.parametrize("article_id,title", REAL_ARTICLES.items())
def test_real_article_metadata(article_id, title):
    a = load_real_article(article_id)
    assert a.article_id == article_id
    assert a.title == title
    assert a.author and len(a.author) > 3
    assert a.published_at and a.published_at.endswith("Z")
    assert a.summary_bullets, "SA ships summary bullets; they should be captured"
    assert a.ticker == "NVDA"


def test_real_article_body_reads_as_prose_not_nav():
    a = load_real_article("4939363")
    assert "Investment Thesis" in a.body
    assert "Q2" in a.body
    assert a.body.count("\n\n") > 10, "paragraphs should be preserved"


def test_real_article_access_reflects_the_entitlement():
    """This profile has has_paid_subscription; bodies are complete, so full."""
    a = load_real_article("4939363")
    assert a.access == "full"
