"""Ticker validation.

Small but load-bearing: the ticker is user input that becomes a directory name,
so it is validated to a strict allowlist before it ever reaches ``Path()``.
"""

import re

TICKER_RE = re.compile(r"^[A-Z][A-Z.\-]{0,9}$")


class InvalidTicker(ValueError):
    """Raised when a supplied ticker is not a plausible symbol."""


def normalize_ticker(raw: str) -> str:
    """Uppercase and validate a ticker symbol.

    Accepts only ``^[A-Z][A-Z.\\-]{0,9}$`` after stripping and upcasing, which
    rejects path traversal, absolute paths, null bytes, and shell metacharacters.
    """
    if not isinstance(raw, str):
        raise InvalidTicker(f"ticker must be a string, got {type(raw).__name__}: {raw!r}")

    candidate = raw.strip().upper()
    if not TICKER_RE.match(candidate):
        raise InvalidTicker(
            f"invalid ticker {raw!r}: expected 1-10 characters matching "
            f"{TICKER_RE.pattern} (letters, dots, and hyphens, starting with a letter)"
        )
    return candidate
