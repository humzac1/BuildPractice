"""Web UI: routing, security boundary, and job lifecycle.

Fully offline — the pipeline is faked, no browser, no API, no outbound network.
The server binds an ephemeral port on loopback in a thread.
"""

import http.client
import json
import threading
import time

import pytest

from src import pipeline
from src.agent.schema import StockVerdict
from src.web import jobs, server

VERDICT = StockVerdict(
    ticker="TEST", direction="Bearish", conviction=2,
    rationale="The sources disagree.", articles_considered=["1", "2"],
    evidence_date_range="2026-08-21 to 2026-08-22",
)


@pytest.fixture(autouse=True)
def clean_registry():
    jobs.REGISTRY.reset()
    yield
    jobs.REGISTRY.reset()


@pytest.fixture
def live_server(monkeypatch, data_root):
    def fake_run(ticker, force=False, on_event=None, **kw):
        if on_event:
            on_event({"phase": "start", "message": f"Analyzing {ticker}."})
            on_event({"phase": "verdict", "verdict": VERDICT.model_dump(),
                      "message": "done"})
        return VERDICT

    monkeypatch.setattr(jobs, "run_pipeline", fake_run)

    httpd = server.make_server(port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def request(httpd, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
    headers = {"Content-Type": "application/json"} if body is not None else {}
    conn.request(method, path, json.dumps(body) if body is not None else None, headers)
    resp = conn.getresponse()
    payload = resp.read().decode()
    conn.close()
    return resp.status, payload


# --- the security boundary ------------------------------------------------

def test_server_binds_loopback_only():
    """This server drives a browser and spends API credit. It must not be
    reachable off-machine."""
    httpd = server.make_server(port=0)
    try:
        assert httpd.server_address[0] == "127.0.0.1"
        assert server.BIND_HOST == "127.0.0.1"
        assert "0.0.0.0" not in server.BIND_HOST
    finally:
        httpd.server_close()


@pytest.mark.parametrize("evil", ["../etc", "/etc/passwd", "", "NV DA", "A" * 40, "..%2f.."])
def test_bad_ticker_is_rejected_at_the_boundary(live_server, evil):
    status, body = request(live_server, "POST", "/api/analyze", {"ticker": evil})
    assert status == 400
    assert "error" in json.loads(body)


def test_bad_ticker_never_starts_a_job(live_server):
    request(live_server, "POST", "/api/analyze", {"ticker": "../etc"})
    assert jobs.REGISTRY.current() is None


def test_articles_route_rejects_bad_ticker(live_server):
    status, _ = request(live_server, "GET", "/api/articles/..%2f..%2fetc")
    assert status == 400


# --- routing --------------------------------------------------------------

def test_index_is_served(live_server):
    status, body = request(live_server, "GET", "/")
    assert status == 200
    assert "<!" in body or "<main" in body or "<form" in body


def test_unknown_route_is_404(live_server):
    status, _ = request(live_server, "GET", "/wat")
    assert status == 404


def test_unknown_api_route_is_404(live_server):
    status, _ = request(live_server, "GET", "/api/nope")
    assert status == 404


def test_analyze_returns_a_job_id(live_server):
    status, body = request(live_server, "POST", "/api/analyze", {"ticker": "test"})
    assert status == 200
    assert json.loads(body)["job_id"]


def test_analyze_normalizes_the_ticker(live_server):
    _, body = request(live_server, "POST", "/api/analyze", {"ticker": "  test  "})
    assert json.loads(body)["ticker"] == "TEST"


def test_articles_route_returns_metadata(live_server, data_root):
    from src.models import Article
    from src.storage import save_article
    save_article(Article(
        ticker="TEST", article_id="1", slug="s", url="u", title="A Title",
        author="An Author", published_at="2026-08-21T00:00:00Z",
        access="preview", body="x", word_count=1))

    status, body = request(live_server, "GET", "/api/articles/TEST")
    assert status == 200
    data = json.loads(body)["articles"]
    assert data[0]["title"] == "A Title"
    assert data[0]["access"] == "preview"
    assert "body" not in data[0], "the disclosure needs provenance, not article text"


# --- one job at a time ----------------------------------------------------

def test_second_concurrent_job_is_rejected_with_409(monkeypatch, data_root):
    release = threading.Event()

    def slow_run(ticker, force=False, on_event=None, **kw):
        release.wait(timeout=5)
        return VERDICT

    monkeypatch.setattr(jobs, "run_pipeline", slow_run)
    httpd = server.make_server(port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        first, _ = request(httpd, "POST", "/api/analyze", {"ticker": "TEST"})
        assert first == 200
        deadline = time.monotonic() + 3
        while jobs.REGISTRY.current() is None and time.monotonic() < deadline:
            time.sleep(0.01)

        status, body = request(httpd, "POST", "/api/analyze", {"ticker": "AAPL"})
        assert status == 409
        assert "already" in json.loads(body)["error"].lower()
    finally:
        release.set()
        httpd.shutdown()
        httpd.server_close()


def test_events_stream_ends_with_the_verdict(live_server):
    _, body = request(live_server, "POST", "/api/analyze", {"ticker": "TEST"})
    job_id = json.loads(body)["job_id"]

    conn = http.client.HTTPConnection("127.0.0.1", live_server.server_address[1], timeout=15)
    conn.request("GET", f"/api/events/{job_id}")
    resp = conn.getresponse()
    assert resp.status == 200
    assert resp.getheader("Content-Type").startswith("text/event-stream")
    raw = resp.read().decode()
    conn.close()

    events = [json.loads(line[len("data: "):])
              for line in raw.splitlines() if line.startswith("data: ")]
    assert events
    assert events[-1]["phase"] in ("verdict", "done")
    assert any(e["phase"] == "verdict" for e in events)
    verdict = next(e["verdict"] for e in events if e["phase"] == "verdict")
    assert verdict["direction"] == "Bearish"
    assert verdict["conviction"] == 2


def test_events_for_unknown_job_is_404(live_server):
    status, _ = request(live_server, "GET", "/api/events/nope")
    assert status == 404


def test_pipeline_error_reaches_the_stream_as_an_error_event(monkeypatch, data_root):
    from src.scraper.polite import BlockedError

    def blocked(ticker, force=False, on_event=None, **kw):
        raise BlockedError("no session. Run --login.")

    monkeypatch.setattr(jobs, "run_pipeline", blocked)
    httpd = server.make_server(port=0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        _, body = request(httpd, "POST", "/api/analyze", {"ticker": "TEST"})
        job_id = json.loads(body)["job_id"]
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=15)
        conn.request("GET", f"/api/events/{job_id}")
        raw = conn.getresponse().read().decode()
        conn.close()
        events = [json.loads(l[len("data: "):]) for l in raw.splitlines() if l.startswith("data: ")]
        err = [e for e in events if e["phase"] == "error"]
        assert err, events
        assert err[0]["kind"] == "BlockedError"
        assert "--login" in err[0]["message"]
    finally:
        httpd.shutdown()
        httpd.server_close()


# --- untrusted content ----------------------------------------------------

def test_page_renders_untrusted_text_with_textContent_not_innerHTML():
    """Article titles and rationale come from scraped third-party pages."""
    page = server.INDEX_HTML
    for sink in (".innerHTML", ".outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert sink not in page, f"untrusted strings must not reach {sink}"
    assert "textContent" in page


def test_malicious_article_title_is_not_injected(live_server, data_root):
    from src.models import Article
    from src.storage import save_article
    save_article(Article(
        ticker="TEST", article_id="1", slug="s", url="u",
        title="<script>window.pwned=1</script>", author="<img onerror=alert(1)>",
        published_at="2026-08-21T00:00:00Z", access="full", body="x", word_count=1))

    status, body = request(live_server, "GET", "/api/articles/TEST")
    assert status == 200
    # The API returns the raw value as JSON data; the page must never build
    # markup from it. JSON-encoding keeps it inert in transit.
    assert "<script>" not in body
    assert json.loads(body)["articles"][0]["title"] == "<script>window.pwned=1</script>"


# --- startup failures should read, not traceback ---------------------------

def test_busy_port_prints_a_clear_message_not_a_traceback(monkeypatch, capsys):
    """A second `python -m src.web` on the same port is a normal mistake."""
    from src.web import __main__ as web_main

    def busy(port):
        raise OSError(48, "Address already in use")

    monkeypatch.setattr(web_main, "make_server", busy)
    assert web_main.main(["--port", "8765", "--no-open"]) == 1

    err = capsys.readouterr().err.lower()
    assert "8765" in err
    assert "already" in err
    assert "traceback" not in err


def test_other_startup_errors_still_raise(monkeypatch):
    from src.web import __main__ as web_main

    def broken(port):
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(web_main, "make_server", broken)
    with pytest.raises(OSError):
        web_main.main(["--port", "80", "--no-open"])
