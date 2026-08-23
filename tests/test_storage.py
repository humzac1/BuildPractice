from datetime import datetime, timedelta, timezone

import pytest

from src import config, storage
from src.models import Article
from src.ticker import InvalidTicker


def make_article(article_id="4939363", ticker="NVDA", published="2026-08-19", scraped=None, body="hello world"):
    scraped = scraped or datetime.now(timezone.utc)
    return Article(
        ticker=ticker,
        article_id=article_id,
        slug="nvidia-real-test",
        url=f"https://seekingalpha.com/article/{article_id}-nvidia-real-test",
        title="NVIDIA: The Real Test",
        author="Some Analyst",
        published_at=f"{published}T13:05:00Z",
        scraped_at=scraped.strftime("%Y-%m-%dT%H:%M:%SZ"),
        access="full",
        summary_bullets=["a bullet"],
        body=body,
        word_count=len(body.split()),
    )


def test_article_dir_is_inside_data_and_named_for_ticker(data_root):
    path = storage.article_dir("nvda")
    assert path == data_root / "NVDA"
    assert path.resolve().is_relative_to(data_root.resolve())


def test_article_dir_rejects_traversal(data_root):
    with pytest.raises(InvalidTicker):
        storage.article_dir("../../etc")


def test_save_then_load_round_trips(data_root):
    original = make_article()
    storage.save_article(original)

    loaded = storage.load_articles("NVDA")
    assert len(loaded) == 1
    assert loaded[0] == original


def test_filename_sorts_chronologically_and_encodes_id(data_root):
    storage.save_article(make_article(article_id="111", published="2026-08-19"))
    storage.save_article(make_article(article_id="222", published="2026-07-01"))

    names = sorted(p.name for p in storage.article_dir("NVDA").glob("*.json"))
    assert names == ["2026-07-01_222.json", "2026-08-19_111.json"]


def test_load_returns_newest_first(data_root):
    storage.save_article(make_article(article_id="111", published="2026-07-01"))
    storage.save_article(make_article(article_id="222", published="2026-08-19"))

    loaded = storage.load_articles("NVDA")
    assert [a.article_id for a in loaded] == ["222", "111"]


def test_resaving_same_article_id_dedupes(data_root):
    storage.save_article(make_article(article_id="111", body="first version"))
    storage.save_article(make_article(article_id="111", body="second version"))

    loaded = storage.load_articles("NVDA")
    assert len(loaded) == 1
    assert loaded[0].body == "second version"


def test_load_articles_on_missing_ticker_dir_returns_empty(data_root):
    assert storage.load_articles("AAPL") == []


def test_load_articles_skips_corrupt_json(data_root):
    storage.save_article(make_article())
    (storage.article_dir("NVDA") / "2026-01-01_bogus.json").write_text("{not json")

    loaded = storage.load_articles("NVDA")
    assert len(loaded) == 1


def test_is_fresh_false_with_fewer_than_three_articles(data_root):
    for i in range(2):
        storage.save_article(make_article(article_id=str(i), published=f"2026-08-1{i}"))
    assert storage.is_fresh("NVDA") is False


def test_is_fresh_true_with_three_recent_articles(data_root):
    for i in range(3):
        storage.save_article(make_article(article_id=str(i), published=f"2026-08-1{i}"))
    assert storage.is_fresh("NVDA") is True


def test_is_fresh_false_when_newest_is_older_than_ttl(data_root):
    stale = datetime.now(timezone.utc) - timedelta(hours=config.SCRAPE_TTL_HOURS + 1)
    for i in range(3):
        storage.save_article(make_article(article_id=str(i), published=f"2026-08-1{i}", scraped=stale))
    assert storage.is_fresh("NVDA") is False


def test_is_fresh_at_the_ttl_boundary(data_root):
    """Just inside the TTL is fresh; just outside is not."""
    inside = datetime.now(timezone.utc) - timedelta(hours=config.SCRAPE_TTL_HOURS, minutes=-1)
    for i in range(3):
        storage.save_article(make_article(article_id=str(i), published=f"2026-08-1{i}", scraped=inside))
    assert storage.is_fresh("NVDA") is True

    outside = datetime.now(timezone.utc) - timedelta(hours=config.SCRAPE_TTL_HOURS, minutes=1)
    for i in range(3):
        storage.save_article(make_article(article_id=str(i), published=f"2026-08-1{i}", scraped=outside))
    assert storage.is_fresh("NVDA") is False


def test_is_fresh_false_when_scraped_at_is_missing(data_root):
    for i in range(3):
        a = make_article(article_id=str(i), published=f"2026-08-1{i}")
        a.scraped_at = None
        storage.save_article(a)
    assert storage.is_fresh("NVDA") is False


def test_is_fresh_on_empty_ticker_dir(data_root):
    assert storage.is_fresh("AAPL") is False
