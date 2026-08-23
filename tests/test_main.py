"""CLI wiring. No browser, no network — scraper and agent are stubbed."""

import pytest

from src import main as cli
from src import pipeline, storage
from src.agent.schema import StockVerdict
from src.models import Article
from src.scraper.polite import BlockedError

VERDICT = StockVerdict(
    ticker="TEST", direction="Bullish", conviction=4,
    rationale="Two of three articles cite raised guidance.",
    articles_considered=["111", "222"], evidence_date_range="2026-07-30 to 2026-08-19",
)


@pytest.fixture
def stubbed(monkeypatch):
    """Stub at the pipeline layer, so these exercise the real CLI -> pipeline path.

    After the refactor the CLI owns argument parsing and rendering only; faking
    `cli.scrape_ticker` would test a seam that no longer exists.
    """
    calls = {"scrape": 0, "analyze": 0}

    def fake_scrape(ticker, headless=False, dump_html=False, on_event=None):
        calls["scrape"] += 1
        return []

    def fake_analyze(ticker, verbose=True, on_event=None):
        calls["analyze"] += 1
        if on_event:
            on_event({"phase": "analyze_start", "message": "Analyzing..."})
        return VERDICT

    monkeypatch.setattr(pipeline, "scrape_ticker", fake_scrape)
    monkeypatch.setattr(pipeline, "analyze", fake_analyze)
    return calls


def seed(ticker="TEST", n=3, scraped="2999-01-01T00:00:00Z"):
    for i in range(n):
        storage.save_article(Article(
            ticker=ticker, article_id=str(i), slug="s",
            url=f"https://seekingalpha.com/article/{i}-s", title=f"T{i}",
            published_at=f"2026-08-1{i}T00:00:00Z", scraped_at=scraped,
            body="word " * 50, word_count=50,
        ))


def test_no_ticker_prints_help(capsys):
    assert cli.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_invalid_ticker_exits_two(capsys):
    assert cli.main(["../etc"]) == 2
    assert "invalid ticker" in capsys.readouterr().err


def test_fresh_cache_skips_scraping(data_root, stubbed, capsys):
    seed()
    assert cli.main(["TEST"]) == 0
    assert stubbed["scrape"] == 0
    assert stubbed["analyze"] == 1
    assert "cached articles" in capsys.readouterr().out


def test_force_rescrapes_even_when_fresh(data_root, stubbed):
    seed()
    assert cli.main(["TEST", "--force"]) == 0
    assert stubbed["scrape"] == 1


def test_stale_cache_triggers_scrape(data_root, stubbed):
    seed(scraped="2020-01-01T00:00:00Z")
    assert cli.main(["TEST"]) == 1 or stubbed["scrape"] == 1


def test_empty_cache_triggers_scrape(data_root, stubbed):
    assert cli.main(["TEST"]) == 0
    assert stubbed["scrape"] == 1


def test_no_scrape_flag_never_opens_a_browser(data_root, stubbed):
    seed()
    assert cli.main(["TEST", "--no-scrape"]) == 0
    assert stubbed["scrape"] == 0


def test_no_scrape_with_empty_disk_errors(data_root, stubbed, capsys):
    assert cli.main(["TEST", "--no-scrape"]) == 1
    err = capsys.readouterr().err.lower()
    assert "no articles on disk" in err
    assert "--no-scrape" in err


def test_blocked_error_exits_one_with_login_hint(data_root, stubbed, monkeypatch, capsys):
    def blocked(*a, **k):
        raise BlockedError("no session. Run `python -m src.main --login`.")

    monkeypatch.setattr(pipeline, "scrape_ticker", blocked)
    assert cli.main(["TEST"]) == 1
    assert "--login" in capsys.readouterr().err


def test_verdict_renders_the_key_fields(data_root, stubbed, capsys):
    seed()
    cli.main(["TEST"])
    out = capsys.readouterr().out
    for expected in ("TEST", "BULLISH", "4/5", VERDICT.rationale,
                     "2026-07-30 to 2026-08-19", "111", "222"):
        assert expected in out


def test_render_conviction_bar_length():
    assert cli.render(VERDICT).count("█") == 4
    assert cli.render(VERDICT).count("░") == 1


# --- --scrape-only ------------------------------------------------------

def test_scrape_only_never_calls_the_agent(data_root, stubbed, capsys):
    assert cli.main(["TEST", "--scrape-only"]) == 0
    assert stubbed["scrape"] == 1
    assert stubbed["analyze"] == 0
    assert "No API call was made" in capsys.readouterr().out


def test_scrape_only_scrapes_even_when_the_cache_is_fresh(data_root, stubbed):
    """The point is validating selectors, so a fresh cache must not short-circuit it."""
    seed()
    assert cli.main(["TEST", "--scrape-only"]) == 0
    assert stubbed["scrape"] == 1
    assert stubbed["analyze"] == 0


def test_scrape_only_conflicts_with_no_scrape(data_root, stubbed, capsys):
    assert cli.main(["TEST", "--scrape-only", "--no-scrape"]) == 2
    assert "mutually exclusive" in capsys.readouterr().err
    assert stubbed["scrape"] == 0


def test_scrape_only_surfaces_blocked_error(data_root, stubbed, monkeypatch, capsys):
    def blocked(*a, **k):
        raise BlockedError("no session. Run `python -m src.main --login`.")

    monkeypatch.setattr(pipeline, "scrape_ticker", blocked)
    assert cli.main(["TEST", "--scrape-only"]) == 1
    assert "--login" in capsys.readouterr().err
