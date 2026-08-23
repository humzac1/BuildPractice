"""Playwright-driven Seeking Alpha scraper."""

from .. import config, storage
from ..models import Article
from ..ticker import normalize_ticker
from .article import ParseError, fetch_article, parse_article  # noqa: F401
from .discover import discover_articles, parse_listing  # noqa: F401
from .polite import BlockedError, BudgetExceeded, RequestBudget  # noqa: F401
from .session import browser_context, open_page, require_session, run_login  # noqa: F401


def scrape_ticker(ticker: str, headless: bool = False, dump_html: bool = False) -> list[Article]:
    """Scrape the most recent analysis articles for ``ticker`` and save them.

    One browser context, one page-load budget, no retries into a block.
    """
    symbol = normalize_ticker(ticker)
    budget = RequestBudget()
    saved: list[Article] = []

    with browser_context(headless=headless) as context:
        require_session(context)
        page = open_page(context)

        refs = discover_articles(page, symbol, budget)
        if dump_html:
            from .article import dump_page

            dump_page(page.content(), f"analysis_listing_{symbol}.html")

        print(f"Found {len(refs)} recent analysis articles for {symbol}.")

        for ref in refs:
            try:
                article = fetch_article(page, ref, symbol, budget, dump_html=dump_html)
            except ParseError as exc:
                print(f"  ! skipping {ref.article_id}: {exc}")
                continue
            except BudgetExceeded as exc:
                print(f"  ! stopping early: {exc}")
                break

            storage.save_article(article)
            saved.append(article)
            print(f"  + {article.article_id} [{article.access}, {article.word_count} words] {article.title}")

    if not saved:
        raise ParseError(
            f"No articles could be extracted for {symbol}. "
            "Re-run with --dump-html to capture the pages for inspection."
        )
    return saved
