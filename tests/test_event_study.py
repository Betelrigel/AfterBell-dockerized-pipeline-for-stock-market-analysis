"""Known-answer tests for the event-study engine (run: pytest -q)."""
import numpy as np
import pandas as pd
import pytest

from analytics import event_study as es


def _data(effect=0.05, n=600, n_events=6, seed=0, report_time="pre-market"):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2020-01-01", periods=n)
    rm = rng.normal(0.0003, 0.01, n)
    r = 0.0002 + 1.2 * rm + rng.normal(0, 0.005, n)
    day0s = list(range(300, 300 + 50 * n_events, 50))
    for d in day0s:
        r[d] += effect
    mk = lambda rets: 100 * np.cumprod(1 + rets)  # noqa: E731
    vol = np.full(n, 1e6)
    vol[day0s] = 3e6
    prices = pd.DataFrame({"symbol": "AAA", "date": dates, "price": mk(r), "volume": vol})
    market = pd.DataFrame({"date": dates, "price": mk(rm)})
    shift = 1 if report_time == "post-market" else 0
    earn = pd.DataFrame({"symbol": "AAA", "reported_date": [dates[d - shift] for d in day0s],
                         "report_time": report_time, "reported_eps": 1.1, "estimated_eps": 1.0,
                         "sector": "Tech", "industry": "Software", "name": "AAA"})
    return prices, market, earn, dates, day0s


def test_market_model_recovers_beta_and_effect():
    prices, market, earn, dates, day0s = _data()
    ev, paths = es.run_event_study(prices, market, earn)
    assert (ev["status"] == "ok").all()
    assert ev["beta"].mean() == pytest.approx(1.2, abs=0.1)
    assert ev["car_ann"].mean() == pytest.approx(0.05, abs=0.01)
    assert (ev["p_ann"] < 0.001).all()
    assert (pd.to_datetime(ev["day0"]) == dates[day0s]).all()
    t = es.cross_sectional_tests(ev, "ann")
    assert t["p_bmp"] < 0.01 and t["pct_positive"] == 100
    assert abs(es.cross_sectional_tests(ev, "pre")["CAAR"]) < 0.02


def test_post_market_shift():
    prices, market, earn, dates, day0s = _data(report_time="post-market")
    ev, _ = es.run_event_study(prices, market, earn)
    assert (pd.to_datetime(ev["day0"]) == dates[day0s]).all()
    ev2, _ = es.run_event_study(prices, market, earn, es.EventStudyParams(shift_post_market=False))
    assert (pd.to_datetime(ev2["day0"]) == dates[[d - 1 for d in day0s]]).all()


def test_abnormal_volume_day0():
    prices, market, earn, *_ = _data()
    ev, _ = es.run_event_study(prices, market, earn)
    assert ev["abvol_day0"].mean() == pytest.approx(np.log1p(3e6) - np.log1p(1e6), abs=0.05)


def test_surprise_classes():
    df = pd.DataFrame({"reported_eps": [1.10, 0.99, 0.80, 0.05, None], "estimated_eps": [1.0, 1.0, 1.0, 0.0, 1.0]})
    out = es.compute_surprise(df, 2.0)
    assert list(out["surprise_class"]) == ["Positive", "Neutral", "Negative", "Positive", "Unknown"]


def test_insufficient_history_is_skipped():
    prices, market, earn, dates, _ = _data()
    early = earn.copy()
    early["reported_date"] = dates[50]
    ev, _ = es.run_event_study(prices, market, early.head(1))
    assert ev["status"].iloc[0] != "ok"


def test_caar_path_and_groups():
    prices, market, earn, *_ = _data()
    ev, paths = es.run_event_study(prices, market, earn)
    path = es.caar_path(ev, paths, -10, 20, by="surprise_class")
    assert set(path["group"]) == {"Positive"}
    assert path.loc[path["tau"] == 20, "caar"].iloc[0] == pytest.approx(ev["car_full"].mean(), abs=1e-9)
    assert es.summary_table(ev, es.DEFAULT_CAR_WINDOWS, by="sector")["N"].min() == len(ev)
