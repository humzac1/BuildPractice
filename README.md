# Seeking Alpha → LLM Stock Sentiment

A ticker in, a directional call out. Playwright pulls the three most recent
Seeking Alpha analysis articles for a symbol onto disk as JSON, then a Claude
agent reads them through tools and emits a validated Bullish/Bearish verdict
with a 1–5 conviction score.

Articles land on disk *before* the model sees them, so you can always read
exactly what it read.

```
CLI (src/main.py)
  └─ ticker validation ──► scraper ──► data/<TICKER>/*.json ──► agent ──► StockVerdict
```

## Access model — read this first

Seeking Alpha gates most analysis behind Premium. **This tool does not
circumvent that.** Playwright drives a persistent browser profile that *you*
sign into once with your own SA account; the scraper then reads the content
your subscription entitles you to. There is no cookie forging and no paywall
bypass anywhere in this codebase — your credentials are typed into a real
browser window and never touch the code.

Articles your tier doesn't cover come back marked `access: "preview"`, and the
agent is told to treat them as partial text and lower its conviction
accordingly. It degrades visibly rather than silently.

Bot-detection hygiene *is* in scope: one reused browser context, 3–8s jittered
gaps between page loads, a hard cap of 6 page loads per run, and a challenge
detector that stops rather than retrying into a block.

## Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m playwright install chromium
```

Put your Anthropic API key in `.env` at the project root:

```
ANTHROPIC_API_KEY=sk-ant-...
```

`.env`, `data/`, and `.browser-profile/` are gitignored.

## First run

**1. Sign in to Seeking Alpha, once.**

```bash
.venv/bin/python -m src.main --login
```

A browser window opens. Sign in by hand — captcha and 2FA included. The window
closes itself once the session cookie is saved to `.browser-profile/`. Every
later run reuses it silently.

If the window closes immediately, or stays open after you've signed in, see
[Login troubleshooting](#login-troubleshooting).

**2. Scrape first, and capture the real HTML while you're at it.**

```bash
.venv/bin/python -m src.main NVDA --scrape-only --dump-html
```

`--scrape-only` stops before the API call, so you can confirm the scraper works
without needing API credit. `--dump-html` writes the fetched pages into
`tests/fixtures/` — see [Fixtures](#fixtures-are-synthetic) for why that first
capture matters.

Check `data/NVDA/` for three JSON files with non-empty `body` fields.

**3. Get a verdict.**

```bash
.venv/bin/python -m src.main NVDA
```

### Login troubleshooting

`--login` polls `context.cookies()` every 2s looking for a cookie that only
exists after a successful sign-in — currently `user_id`, `user_remember_token`,
or `sapu`. It reads through the browser context rather than `document.cookie`
because the latter cannot see HttpOnly cookies.

`machine_cookie` is **not** one of those markers, despite looking like one. SA
writes it on the very first page load, before any sign-in — it's an anonymous
device id. An earlier version of this tool treated it as a login marker, which
made the window close instantly on launch and would have let scrapes run
signed-out with every article mistakenly tagged `access: "preview"`.

If the window stays open after you've signed in, SA may have changed its cookie
name. **Press Enter in the terminal** — the tool prints every seekingalpha.com
cookie currently in the profile. One of them is the real login marker; add it to
`SESSION_COOKIES` in `src/scraper/session.py` and re-run. Closing the window
also ends the wait cleanly rather than hanging until the 10-minute deadline.

## Web UI

```bash
.venv/bin/python -m src.web
```

Opens a browser at `http://127.0.0.1:8765`. Same pipeline, same freshness gate,
one job at a time. `--port` to move it, `--no-open` to skip launching a tab.

Bound to loopback only, deliberately: this server opens a real Chrome window and
spends API credit, so it must not be reachable from other machines. It is
stdlib-only — `http.server`, no framework, no dependencies beyond what the CLI
already needs.

The page states before you run anything that a Chrome window will open, and it
always shows the three source articles with author, date, word count, and access
level. That disclosure is the point of the tool: the verdict is only as good as
what it read.

## Usage

```
python -m src.main NVDA [--force] [--headless] [--dump-html] [--scrape-only] [--no-scrape]
python -m src.main --login
```

| Flag | Effect |
|---|---|
| `--login` | Open a headed browser to sign in to SA by hand, then exit. |
| `--force` | Re-scrape even if cached articles are still fresh. |
| `--headless` | Run the browser headless. SA's bot detection is harsher on it — headed is the default for a reason. |
| `--dump-html` | Save fetched pages to `tests/fixtures/` for selector debugging. |
| `--scrape-only` | Scrape and save, then exit without calling the Anthropic API. |
| `--no-scrape` | Analyze what's already on disk; never open a browser. |

Re-running within `SCRAPE_TTL_HOURS` (default 24) skips the scrape entirely and
reuses what's on disk, which makes prompt iteration free and keeps the SA
footprint near zero. `--force` overrides it.

Exit codes: `0` success, `1` blocked / budget exhausted / parse failure, `2`
bad arguments.

## Output

```
====================================================================
  NVDA   BULLISH   conviction 4/5  ████░
====================================================================

  Two of the three articles cite the raised full-year guidance as the
  concrete catalyst, and neither disputes the margin trajectory. The
  bear case rests on customer concentration, which is preview-only text.

  evidence:  2026-07-30 to 2026-08-19
  articles:  4939363, 4938111
====================================================================
```

The conviction score carries most of the information. Three articles is a thin
sample — a `2` is not a weak buy, it means *the sources don't agree*.

| Score | Meaning |
|---|---|
| 1 | Sources conflict, or the text is too thin to support any call. |
| 2 | Leans one way, weak support — one author, hedged, or preview-only. |
| 3 | Moderate agreement, without much specific evidence behind it. |
| 4 | Clear agreement backed by concrete evidence the articles state. |
| 5 | Strong consensus with specific catalysts or data, recent and consistent. |

There is no neutral direction on purpose. Balanced evidence shows up as a low
conviction score, not a shrug.

## How it works

**Scraper.** One `launch_persistent_context` reused for every page load in a
run. Discovery takes the first three `/article/<id>-<slug>` links in DOM order
from `/symbol/<TICKER>/analysis` (SA lists newest first). Extraction tries the
embedded state JSON first — most stable across SA's DOM churn — then falls back
to CSS selectors on the article body container, and raises `ParseError` if
both come up empty.

**Agent.** Two phases, because mixing a tool loop with a constrained output
format in one call is the fragile part. Phase 1 is
`client.beta.messages.tool_runner()` with `list_articles` / `read_article`,
iterating until the model has read everything. Phase 2 replays that history
through `client.beta.messages.parse()` with a Pydantic `StockVerdict` schema —
a validated object, no prose parsing.

Model: `claude-sonnet-5`, `thinking={"type": "adaptive"}`, `max_tokens=16000`.

**Security.** The ticker is user input that becomes a filesystem path. It's
validated against `^[A-Z][A-Z.\-]{0,9}$` before reaching `Path()`, and both
agent tools re-validate it and resolve inside `data/` before touching disk — so
a model-supplied ticker can't escape the data folder either.

## Testing

```bash
.venv/bin/python -m pytest -q          # 150 offline tests, no network
```

The whole suite runs offline. Parser tests go against saved HTML in
`tests/fixtures/`; a conftest fixture redirects `DATA_DIR` to a temp path so
nothing touches your real `data/`.

### Fixtures

`tests/fixtures/` holds **real Seeking Alpha HTML captured 2026-08-22** from a
logged-in session:

| File | What it is |
|---|---|
| `real_analysis_listing_NVDA.html` | `/symbol/NVDA/analysis`, 20 articles |
| `article_4939363.html`, `article_4939359.html`, `article_4939219.html` | Full article pages |
| `synthetic_*.html`, `article_next_data.html`, `article_preview.html`, … | Hand-written edge cases (paywalled preview, empty page, Cloudflare interstitial) that the live capture didn't happen to contain |

The real captures are what make `tests/test_real_sa_html.py` a genuine
regression test against SA's actual markup — selector rot shows up as a failing
test rather than a debugging session. Three live bugs are pinned there, each
one invisible to the synthetic fixtures.

Refresh them any time with `--dump-html`, which overwrites the same filenames:

```bash
.venv/bin/python -m src.main NVDA --scrape-only --dump-html
```

A `BlockedError` also dumps the offending page as `blocked_<label>.html`, so a
block can be diagnosed offline instead of by re-running against the live site.

### The live API test has never passed

`tests/test_live_agent.py` makes one real Sonnet 5 call and asserts the verdict
validates and cites articles. It's gated behind an env var:

```bash
ANTHROPIC_LIVE_TEST=1 .venv/bin/python -m pytest -m live
```

**As of this commit it has not run successfully.** The API key in `.env`
authenticates fine, but the account it belongs to returns:

```
400 invalid_request_error: Your credit balance is too low to access the
Anthropic API. Please go to Plans & Billing to upgrade or purchase credits.
```

Add credit at [console.anthropic.com](https://console.anthropic.com) → Plans &
Billing, then run the command above. Until it passes, the two-phase agent is
built and unit-tested but **unverified against the live model**.

### Manual end-to-end

Neither half of this has been run — the scrape needs a human at a browser to
sign in, and the verdict needs API credit.

1. `--login` → sign in to SA in the opened window.
2. `NVDA --scrape-only --dump-html` → confirm `data/NVDA/` gains 3 JSONs with
   non-empty `body`.
3. `NVDA` → confirm a verdict prints.
4. `NVDA` again → confirm it reports a freshness hit and skips scraping.
5. `NVDA --force` → confirm it re-scrapes without duplicating files.

## Known risks

- **Selector rot.** SA ships DOM changes. `--dump-html` plus fixture-based
  parser tests keep the fix cheap — once the fixtures are real.
- **Preview-only content.** Flagged in the output as `access: "preview"` rather
  than silently degrading the analysis.
- **Three articles is a thin sample.** The conviction score is doing real work.
