"""Playwright-driven Seeking Alpha scraper."""

from .. import config, storage
from ..models import Article
from ..ticker import normalize_ticker
from .article import ParseError, fetch_article, parse_article  # noqa: F401
from .discover import discover_articles, parse_listing  # noqa: F401
from .polite import BlockedError, BudgetExceeded, RequestBudget  # noqa: F401
from .session import browser_context, open_page, require_session, run_login  # noqa: F401


def scrape_ticker(ticker: str, headless: bool = False, dump_html: bool = False,
                  on_event=None) -> list[Article]:
    """Scrape the most recent analysis articles for ``ticker`` and save them.

    One browser context, one page-load budget, no retries into a block.

    ``on_event`` receives progress dicts. Defaulting it to printing keeps the
    CLI's output identical; the web UI passes a callback that pushes onto an
    SSE queue instead. Progress is reported through this seam rather than by
    capturing stdout.
    """
    emit = on_event or (lambda event: print(event["message"]))
    symbol = normalize_ticker(ticker)
    budget = RequestBudget()
    saved: list[Article] = []

    with browser_context(headless=headless) as context:
        require_session(context)
        page = open_page(context)

        refs = discover_articles(page, symbol, budget, dump_html=dump_html)
        emit({"phase": "discovered", "count": len(refs),
              "message": f"Found {len(refs)} recent analysis articles for {symbol}."})

        for ref in refs:
            try:
                article = fetch_article(page, ref, symbol, budget, dump_html=dump_html)
            except ParseError as exc:
                emit({"phase": "article_skipped", "article_id": ref.article_id,
                      "message": f"  ! skipping {ref.article_id}: {exc}"})
                continue
            except BudgetExceeded as exc:
                emit({"phase": "budget_exhausted",
                      "message": f"  ! stopping early: {exc}"})
                break

            storage.save_article(article)
            saved.append(article)
            emit({"phase": "article_saved", "article_id": article.article_id,
                  "title": article.title, "access": article.access,
                  "word_count": article.word_count,
                  "message": f"  + {article.article_id} [{article.access}, "
                             f"{article.word_count} words] {article.title}"})

    if not saved:
        raise ParseError(
            f"No articles could be extracted for {symbol}. "
            "Re-run with --dump-html to capture the pages for inspection."
        )
    return saved
