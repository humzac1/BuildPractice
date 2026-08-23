"""The agent's tools are read-only and path-scoped. These tests prove both."""

import json

import pytest

from src.agent import tools
from src.models import Article
from src.storage import save_article
from src.ticker import InvalidTicker


@pytest.fixture
def test_ticker(data_root):
    """A fixture data/TEST/ directory with two articles."""
    save_article(Article(
        ticker="TEST", article_id="111", slug="test-bull-case",
        url="https://seekingalpha.com/article/111-test-bull-case",
        title="TEST: The Bull Case Is Intact", author="Bull Analyst",
        published_at="2026-08-19T13:05:00Z", scraped_at="2026-08-22T21:30:00Z",
        access="full", summary_bullets=["Margins expanding."],
        body="Revenue grew 40% and margins expanded.\n\nGuidance was raised.",
        word_count=11,
    ))
    save_article(Article(
        ticker="TEST", article_id="222", slug="test-the-risk",
        url="https://seekingalpha.com/article/222-test-the-risk",
        title="TEST: The Risk Nobody Prices", author="Bear Analyst",
        published_at="2026-07-30T09:00:00Z", scraped_at="2026-08-22T21:30:00Z",
        access="preview", summary_bullets=[],
        body="Customer concentration is the overhang.",
        word_count=5,
    ))
    return "TEST"


# --- list_articles ------------------------------------------------------

def test_list_articles_returns_both_articles(test_ticker):
    out = tools.list_articles("TEST")
    assert "111" in out and "222" in out


def test_list_articles_reports_the_metadata_the_prompt_promises(test_ticker):
    out = tools.list_articles("TEST")
    for expected in ("TEST: The Bull Case Is Intact", "Bull Analyst", "2026-08-19",
                     "full", "preview", "11"):
        assert expected in out, f"missing {expected!r} from:\n{out}"


def test_list_articles_does_not_leak_the_body(test_ticker):
    assert "Revenue grew 40%" not in tools.list_articles("TEST")


def test_list_articles_on_empty_ticker_says_so(data_root):
    out = tools.list_articles("AAPL")
    assert "no articles" in out.lower()


def test_list_articles_is_newest_first(test_ticker):
    out = tools.list_articles("TEST")
    assert out.index("111") < out.index("222")


# --- read_article -------------------------------------------------------

def test_read_article_returns_the_body(test_ticker):
    out = tools.read_article("TEST", "111")
    assert "Revenue grew 40% and margins expanded." in out


def test_read_article_includes_access_level(test_ticker):
    assert "preview" in tools.read_article("TEST", "222").lower()


def test_read_article_unknown_id_lists_what_exists(test_ticker):
    out = tools.read_article("TEST", "999")
    assert "999" in out and "111" in out


def test_read_article_on_empty_ticker(data_root):
    assert "no articles" in tools.read_article("AAPL", "111").lower()


# --- path scoping -------------------------------------------------------

@pytest.mark.parametrize("evil", ["../../etc", "../TEST", "/etc/passwd", "..", "TEST/../..", ""])
def test_tools_reject_malicious_tickers(data_root, evil):
    with pytest.raises(InvalidTicker):
        tools.list_articles(evil)
    with pytest.raises(InvalidTicker):
        tools.read_article(evil, "111")


def test_read_article_rejects_traversal_in_the_article_id(test_ticker, tmp_path):
    """article_id is interpolated into a glob — it must not escape the ticker dir."""
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"body": "SECRET"}))
    out = tools.read_article("TEST", "../../../" + str(secret))
    assert "SECRET" not in out


def test_tools_are_read_only(test_ticker, data_root):
    before = {p.name: p.read_bytes() for p in (data_root / "TEST").glob("*.json")}
    tools.list_articles("TEST")
    tools.read_article("TEST", "111")
    after = {p.name: p.read_bytes() for p in (data_root / "TEST").glob("*.json")}
    assert before == after


# --- the decorated tools the runner receives ----------------------------

def test_tools_are_registered_as_beta_tools():
    for tool in (tools.list_articles_tool, tools.read_article_tool):
        assert hasattr(tool, "name")
    assert {t.name for t in tools.AGENT_TOOLS} == {"list_articles", "read_article"}


def test_tool_descriptions_are_present():
    for tool in tools.AGENT_TOOLS:
        assert tool.description and len(tool.description) > 20


def test_tool_params_are_json_serializable():
    """Phase 2 uses messages.parse, which will not serialize BetaFunctionTool
    objects — it needs plain dicts. Regression guard for that crash."""
    import json

    from src.agent.analyze import tool_params

    params = tool_params()
    json.dumps(params)  # must not raise
    assert {p["name"] for p in params} == {"list_articles", "read_article"}
    for p in params:
        assert p["description"] and p["input_schema"]["type"] == "object"
