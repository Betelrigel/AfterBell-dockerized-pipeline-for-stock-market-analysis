"""Data providers. Each returns tidy pandas DataFrames:

prices:    symbol, date, open, high, low, close, adj_close, volume
earnings:  symbol, reported_date, fiscal_date_ending, report_time,
           reported_eps, estimated_eps, surprise, surprise_pct
profile:   dict(symbol, name, sector, industry)
"""


class ProviderError(RuntimeError):
    """Raised when a provider cannot return data (bad symbol, rate limit, network)."""
