"""The filesystem is the seam between the scraper and the agent.

Articles land in ``data/<TICKER>/<YYYY-MM-DD>_<article_id>.json`` — the date
prefix sorts chronologically and the id makes the filename a dedupe key.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from .models import Article
from .ticker import normalize_ticker

_UNDATED = "0000-00-00"


def article_dir(ticker: str) -> Path:
    """Directory holding one ticker's articles.

    Re-validates the ticker, so this is safe to call with model- or
    user-supplied input.
    """
    symbol = normalize_ticker(ticker)
    root = config.DATA_DIR.resolve()
    path = (root / symbol).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"resolved path {path} escapes the data directory {root}")
    return path


def _date_prefix(article: Article) -> str:
    if not article.published_at:
        return _UNDATED
    return article.published_at[:10]


def article_path(article: Article) -> Path:
    return article_dir(article.ticker) / f"{_date_prefix(article)}_{article.article_id}.json"


def save_article(article: Article) -> Path:
    """Write one article, replacing any earlier copy with the same id."""
    directory = article_dir(article.ticker)
    directory.mkdir(parents=True, exist_ok=True)

    # An article's publish date can be revised between scrapes; drop any
    # stale-named copy so the id stays unique on disk.
    for existing in directory.glob(f"*_{article.article_id}.json"):
        existing.unlink()

    path = article_path(article)
    path.write_text(json.dumps(article.to_dict(), indent=2, ensure_ascii=False))
    return path


def load_articles(ticker: str) -> list[Article]:
    """Load a ticker's articles, newest publish date first.

    Unreadable files are skipped rather than failing the run — a half-written
    JSON from an interrupted scrape shouldn't block analysis of the rest.
    """
    directory = article_dir(ticker)
    if not directory.is_dir():
        return []

    articles: list[Article] = []
    for path in sorted(directory.glob("*.json")):
        try:
            articles.append(Article.from_dict(json.loads(path.read_text())))
        except (json.JSONDecodeError, TypeError, ValueError, OSError):
            continue

    articles.sort(key=lambda a: (a.published_at or "", a.article_id), reverse=True)
    return articles


def _parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def is_fresh(ticker: str) -> bool:
    """True when the cache can stand in for a scrape.

    Requires at least ``ARTICLES_PER_RUN`` articles on disk and the newest
    ``scraped_at`` younger than ``SCRAPE_TTL_HOURS``.
    """
    articles = load_articles(ticker)
    if len(articles) < config.ARTICLES_PER_RUN:
        return False

    stamps = [ts for ts in (_parse_ts(a.scraped_at) for a in articles) if ts]
    if not stamps:
        return False

    age = datetime.now(timezone.utc) - max(stamps)
    return age <= timedelta(hours=config.SCRAPE_TTL_HOURS)
