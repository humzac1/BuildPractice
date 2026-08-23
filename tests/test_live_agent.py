"""One real Sonnet 5 call end-to-end.

Skipped unless ANTHROPIC_LIVE_TEST=1. Everything else in the suite is offline.
"""

import os

import pytest

from src.agent import analyze
from src.agent.schema import StockVerdict
from src.models import Article
from src.storage import save_article

pytestmark = pytest.mark.live

live_only = pytest.mark.skipif(
    os.environ.get("ANTHROPIC_LIVE_TEST") != "1",
    reason="set ANTHROPIC_LIVE_TEST=1 to run the live API test",
)

FIXTURE_ARTICLES = [
    Article(
        ticker="TEST", article_id="111", slug="test-blackwell-ramp-is-real",
        url="https://seekingalpha.com/article/111-test-blackwell-ramp-is-real",
        title="TEST Corp: The Ramp Is Real", author="Bull Analyst",
        published_at="2026-08-19T13:05:00Z", scraped_at="2026-08-22T21:30:00Z",
        access="full",
        summary_bullets=["Guidance raised twice.", "Backlog covers three quarters."],
        body=(
            "TEST Corp raised full-year guidance for the second consecutive quarter, "
            "to $4.20 billion from $3.85 billion.\n\n"
            "Management disclosed a backlog covering roughly three quarters of "
            "production, and said supply, not demand, is the constraint.\n\n"
            "Gross margin expanded 240 basis points year over year to 61.3%.\n\n"
            "I rate the shares a buy. The guidance raise is the concrete catalyst."
        ),
        word_count=70,
    ),
    Article(
        ticker="TEST", article_id="222", slug="test-margins-have-room",
        url="https://seekingalpha.com/article/222-test-margins-have-room",
        title="TEST Corp: Margins Still Have Room", author="Second Analyst",
        published_at="2026-08-14T09:30:00Z", scraped_at="2026-08-22T21:30:00Z",
        access="full", summary_bullets=["Operating leverage is not priced in."],
        body=(
            "The market is treating TEST Corp's 61% gross margin as a peak. "
            "The mix shift toward the higher-priced product line argues otherwise.\n\n"
            "Operating expenses grew 9% against 34% revenue growth, which is the "
            "definition of operating leverage.\n\n"
            "Shares remain attractive at these levels."
        ),
        word_count=55,
    ),
    Article(
        ticker="TEST", article_id="333", slug="test-the-concentration-risk",
        url="https://seekingalpha.com/article/333-test-the-concentration-risk",
        title="TEST Corp: The Concentration Risk Nobody Prices",
        author="Bear Analyst",
        published_at="2026-07-30T16:45:00Z", scraped_at="2026-08-22T21:30:00Z",
        access="preview", summary_bullets=[],
        body=(
            "Four customers account for 71% of TEST Corp revenue, and the largest "
            "alone is 29%. That is the risk nobody is pricing."
        ),
        word_count=28,
    ),
]


@pytest.fixture
def live_ticker(data_root):
    for article in FIXTURE_ARTICLES:
        save_article(article)
    return "TEST"


@live_only
def test_live_agent_returns_a_validated_verdict(live_ticker):
    verdict = analyze("TEST", verbose=False)

    assert isinstance(verdict, StockVerdict)
    assert verdict.ticker == "TEST"
    assert verdict.direction in ("Bullish", "Bearish")
    assert 1 <= verdict.conviction <= 5
    assert verdict.rationale.strip()
    assert verdict.articles_considered, "the agent must cite the articles it used"
    assert set(verdict.articles_considered) <= {"111", "222", "333"}
    assert verdict.evidence_date_range.strip()


@live_only
def test_live_agent_grounds_itself_in_the_retrieved_articles(live_ticker):
    """The rationale should reflect what the fixtures actually say."""
    verdict = analyze("TEST", verbose=False)
    lowered = verdict.rationale.lower()
    assert any(
        term in lowered
        for term in ("guidance", "margin", "backlog", "concentration", "customer", "leverage")
    ), f"rationale looks ungrounded: {verdict.rationale!r}"
