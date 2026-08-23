"""The agent's view of the data folder.

Both tools are read-only and path-scoped: they re-run ``normalize_ticker`` and
resolve inside ``data/`` before touching disk, so a model-supplied argument
cannot reach anything else on the filesystem.
"""

import re

from anthropic import beta_tool

from .. import storage
from ..ticker import normalize_ticker

ARTICLE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _no_articles(symbol: str) -> str:
    return (
        f"No articles are available for {symbol}. Nothing has been scraped for this "
        "ticker, so there is no evidence to reason from."
    )


def list_articles(ticker: str) -> str:
    """List the scraped analysis articles available for a ticker.

    Returns id, title, author, publish date, word count, and access level for
    each article, newest first.

    Args:
        ticker: The stock ticker symbol, e.g. NVDA.
    """
    symbol = normalize_ticker(ticker)
    articles = storage.load_articles(symbol)
    if not articles:
        return _no_articles(symbol)

    lines = [f"{len(articles)} article(s) available for {symbol}, newest first:", ""]
    for a in articles:
        lines.append(f"- id: {a.article_id}")
        lines.append(f"  title: {a.title}")
        lines.append(f"  author: {a.author or 'unknown'}")
        lines.append(f"  published: {(a.published_at or 'unknown')[:10]}")
        lines.append(f"  word_count: {a.word_count}")
        lines.append(f"  access: {a.access}")
        lines.append("")
    lines.append("Call read_article for each id before forming a view.")
    return "\n".join(lines)


def read_article(ticker: str, article_id: str) -> str:
    """Read the full text of one scraped analysis article.

    Args:
        ticker: The stock ticker symbol, e.g. NVDA.
        article_id: The article id as reported by list_articles.
    """
    symbol = normalize_ticker(ticker)
    articles = storage.load_articles(symbol)
    if not articles:
        return _no_articles(symbol)

    wanted = str(article_id).strip()
    if not ARTICLE_ID_RE.match(wanted):
        available = ", ".join(a.article_id for a in articles)
        return (
            f"Invalid article id {article_id!r}. Ids are short alphanumeric strings. "
            f"Available ids for {symbol}: {available}"
        )

    match = next((a for a in articles if a.article_id == wanted), None)
    if match is None:
        available = ", ".join(a.article_id for a in articles)
        return (
            f"No article with id {wanted} for {symbol}. "
            f"Available ids: {available}"
        )

    header = [
        f"title: {match.title}",
        f"author: {match.author or 'unknown'}",
        f"published: {match.published_at or 'unknown'}",
        f"access: {match.access}",
        f"word_count: {match.word_count}",
        f"url: {match.url}",
    ]
    if match.access == "preview":
        header.append(
            "NOTE: this is preview text only — the full article is behind the "
            "paywall. Treat its conclusions as partially supported."
        )
    if match.summary_bullets:
        header.append("summary_bullets:")
        header.extend(f"  - {b}" for b in match.summary_bullets)

    return "\n".join(header) + "\n\n---\n\n" + match.body


# The decorated forms handed to the tool runner. The plain functions above stay
# importable so the tests exercise the same code the model calls.
list_articles_tool = beta_tool(list_articles)
read_article_tool = beta_tool(read_article)

AGENT_TOOLS = [list_articles_tool, read_article_tool]
