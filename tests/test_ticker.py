import pytest

from src.ticker import InvalidTicker, normalize_ticker


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("NVDA", "NVDA"),
        ("nvda", "NVDA"),
        ("  nvda  ", "NVDA"),
        ("nvda\n", "NVDA"),  # trailing whitespace is stripped, not rejected
        ("BRK.B", "BRK.B"),
        ("brk.b", "BRK.B"),
        ("RDS-A", "RDS-A"),
        ("F", "F"),
        ("ABCDEFGHIJ", "ABCDEFGHIJ"),  # 10 chars, the maximum
    ],
)
def test_accepts_and_normalizes_valid_tickers(raw, expected):
    assert normalize_ticker(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "../NVDA",
        "..",
        "/etc/passwd",
        "NVDA/../../etc",
        "NVDA\x00",
        "NV DA",
        "ABCDEFGHIJK",   # 11 chars, one over the maximum
        ".NVDA",         # must start with a letter
        "-NVDA",
        "1NVDA",
        "NVDA$",
        "NVDA;rm -rf /",
        "ＮＶＤＡ",        # full-width unicode
        "nvdä",
        None,
        123,
    ],
)
def test_rejects_invalid_tickers(raw):
    with pytest.raises(InvalidTicker):
        normalize_ticker(raw)


def test_error_message_names_the_offending_value():
    with pytest.raises(InvalidTicker) as exc:
        normalize_ticker("../etc")
    assert "../etc" in str(exc.value)
