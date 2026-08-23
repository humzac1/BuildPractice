"""The shared run sequence. Both the CLI and the web UI call this.

If the two call paths diverge, the UI silently becomes a second implementation
of the pipeline — these tests exist to keep there being exactly one.
"""

import pytest

from src import pipeline, storage
from src.agent.schema import StockVerdict
from src.models import Article
from src.scraper.polite import BlockedError

VERDICT = StockVerdict(
    ticker="TEST", direction="Bullish", conviction=4, rationale="Because.",
    articles_considered=["1"], evidence_date_range="2026-08-21 to 2026-08-22",
)


def seed(n=3, scraped="2999-01-01T00:00:00Z"):
    for i in range(n):
        storage.save_article(Article(
            ticker="TEST", article_id=str(i), slug="s",
            url=f"https://seekingalpha.com/article/{i}-s", title=f"Title {i}",
            author=f"Author {i}", published_at=f"2026-08-1{i}T00:00:00Z",
            scraped_at=scraped, access="full", body="word " * 50, word_count=50,
        ))


@pytest.fixture
def fakes(monkeypatch):
    calls = {"scrape": 0, "analyze": 0}

    def fake_scrape(ticker, headless=False, dump_html=False, on_event=None):
        calls["scrape"] += 1
        seed()
        if on_event:
            on_event({"phase": "article_saved", "message": "+ 1", "article_id": "1"})
        return storage.load_articles(ticker)

    def fake_analyze(ticker, verbose=True, on_event=None):
        calls["analyze"] += 1
        if on_event:
            # mirror the real analyze(), which emits analyze_start first
            on_event({"phase": "analyze_start", "message": "Analyzing with claude-sonnet-5..."})
            on_event({"phase": "tool_call", "message": "→ list_articles", "name": "list_articles"})
        return VERDICT

    monkeypatch.setattr(pipeline, "scrape_ticker", fake_scrape)
    monkeypatch.setattr(pipeline, "analyze", fake_analyze)
    return calls


def collect(**kw):
    events = []
    verdict = pipeline.run_pipeline("TEST", on_event=events.append, **kw)
    return verdict, events


def phases(events):
    return [e["phase"] for e in events]


# --- the event sequence ---------------------------------------------------

def test_run_pipeline_returns_a_verdict_and_emits_events(data_root, fakes):
    verdict, events = collect()
    assert verdict == VERDICT
    assert events, "the pipeline must report progress"
    assert phases(events)[-1] == "verdict"


def test_every_event_has_a_phase_and_a_human_message(data_root, fakes):
    _, events = collect()
    for e in events:
        assert e.get("phase"), e
        assert e.get("message"), e


def test_cold_start_scrapes_then_analyzes(data_root, fakes):
    _, events = collect()
    assert fakes["scrape"] == 1 and fakes["analyze"] == 1
    p = phases(events)
    assert "scrape_start" in p
    assert p.index("scrape_start") < p.index("analyze_start")


def test_verdict_event_carries_the_verdict(data_root, fakes):
    _, events = collect()
    final = events[-1]
    assert final["phase"] == "verdict"
    assert final["verdict"]["direction"] == "Bullish"
    assert final["verdict"]["conviction"] == 4


# --- the freshness gate ---------------------------------------------------

def test_fresh_cache_emits_no_scrape_events(data_root, fakes):
    seed()
    _, events = collect()
    assert fakes["scrape"] == 0
    assert "scrape_start" not in phases(events)
    assert "cache_hit" in phases(events)


def test_force_scrapes_even_when_fresh(data_root, fakes):
    seed()
    _, events = collect(force=True)
    assert fakes["scrape"] == 1
    assert "scrape_start" in phases(events)


def test_stale_cache_scrapes(data_root, fakes):
    seed(scraped="2020-01-01T00:00:00Z")
    _, events = collect()
    assert fakes["scrape"] == 1


def test_no_scrape_with_empty_disk_raises(data_root, fakes):
    with pytest.raises(pipeline.NoArticles):
        collect(no_scrape=True)
    assert fakes["scrape"] == 0


# --- errors propagate with their type intact ------------------------------

def test_blocked_error_propagates(data_root, monkeypatch, fakes):
    def blocked(*a, **k):
        raise BlockedError("no session")

    monkeypatch.setattr(pipeline, "scrape_ticker", blocked)
    with pytest.raises(BlockedError):
        collect()


def test_invalid_ticker_rejected_before_any_work(data_root, fakes):
    from src.ticker import InvalidTicker

    with pytest.raises(InvalidTicker):
        pipeline.run_pipeline("../etc", on_event=lambda e: None)
    assert fakes["scrape"] == 0 and fakes["analyze"] == 0


# --- ensure_articles is shared with --scrape-only -------------------------

def test_ensure_articles_scrapes_and_returns_articles(data_root, fakes):
    articles = pipeline.ensure_articles("TEST", force=True, on_event=lambda e: None)
    assert len(articles) == 3
    assert fakes["scrape"] == 1
    assert fakes["analyze"] == 0


def test_on_event_is_optional(data_root, fakes):
    assert pipeline.run_pipeline("TEST") == VERDICT
