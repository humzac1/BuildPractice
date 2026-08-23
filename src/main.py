"""CLI entry point.

    python -m src.main --login
    python -m src.main NVDA [--force] [--headless] [--dump-html]
"""

import argparse
import sys

from . import storage
from .agent.schema import StockVerdict
from .pipeline import NoArticles, ensure_articles, run_pipeline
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

    # The CLI's only job here is turning events into printed lines. The run
    # sequence itself lives in pipeline.py, shared with the web UI.
    def report(event):
        print(event["message"])

    try:
        if args.scrape_only:
            # Deliberately never reaches the agent: the scraper and the API are
            # independently blockable, so they are independently runnable.
            articles = ensure_articles(symbol, force=True, headless=args.headless,
                                       dump_html=args.dump_html, on_event=report)
            print(f"\nSaved {len(articles)} article(s) to {storage.article_dir(symbol)}.")
            print("No API call was made. Run without --scrape-only to get a verdict.")
            return 0

        verdict = run_pipeline(
            symbol,
            force=args.force,
            headless=args.headless,
            dump_html=args.dump_html,
            no_scrape=args.no_scrape,
            on_event=report,
        )

    except NoArticles as exc:
        # pipeline.py stays front-end neutral; the flag hint belongs here.
        print(f"error: {exc} Drop --no-scrape to fetch them.", file=sys.stderr)
        return 1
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
