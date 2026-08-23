"""CLI entry point.

    python -m src.main --login
    python -m src.main NVDA [--force] [--headless] [--dump-html]
"""

import argparse
import sys

from . import config, storage
from .agent import analyze
from .agent.schema import StockVerdict
from .scraper import scrape_ticker
from .scraper.article import ParseError
from .scraper.polite import BlockedError, BudgetExceeded
from .ticker import InvalidTicker, normalize_ticker


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.main",
        description="Scrape recent Seeking Alpha analysis for a ticker and get a "
                    "Bullish/Bearish call with a conviction score.",
    )
    parser.add_argument("ticker", nargs="?", help="Stock ticker, e.g. NVDA")
    parser.add_argument("--login", action="store_true",
                        help="Open a browser to sign in to Seeking Alpha by hand, then exit.")
    parser.add_argument("--force", action="store_true",
                        help="Re-scrape even if cached articles are still fresh.")
    parser.add_argument("--headless", action="store_true",
                        help="Run the browser headless (SA's bot detection is harsher on it).")
    parser.add_argument("--dump-html", action="store_true",
                        help="Save fetched pages to tests/fixtures/ for selector debugging.")
    parser.add_argument("--no-scrape", action="store_true",
                        help="Analyze whatever is already on disk; never open a browser.")
    parser.add_argument("--scrape-only", action="store_true",
                        help="Scrape and save articles, then exit without calling the API.")
    return parser


def render(verdict: StockVerdict) -> str:
    bar = "█" * verdict.conviction + "░" * (5 - verdict.conviction)
    return "\n".join([
        "",
        "=" * 68,
        f"  {verdict.ticker}   {verdict.direction.upper()}   conviction {verdict.conviction}/5  {bar}",
        "=" * 68,
        "",
        f"  {verdict.rationale}",
        "",
        f"  evidence:  {verdict.evidence_date_range}",
        f"  articles:  {', '.join(verdict.articles_considered) or 'none cited'}",
        "=" * 68,
        "",
    ])


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.login:
        from .scraper.session import run_login
        return 0 if run_login() else 1

    if not args.ticker:
        build_parser().print_help()
        return 2

    try:
        symbol = normalize_ticker(args.ticker)
    except InvalidTicker as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.no_scrape and args.scrape_only:
        print("error: --no-scrape and --scrape-only are mutually exclusive.", file=sys.stderr)
        return 2

    try:
        if args.scrape_only:
            # Deliberately never reaches the agent: the scraper and the API are
            # independently blockable, so they are independently runnable.
            articles = scrape_ticker(symbol, headless=args.headless, dump_html=args.dump_html)
            print(f"\nSaved {len(articles)} article(s) to {storage.article_dir(symbol)}.")
            print("No API call was made. Run without --scrape-only to get a verdict.")
            return 0

        if args.no_scrape:
            if not storage.load_articles(symbol):
                print(f"error: no articles on disk for {symbol}, and --no-scrape was given.",
                      file=sys.stderr)
                return 1
        elif storage.is_fresh(symbol) and not args.force:
            count = len(storage.load_articles(symbol))
            print(f"Using {count} cached articles for {symbol} "
                  f"(fresher than {config.SCRAPE_TTL_HOURS}h; --force to re-scrape).")
        else:
            scrape_ticker(symbol, headless=args.headless, dump_html=args.dump_html)

        verdict = analyze(symbol)

    except BlockedError as exc:
        print(f"\nblocked: {exc}", file=sys.stderr)
        return 1
    except BudgetExceeded as exc:
        print(f"\nstopped: {exc}", file=sys.stderr)
        return 1
    except ParseError as exc:
        print(f"\nparse failure: {exc}", file=sys.stderr)
        return 1
    except InvalidTicker as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(render(verdict))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
