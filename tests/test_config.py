"""Settings tests: a blank EARNINGS_SOURCE must behave like an unset one."""
import pytest

from pipeline import config


@pytest.mark.parametrize("source, key, expected", [
    (None, "", "yahoo"),
    (None, "abc", "alphavantage"),
    ("", "", "yahoo"),
    ("", "abc", "alphavantage"),
    ("  ", "abc", "alphavantage"),
    ("Yahoo", "abc", "yahoo"),
    ("alphavantage", "", "alphavantage"),
])
def test_earnings_source(monkeypatch, source, key, expected):
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", key)
    if source is None:
        monkeypatch.delenv("EARNINGS_SOURCE", raising=False)
    else:
        monkeypatch.setenv("EARNINGS_SOURCE", source)
    assert config.earnings_source() == expected
