"""The run sequence, shared by the CLI and the web UI.

There is exactly one implementation of "ticker in, verdict out". Both front
ends call it and differ only in how they render the events it emits — if they
diverged, the UI would quietly become a second pipeline with its own bugs.
"""

from typing import Callable

from . import config, storage
from .agent import analyze
from .agent.schema import StockVerdict
from .models import Article
from .scraper import scrape_ticker
from .ticker import normalize_ticker

OnEvent = Callable[[dict], None] | None


class NoArticles(RuntimeError):
    """Raised when there is nothing on disk and scraping was not permitted."""


def _emitter(on_event: OnEvent):
    return on_event or (lambda event: None)


def ensure_articles(
    ticker: str,
    force: bool = False,
    headless: bool = False,
    dump_html: bool = False,
    no_scrape: bool = False,
    on_event: OnEvent = None,
) -> list[Article]:
    """Return the articles for ``ticker``, scraping only when needed.

    Shared with ``--scrape-only`` so the freshness gate has one definition.
    """
    symbol = normalize_ticker(ticker)
    emit = _emitter(on_event)

    if no_scrape:
        articles = storage.load_articles(symbol)
        if not articles:
            raise NoArticles(
                f"No articles on disk for {symbol}, and scraping was not permitted."
            )
        emit({"phase": "cache_hit", "count": len(articles),
              "message": f"Using {len(articles)} cached articles for {symbol}."})
        return articles

    if storage.is_fresh(symbol) and not force:
        articles = storage.load_articles(symbol)
        emit({"phase": "cache_hit", "count": len(articles),
              "message": f"Using {len(articles)} cached articles for {symbol} "
                         f"(fresher than {config.SCRAPE_TTL_HOURS}h; "
                         f"--force to re-scrape)."})
        return articles

    emit({"phase": "scrape_start", "ticker": symbol,
          "message": f"Opening a browser to scrape Seeking Alpha for {symbol}..."})
    scrape_ticker(symbol, headless=headless, dump_html=dump_html, on_event=emit)
    articles = storage.load_articles(symbol)
    emit({"phase": "scrape_done", "count": len(articles),
          "message": f"Saved {len(articles)} article(s) for {symbol}."})
    return articles


def run_pipeline(
    ticker: str,
    force: bool = False,
    headless: bool = False,
    dump_html: bool = False,
    no_scrape: bool = False,
    on_event: OnEvent = None,
) -> StockVerdict:
    """Ticker in, validated verdict out. Progress arrives via ``on_event``."""
    symbol = normalize_ticker(ticker)
    emit = _emitter(on_event)

    emit({"phase": "start", "ticker": symbol, "message": f"Run started for {symbol}."})
    ensure_articles(symbol, force=force, headless=headless, dump_html=dump_html,
                    no_scrape=no_scrape, on_event=emit)

    verdict = analyze(symbol, on_event=emit)
    emit({"phase": "verdict", "verdict": verdict.model_dump(),
          "message": f"{symbol}: {verdict.direction}, conviction {verdict.conviction}/5"})
    return verdict


def article_summaries(ticker: str) -> list[dict]:
    """Source metadata for the UI's disclosure — no bodies, just provenance."""
    return [
        {
            "article_id": a.article_id,
            "title": a.title,
            "author": a.author or "unknown",
            "published_at": (a.published_at or "")[:10],
            "word_count": a.word_count,
            "access": a.access,
            "url": a.url,
        }
        for a in storage.load_articles(normalize_ticker(ticker))
    ]
