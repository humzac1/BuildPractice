"""Paths, tunables, and environment loading."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The API key lives in the project .env, not the ambient environment.
load_dotenv(PROJECT_ROOT / ".env")

DATA_DIR = PROJECT_ROOT / "data"
PROFILE_DIR = PROJECT_ROOT / ".browser-profile"
FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures"

# Scraping
SA_BASE = "https://seekingalpha.com"
ARTICLES_PER_RUN = 3
SCRAPE_TTL_HOURS = float(os.environ.get("SCRAPE_TTL_HOURS", 24))

# Politeness budget
PAGE_LOAD_BUDGET = 6           # 1 listing + 3 articles + 2 retry slack
DELAY_BETWEEN_LOADS = (3.0, 8.0)
DELAY_BEFORE_READ = (1.5, 4.0)
NAV_TIMEOUT_MS = 45_000

# Browser identity
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
LOCALE = "en-US"
TIMEZONE_ID = "America/New_York"
VIEWPORT = {"width": 1440, "height": 900}

# Agent
MODEL_ID = "claude-sonnet-5"
MAX_TOKENS = 16_000


def api_key() -> str:
    """Return the Anthropic API key, or raise with a pointer to .env."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError(
            f"ANTHROPIC_API_KEY not found. Add it to {PROJECT_ROOT / '.env'} "
            "as ANTHROPIC_API_KEY=sk-ant-..."
        )
    return key
