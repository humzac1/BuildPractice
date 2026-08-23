"""One article page → an :class:`Article`.

SA's DOM churns, so extraction tries the embedded state JSON first (most stable)
and falls back to CSS selectors on the article body container.
"""

import json
import re
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from .. import config
from ..models import Article, ArticleRef
from ..ticker import normalize_ticker
from .polite import detect_challenge, jitter_sleep

ARTICLE_URL_RE = re.compile(r"/article/(\d+)-([A-Za-z0-9_-]+)")

BODY_SELECTORS = (
    '[data-test-id="content-container"]',
    '[data-test-id="article-content"]',
    'div[data-test-id="post-content"]',
    "article div.paywall-full-content",
    "article",
)

PAYWALL_SELECTORS = (
    '[data-test-id="paywall"]',
    '[data-test-id="paywall-cta"]',
    ".paywall-banner",
    "#paywall",
)

# Chrome inside the body container that is not the author's text.
NOISE_SELECTORS = (
    "script", "style", "noscript", "figure", "aside",
    '[data-test-id="comments"]', '[data-test-id="paywall"]',
    '[data-test-id="ad-slot"]', '[data-test-id="disclosure"]',
)

# A usable body can be short — a paywalled teaser is a legitimate one-paragraph
# result. The higher floor only guards the state-JSON walk, so it doesn't latch
# onto some unrelated object that happens to have "content" and "title" keys.
MIN_BODY_CHARS = 60
MIN_PAYLOAD_CHARS = 120


class ParseError(RuntimeError):
    """Raised when neither extraction strategy yields usable article text."""


def normalize_timestamp(raw: str | None) -> str | None:
    """Coerce an SA timestamp to ``YYYY-MM-DDTHH:MM:SSZ``."""
    if not raw:
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return raw.strip() or None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ids_from_url(url: str) -> tuple[str | None, str | None]:
    match = ARTICLE_URL_RE.search(url or "")
    return (match.group(1), match.group(2)) if match else (None, None)


def _html_to_text(fragment: str) -> str:
    """Flatten an HTML fragment to paragraphs joined by blank lines."""
    soup = BeautifulSoup(fragment, "html.parser")
    for selector in NOISE_SELECTORS:
        for node in soup.select(selector):
            node.decompose()

    blocks = [
        node.get_text(" ", strip=True)
        for node in soup.find_all(["p", "h2", "h3", "li", "blockquote"])
    ]
    if not blocks:
        blocks = [soup.get_text(" ", strip=True)]
    return "\n\n".join(b for b in blocks if b)


def _find_article_payload(node):
    """Walk decoded state JSON for the object describing the article."""
    if isinstance(node, dict):
        content = node.get("content")
        if isinstance(content, str) and len(content) >= MIN_PAYLOAD_CHARS and node.get("title"):
            return node
        for value in node.values():
            found = _find_article_payload(value)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_article_payload(value)
            if found is not None:
                return found
    return None


def _from_state_json(soup) -> dict | None:
    """Strategy 1: the embedded SSR/Next.js state payload."""
    for script in soup.find_all("script"):
        raw = script.string or script.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        if script.get("id") != "__NEXT_DATA__" and script.get("type") != "application/json":
            # Also handle `window.__STATE__ = {...};` style bootstraps.
            match = re.search(r"=\s*(\{.*\})\s*;?\s*$", raw, re.DOTALL)
            if not match:
                continue
            raw = match.group(1)
        try:
            payload = _find_article_payload(json.loads(raw))
        except (json.JSONDecodeError, RecursionError):
            continue
        if payload:
            return payload
    return None


def _text_from_selectors(soup, selectors) -> str | None:
    for selector in selectors:
        node = soup.select_one(selector)
        if node is None:
            continue
        text = _html_to_text(str(node))
        if len(text) >= MIN_BODY_CHARS:
            return text
    return None


def _first_text(soup, selectors) -> str | None:
    for selector in selectors:
        node = soup.select_one(selector)
        if node is not None:
            text = node.get_text(" ", strip=True)
            if text:
                return text
    return None


def parse_article(html: str, ticker: str, url: str) -> Article:
    """Build an :class:`Article` from a fetched article page.

    Raises :class:`ParseError` when neither the state JSON nor the CSS fallback
    produces a usable body.
    """
    symbol = normalize_ticker(ticker)
    soup = BeautifulSoup(html, "html.parser")
    url_id, url_slug = _ids_from_url(url)

    paywalled = any(soup.select_one(sel) is not None for sel in PAYWALL_SELECTORS)

    body = ""
    title = author = published = None
    bullets: list[str] = []

    payload = _from_state_json(soup)
    if payload:
        body = _html_to_text(payload.get("content") or "")
        title = payload.get("title")
        published = normalize_timestamp(
            payload.get("publishOn") or payload.get("published_at") or payload.get("publishedAt")
        )
        raw_author = payload.get("author")
        if isinstance(raw_author, dict):
            author = raw_author.get("name")
        elif isinstance(raw_author, str):
            author = raw_author
        summary = payload.get("summary") or payload.get("summary_bullets")
        if isinstance(summary, list):
            bullets = [str(s).strip() for s in summary if str(s).strip()]
        if payload.get("isPaywalled") or payload.get("is_paywalled"):
            paywalled = True

    if len(body) < MIN_BODY_CHARS:
        # Strategy 2: CSS on the article-body container.
        body = _text_from_selectors(soup, BODY_SELECTORS) or ""

    if len(body) < MIN_BODY_CHARS:
        raise ParseError(
            f"Could not extract article text from {url}. Neither the embedded state "
            "JSON nor the body selectors matched — SA likely changed its markup. "
            "Re-run with --dump-html and update the selectors in src/scraper/article.py."
        )

    title = title or _first_text(soup, ('[data-test-id="post-title"]', "h1")) or (url_slug or "").replace("-", " ")
    author = author or _first_text(soup, ('[data-test-id="post-author-name"]', '[data-test-id="author-name"]', 'a[href^="/author/"]'))

    if not published:
        time_tag = soup.select_one('[data-test-id="post-date"][datetime]') or soup.select_one("time[datetime]")
        if time_tag:
            published = normalize_timestamp(time_tag["datetime"])

    if not bullets:
        summary_node = soup.select_one('[data-test-id="summary"]')
        if summary_node:
            bullets = [li.get_text(" ", strip=True) for li in summary_node.find_all("li")]
            bullets = [b for b in bullets if b]

    return Article(
        ticker=symbol,
        article_id=url_id or (str(payload.get("id")) if payload and payload.get("id") else ""),
        slug=url_slug or (payload.get("slug") if payload else "") or "",
        url=url,
        title=title.strip(),
        author=author,
        published_at=published,
        scraped_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        access="preview" if paywalled else "full",
        summary_bullets=bullets,
        body=body,
        word_count=len(body.split()),
    )


def fetch_article(page, ref: ArticleRef, ticker: str, budget, dump_html: bool = False) -> Article:
    """Load one article URL and parse it."""
    jitter_sleep(config.DELAY_BETWEEN_LOADS)
    budget.spend()
    page.goto(ref.url, timeout=config.NAV_TIMEOUT_MS, wait_until="domcontentloaded")
    jitter_sleep(config.DELAY_BEFORE_READ)
    detect_challenge(page)

    html = page.content()
    if dump_html:
        dump_page(html, f"article_{ref.article_id}.html")

    article = parse_article(html, ticker=ticker, url=ref.url)
    # The listing's timestamp is a decent fallback when the page omits one.
    if not article.published_at:
        article.published_at = ref.published_at
    if not article.title:
        article.title = ref.title
    return article


def dump_page(html: str, name: str):
    """Write a page to tests/fixtures/ so a selector break is a cheap fix."""
    config.FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    path = config.FIXTURES_DIR / name
    path.write_text(html)
    return path
