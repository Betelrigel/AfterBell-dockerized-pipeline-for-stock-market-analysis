"""Synthetic demo dataset so the app can be explored without any API access.

Everything here is SIMULATED. Symbols start with ``DEMO_`` and the market
benchmark is ``DEMO_MKT``. Earnings effects are planted on purpose (reaction
proportional to the surprise, some post-announcement drift, a volume spike and
higher post-announcement volatility) so the statistics have something to find.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEMO_BENCHMARK = "DEMO_MKT"
DEMO_COMPANIES = [
    ("DEMO_TECHA", "Demo Tech Alpha", "Technology", "Software"),
    ("DEMO_TECHB", "Demo Tech Beta", "Technology", "Semiconductors"),
    ("DEMO_TECHC", "Demo Tech Gamma", "Technology", "Software"),
    ("DEMO_BANKA", "Demo Bank Alpha", "Financials", "Banks"),
    ("DEMO_BANKB", "Demo Bank Beta", "Financials", "Banks"),
    ("DEMO_HLTHA", "Demo Health Alpha", "Health Care", "Pharmaceuticals"),
    ("DEMO_HLTHB", "Demo Health Beta", "Health Care", "Medical Devices"),
    ("DEMO_ENRGA", "Demo Energy Alpha", "Energy", "Oil & Gas"),
]


def generate(start: str = "2018-01-01", end: str = "2025-12-31", seed: int = 7):
    """Return (prices, earnings, profiles) DataFrames of simulated data."""
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, end)
    n = len(dates)
    mret = rng.normal(0.0004, 0.010, n)
    prices = [_frame(DEMO_BENCHMARK, dates, mret, np.full(n, 0.0), rng, base_vol=5e7)]
    earnings, profiles = [], [{"symbol": DEMO_BENCHMARK, "name": "Demo Market Index",
                               "sector": None, "industry": None, "is_benchmark": True}]
    sector_sens = {"Technology": 1.4, "Financials": 0.8, "Health Care": 1.0, "Energy": 0.6}
    for i, (sym, name, sector, industry) in enumerate(DEMO_COMPANIES):
        beta = rng.uniform(0.7, 1.4)
        idio = rng.normal(0.0001, 0.015, n)
        extra_vol = np.zeros(n)
        abn = np.zeros(n)
        vol_mult = np.ones(n)
        eps = rng.uniform(0.5, 2.5)
        offset = 40 + i * 5
        for k, d0 in enumerate(range(offset + 250, n - 25, 63)):
            est = round(eps * rng.uniform(0.95, 1.10), 2)
            surprise_pct = rng.normal(3.0, 8.0)
            rep = round(est * (1 + surprise_pct / 100), 2)
            eps = max(0.1, rep)
            s = np.clip((rep - est) / abs(est) * 100, -25, 25) / 100
            sens = sector_sens[sector]
            abn[d0] += sens * 0.35 * s + rng.normal(0, 0.01)
            abn[d0 + 1] += sens * 0.08 * s
            abn[d0 + 2: d0 + 21] += sens * 0.15 * s / 19          # post-announcement drift
            abn[d0 - 10: d0] += sens * 0.03 * s / 10              # pre-announcement leakage
            extra_vol[d0 + 1: d0 + 21] = 0.006                    # higher post-event volatility
            vol_mult[d0] *= 2.5 + 8 * abs(s)
            vol_mult[d0 + 1] *= 1.6
            vol_mult[d0 + 2: d0 + 6] *= 1.25
            when = "post-market" if k % 2 == 0 else "pre-market"
            reported = dates[d0 - 1] if when == "post-market" else dates[d0]
            earnings.append({"symbol": sym, "reported_date": reported.date(),
                             "fiscal_date_ending": (reported - pd.Timedelta(days=30)).date(),
                             "report_time": when, "estimated_eps": est, "reported_eps": rep,
                             "surprise": round(rep - est, 4),
                             "surprise_pct": round((rep - est) / abs(est) * 100, 4)})
        r = beta * mret + idio + abn + rng.normal(0, 1, n) * extra_vol
        prices.append(_frame(sym, dates, r, np.zeros(n), rng, base_vol=rng.uniform(2e6, 2e7), vol_mult=vol_mult))
        profiles.append({"symbol": sym, "name": name, "sector": sector, "industry": industry,
                         "is_benchmark": False})
    return pd.concat(prices, ignore_index=True), pd.DataFrame(earnings), pd.DataFrame(profiles)


def _frame(sym, dates, rets, _unused, rng, base_vol, vol_mult=None):
    close = 50 * np.cumprod(1 + rets)
    n = len(dates)
    vol = base_vol * np.exp(rng.normal(0, 0.25, n)) * (vol_mult if vol_mult is not None else 1)
    return pd.DataFrame({
        "symbol": sym, "date": dates.date, "open": close * (1 + rng.normal(0, 0.003, n)),
        "high": close * 1.01, "low": close * 0.99, "close": close, "adj_close": close,
        "volume": vol.astype("int64"),
    })
