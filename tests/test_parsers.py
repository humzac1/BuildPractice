"""Parser tests run entirely against saved HTML in tests/fixtures/. No network."""

import pytest

from src.config import FIXTURES_DIR
from src.scraper.article import ParseError, parse_article
from src.scraper.discover import parse_listing
from src.scraper.polite import BlockedError, detect_challenge


def fixture(name):
    return (FIXTURES_DIR / name).read_text()


class FakePage:
    def __init__(self, content, url="https://seekingalpha.com/", title=""):
        self._c, self._u, self._t = content, url, title

    def content(self):
        return self._c

    @property
    def url(self):
        return self._u

    def title(self):
        return self._t


# --- discover -----------------------------------------------------------

def test_listing_returns_three_most_recent_in_dom_order():
    refs = parse_listing(fixture("synthetic_analysis_listing.html"), limit=3)
    assert [r.article_id for r in refs] == ["4939363", "4938111", "4937002"]


def test_listing_parses_ref_fields():
    ref = parse_listing(fixture("synthetic_analysis_listing.html"), limit=3)[0]
    assert ref.article_id == "4939363"
    assert ref.slug == "nvidia-the-real-test-comes-after-earnings"
    assert ref.url == "https://seekingalpha.com/article/4939363-nvidia-the-real-test-comes-after-earnings"
    assert ref.title == "NVIDIA: The Real Test Comes After Earnings"
    assert ref.published_at == "2026-08-19T13:05:00Z"


def test_listing_dedupes_repeated_links():
    """The promo block links the same article again; it must not appear twice."""
    refs = parse_listing(fixture("synthetic_analysis_listing.html"), limit=10)
    ids = [r.article_id for r in refs]
    assert len(ids) == len(set(ids))


def test_listing_ignores_news_and_instablog_links():
    refs = parse_listing(fixture("synthetic_analysis_listing.html"), limit=10)
    assert all("/article/" in r.url for r in refs)
    assert "4200111" not in [r.article_id for r in refs]


def test_listing_respects_limit():
    assert len(parse_listing(fixture("synthetic_analysis_listing.html"), limit=2)) == 2


def test_listing_raises_when_no_articles_found():
    with pytest.raises(ParseError):
        parse_listing("<html><body>nothing here</body></html>", limit=3)


# --- article extraction -------------------------------------------------

def test_extracts_from_embedded_state_json():
    a = parse_article(
        fixture("article_next_data.html"),
        ticker="NVDA",
        url="https://seekingalpha.com/article/4939363-nvidia-the-real-test-comes-after-earnings",
    )
    assert a.article_id == "4939363"
    assert a.slug == "nvidia-the-real-test-comes-after-earnings"
    assert a.title == "NVIDIA: The Real Test Comes After Earnings"
    assert a.author == "Some Analyst"
    assert a.published_at == "2026-08-19T13:05:00Z"
    assert a.access == "full"
    assert len(a.summary_bullets) == 3
    assert "Blackwell supply" in a.body
    assert "\n\n" in a.body           # paragraphs joined, not concatenated
    assert "<p>" not in a.body        # tags stripped
    assert a.word_count > 50
    assert a.ticker == "NVDA"


def test_extracts_via_css_fallback_when_no_state_json():
    a = parse_article(
        fixture("article_css_only.html"),
        ticker="NVDA",
        url="https://seekingalpha.com/article/4938111-nvidia-valuation-still-leaves-room",
    )
    assert a.article_id == "4938111"
    assert a.title == "NVIDIA: Valuation Still Leaves Room"
    assert a.author == "Another Analyst"
    assert a.published_at == "2026-08-14T09:30:00Z"
    assert "34x forward earnings" in a.body
    assert a.summary_bullets == [
        "Forward multiple is defensible against the growth rate.",
        "Margin trajectory is the number to watch.",
    ]


def test_css_fallback_excludes_scripts_and_comments():
    a = parse_article(fixture("article_css_only.html"), ticker="NVDA",
                      url="https://seekingalpha.com/article/4938111-x")
    assert "adSlot" not in a.body
    assert "Great article" not in a.body


def test_paywalled_article_is_marked_preview():
    a = parse_article(
        fixture("article_preview.html"),
        ticker="NVDA",
        url="https://seekingalpha.com/article/4937002-nvidia-the-china-overhang-is-real",
    )
    assert a.access == "preview"
    assert "Export restrictions" in a.body


def test_unparseable_page_raises_parse_error():
    with pytest.raises(ParseError):
        parse_article(fixture("article_empty.html"), ticker="NVDA",
                      url="https://seekingalpha.com/article/4939363-x")


def test_article_id_comes_from_the_url_when_body_lacks_it():
    a = parse_article(fixture("article_css_only.html"), ticker="NVDA",
                      url="https://seekingalpha.com/article/4938111-nvidia-valuation-still-leaves-room")
    assert a.article_id == "4938111"
    assert a.slug == "nvidia-valuation-still-leaves-room"


def test_parse_article_normalizes_the_ticker():
    a = parse_article(fixture("article_css_only.html"), ticker="nvda",
                      url="https://seekingalpha.com/article/4938111-x")
    assert a.ticker == "NVDA"


def test_scraped_at_is_stamped():
    a = parse_article(fixture("article_next_data.html"), ticker="NVDA",
                      url="https://seekingalpha.com/article/4939363-x")
    assert a.scraped_at and a.scraped_at.endswith("Z")


# --- challenge detection against the saved interstitial ------------------

def test_detect_challenge_fires_on_saved_cloudflare_fixture():
    page = FakePage(fixture("cloudflare_challenge.html"), title="Just a moment...")
    with pytest.raises(BlockedError):
        detect_challenge(page)


def test_detect_challenge_passes_saved_article_fixtures():
    for name in ("article_next_data.html", "article_css_only.html", "synthetic_analysis_listing.html"):
        detect_challenge(FakePage(fixture(name), title="Seeking Alpha"))


# --- blocks must leave evidence behind -----------------------------------

class RecordingPage:
    """A page that always looks like a PerimeterX challenge."""

    def __init__(self, html):
        self._html = html
        self.goto_calls = []

    def goto(self, url, **kw):
        self.goto_calls.append(url)

    def content(self):
        return self._html

    @property
    def url(self):
        return "https://seekingalpha.com/symbol/NVDA/analysis"

    def title(self):
        return "Access to this page has been denied"


def test_a_block_dumps_the_page_for_diagnosis(tmp_path, monkeypatch):
    """A BlockedError with no artifact is undiagnosable without another live
    page load — and every live retry spends budget and raises block risk."""
    from src import config
    from src.scraper import discover
    from src.scraper.polite import BlockedError, RequestBudget

    monkeypatch.setattr(config, "FIXTURES_DIR", tmp_path)
    monkeypatch.setattr(discover, "jitter_sleep", lambda bounds: 0.0)

    page = RecordingPage('<html><body><div id="px-captcha">bot check</div></body></html>')
    with pytest.raises(BlockedError):
        discover.discover_articles(page, "NVDA", RequestBudget())

    dumps = list(tmp_path.glob("blocked_*.html"))
    assert dumps, "a block must leave the page on disk"
    assert "px-captcha" in dumps[0].read_text()
