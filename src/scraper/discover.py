"""Listing page → the N most recent analysis articles."""

import re

from bs4 import BeautifulSoup

from .. import config
from ..models import ArticleRef
from ..ticker import normalize_ticker
from .article import ParseError, normalize_timestamp, parse_listing_date
from .polite import guard_or_dump, jitter_sleep

# /article/<id>-<slug> is the stable shape; news and instablogs use other prefixes.
ARTICLE_HREF_RE = re.compile(r"^(?:https?://(?:www\.)?seekingalpha\.com)?/article/(\d+)-([A-Za-z0-9_-]+)")


def listing_url(ticker: str) -> str:
    return f"{config.SA_BASE}/symbol/{normalize_ticker(ticker)}/analysis"


def _published_near(link) -> str | None:
    """Find the timestamp belonging to a listing entry, walking outward.

    Prefers a machine-readable <time datetime>, but the live listing has none —
    it renders relative text ("Today, 10:47 AM") in [data-test-id=post-list-date].
    """
    node = link
    for _ in range(6):
        if node is None or not hasattr(node, "find"):
            break

        time_tag = node.find("time", attrs={"datetime": True})
        if time_tag:
            return normalize_timestamp(time_tag["datetime"])

        date_node = node.select_one('[data-test-id="post-list-date"]')
        if date_node:
            parsed = parse_listing_date(date_node.get_text(" ", strip=True))
            if parsed:
                return parsed

        node = node.parent
    return None


def parse_listing(html: str, limit: int = config.ARTICLES_PER_RUN) -> list[ArticleRef]:
    """Extract article references from an analysis listing page.

    SA lists newest first, so DOM order is recency order. Duplicate links
    (promo blocks re-link the same article) collapse to one ref.
    """
    soup = BeautifulSoup(html, "html.parser")

    refs: list[ArticleRef] = []
    seen: set[str] = set()

    for link in soup.find_all("a", href=True):
        match = ARTICLE_HREF_RE.match(link["href"].strip())
        if not match:
            continue

        article_id, slug = match.group(1), match.group(2)
        if article_id in seen:
            continue
        seen.add(article_id)

        title = link.get_text(strip=True)
        refs.append(
            ArticleRef(
                article_id=article_id,
                slug=slug,
                url=f"{config.SA_BASE}/article/{article_id}-{slug}",
                title=title,
                published_at=_published_near(link),
            )
        )
        if len(refs) >= limit:
            break

    if not refs:
        raise ParseError(
            "No /article/<id>-<slug> links found on the analysis listing page. "
            "Either the ticker has no analysis coverage or SA changed its markup — "
            "re-run with --dump-html and check tests/fixtures/."
        )
    return refs


def discover_articles(page, ticker: str, budget, dump_html: bool = False) -> list[ArticleRef]:
    """Load the analysis listing for ``ticker`` and return the most recent refs."""
    symbol = normalize_ticker(ticker)
    budget.spend()
    page.goto(listing_url(symbol), timeout=config.NAV_TIMEOUT_MS, wait_until="domcontentloaded")
    jitter_sleep(config.DELAY_BEFORE_READ)
    html = guard_or_dump(page, f"analysis_listing_{symbol}", dump_html)
    return parse_listing(html, limit=config.ARTICLES_PER_RUN)
