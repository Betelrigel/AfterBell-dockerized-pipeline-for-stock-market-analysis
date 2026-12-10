"""Event-study engine for stock reactions to quarterly earnings announcements.

Pure pandas / numpy / scipy, no database or Streamlit imports, so it can be
unit-tested and reused from notebooks or Dagster.

Conventions
-----------
* Day 0 is the first trading day on which the market could react to the
  announcement. Announcements made after the close ("post-market") are moved to
  the next trading day when ``shift_post_market`` is on.
* Relative days (tau) count trading days, not calendar days.
* Returns are simple daily returns computed from (split/dividend) adjusted
  closes when available.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats

Window = Tuple[int, int]

DEFAULT_CAR_WINDOWS: Dict[str, Window] = {
    "pre": (-10, -1),
    "ann": (0, 1),
    "post": (2, 20),
    "event": (-1, 1),
    "full": (-10, 20),
}

WINDOW_DESCRIPTIONS = {
    "pre": "Pre-announcement drift",
    "ann": "Announcement reaction",
    "post": "Post-announcement drift / recovery",
    "event": "Three-day event window",
    "full": "Full window",
}

MODELS = {
    "market": "Market model (OLS alpha + beta)",
    "market_adjusted": "Market-adjusted (R - Rm)",
    "mean_adjusted": "Constant mean return",
}

SURPRISE_ORDER = ["Positive", "Neutral", "Negative", "Unknown"]


def wlabel(w: Window) -> str:
    return f"[{w[0]:+d},{w[1]:+d}]".replace("+0", "0")


@dataclass
class EventStudyParams:
    model: str = "market"
    estimation_window: Window = (-250, -31)
    min_estimation_obs: int = 120
    car_windows: Dict[str, Window] = field(default_factory=lambda: dict(DEFAULT_CAR_WINDOWS))
    pre_vol_window: Window = (-20, -1)
    post_vol_window: Window = (1, 20)
    surprise_threshold_pct: float = 2.0
    shift_post_market: bool = True
    max_calendar_gap_days: int = 7

    def __post_init__(self):
        if self.model not in MODELS:
            raise ValueError(f"Unknown model {self.model!r}; choose one of {list(MODELS)}")
        lo, hi = self.estimation_window
        if not lo < hi:
            raise ValueError("estimation_window must be (start, end) with start < end")
        if hi >= self.min_event_tau:
            raise ValueError(
                "The estimation window must end before the earliest event-window day "
                f"(ends at {hi}, earliest event day is {self.min_event_tau})."
            )
        for name, (a, b) in self.car_windows.items():
            if a > b:
                raise ValueError(f"Window {name} has start > end")

    @property
    def min_event_tau(self) -> int:
        starts = [a for a, _ in self.car_windows.values()] + [self.pre_vol_window[0]]
        return min(starts)

    @property
    def max_event_tau(self) -> int:
        ends = [b for _, b in self.car_windows.values()] + [self.post_vol_window[1]]
        return max(ends)


# --------------------------------------------------------------------------- #
# Surprise classification
# --------------------------------------------------------------------------- #
def compute_surprise(earnings: pd.DataFrame, threshold_pct: float) -> pd.DataFrame:
    """Add ``surprise_pct_calc`` and ``surprise_class`` columns.

    Surprise % = (reported - estimated) / |estimated| * 100. Neutral when
    |surprise %| <= threshold. When the estimate is zero, the sign of the raw
    surprise decides (with a half-cent tolerance).
    """
    df = earnings.copy()
    rep = pd.to_numeric(df.get("reported_eps"), errors="coerce")
    est = pd.to_numeric(df.get("estimated_eps"), errors="coerce")
    raw = rep - est
    with np.errstate(divide="ignore", invalid="ignore"):
        pct = np.where(est.abs() > 1e-9, raw / est.abs() * 100.0, np.nan)
    pct = pd.Series(pct, index=df.index, dtype="float64")
    if "surprise_pct" in df:
        given = pd.to_numeric(df["surprise_pct"], errors="coerce")
        pct = pct.fillna(given)
    df["surprise_abs"] = raw
    df["surprise_pct_calc"] = pct

    cls = pd.Series("Unknown", index=df.index, dtype="object")
    have = pct.notna()
    cls[have & (pct > threshold_pct)] = "Positive"
    cls[have & (pct < -threshold_pct)] = "Negative"
    cls[have & (pct.abs() <= threshold_pct)] = "Neutral"
    zero_est = ~have & raw.notna()
    cls[zero_est & (raw > 0.005)] = "Positive"
    cls[zero_est & (raw < -0.005)] = "Negative"
    cls[zero_est & (raw.abs() <= 0.005)] = "Neutral"
    df["surprise_class"] = cls
    return df


# --------------------------------------------------------------------------- #
# Core per-event computation
# --------------------------------------------------------------------------- #
def _returns_frame(stock: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
    """Align a stock and the benchmark on common trading days and compute returns."""
    s = stock[["date", "price", "volume"]].dropna(subset=["price"]).sort_values("date")
    m = market[["date", "price"]].dropna(subset=["price"]).sort_values("date")
    s = s.drop_duplicates("date").set_index("date")
    m = m.drop_duplicates("date").set_index("date").rename(columns={"price": "mprice"})
    df = s.join(m, how="inner")
    df = df[(df["price"] > 0) & (df["mprice"] > 0)]
    df["ret"] = df["price"].pct_change()
    df["mret"] = df["mprice"].pct_change()
    df["lvol"] = np.log1p(pd.to_numeric(df["volume"], errors="coerce").astype("float64"))
    return df.iloc[1:]


def _locate_day0(dates: pd.DatetimeIndex, reported: pd.Timestamp, report_time: Optional[str],
                 params: EventStudyParams) -> Tuple[Optional[int], str]:
    anchor = pd.Timestamp(reported).normalize()
    side = "left"
    if params.shift_post_market and isinstance(report_time, str) and "post" in report_time.lower():
        side = "right"  # first trading day strictly after the report date
    pos = int(dates.searchsorted(anchor, side=side))
    if pos >= len(dates):
        return None, "No trading data on/after the announcement date"
    gap = (dates[pos] - anchor).days
    if gap > params.max_calendar_gap_days:
        return None, f"Nearest trading day is {gap} days after the announcement (data gap)"
    return pos, "ok"


def _event(df: pd.DataFrame, pos: int, params: EventStudyParams) -> Tuple[Optional[dict], Optional[pd.DataFrame], str]:
    n = len(df)
    e0, e1 = params.estimation_window
    if pos + e0 < 0:
        return None, None, f"Not enough history before the event (need {-e0} trading days)"
    est = df.iloc[pos + e0: pos + e1 + 1]
    est = est.dropna(subset=["ret", "mret"])
    if len(est) < params.min_estimation_obs:
        return None, None, f"Only {len(est)} usable estimation days (< {params.min_estimation_obs})"

    r, rm = est["ret"].to_numpy(), est["mret"].to_numpy()
    n_est = len(r)
    rm_bar = rm.mean()
    sxx = float(((rm - rm_bar) ** 2).sum())
    if params.model == "market":
        if sxx <= 0:
            return None, None, "Benchmark returns have no variance in the estimation window"
        beta = float(((rm - rm_bar) * (r - r.mean())).sum() / sxx)
        alpha = float(r.mean() - beta * rm_bar)
        resid = r - alpha - beta * rm
        dof = n_est - 2
    elif params.model == "market_adjusted":
        alpha, beta = 0.0, 1.0
        resid = r - rm
        dof = n_est - 1
    else:  # mean_adjusted
        alpha, beta = float(r.mean()), 0.0
        resid = r - alpha
        dof = n_est - 1
    sigma2 = float((resid ** 2).sum() / dof)
    sigma = float(np.sqrt(sigma2))
    ss_tot = float(((r - r.mean()) ** 2).sum())
    r2 = 1 - float((resid ** 2).sum()) / ss_tot if (params.model == "market" and ss_tot > 0) else np.nan

    lv = est["lvol"].dropna().to_numpy()
    lv_mu = float(lv.mean()) if len(lv) else np.nan
    lv_sd = float(lv.std(ddof=1)) if len(lv) > 1 else np.nan

    lo, hi = params.min_event_tau, params.max_event_tau
    taus = np.arange(lo, hi + 1)
    idx = pos + taus
    valid = (idx >= 0) & (idx < n)
    win = pd.DataFrame({"tau": taus})
    for col in ("ret", "mret", "lvol"):
        vals = np.full(len(taus), np.nan)
        vals[valid] = df[col].to_numpy()[idx[valid]]
        win[col] = vals
    win["date"] = pd.NaT
    win.loc[valid, "date"] = df.index[idx[valid]]
    win["ar"] = win["ret"] - alpha - beta * win["mret"]
    if params.model == "market":
        win["ar_var"] = sigma2 * (1 + 1 / n_est + (win["mret"] - rm_bar) ** 2 / sxx)
    else:
        win["ar_var"] = sigma2
    win["abvol"] = win["lvol"] - lv_mu  # log(volume / normal volume)

    info = dict(alpha=alpha, beta=beta, sigma=sigma, r2=r2, n_est=n_est, dof=dof,
                lvol_mean=lv_mu, lvol_sd=lv_sd, day0=df.index[pos])
    return info, win, "ok"


def _window_slice(win: pd.DataFrame, w: Window) -> pd.DataFrame:
    return win[(win["tau"] >= w[0]) & (win["tau"] <= w[1])]


def _per_event_metrics(info: dict, win: pd.DataFrame, params: EventStudyParams) -> dict:
    out: dict = {}
    dof = info["dof"]
    for name, w in params.car_windows.items():
        sl = _window_slice(win, w)
        L = w[1] - w[0] + 1
        if sl["ar"].notna().sum() < L:
            out.update({f"car_{name}": np.nan, f"scar_{name}": np.nan, f"t_{name}": np.nan, f"p_{name}": np.nan})
            continue
        car = float(sl["ar"].sum())
        var = float(sl["ar_var"].sum())
        t = car / np.sqrt(var) if var > 0 else np.nan
        out[f"car_{name}"] = car
        out[f"scar_{name}"] = t
        out[f"t_{name}"] = t
        out[f"p_{name}"] = float(2 * stats.t.sf(abs(t), dof)) if np.isfinite(t) else np.nan

    # Volatility of abnormal returns before vs after the announcement
    pre = _window_slice(win, params.pre_vol_window)["ar"].dropna()
    post = _window_slice(win, params.post_vol_window)["ar"].dropna()
    if len(pre) >= 5 and len(post) >= 5:
        v_pre, v_post = float(pre.var(ddof=1)), float(post.var(ddof=1))
        out["vol_pre"] = np.sqrt(v_pre * 252)
        out["vol_post"] = np.sqrt(v_post * 252)
        out["vol_ratio"] = np.sqrt(v_post / v_pre) if v_pre > 0 else np.nan
        out["log_vol_ratio"] = np.log(out["vol_ratio"]) if out["vol_ratio"] and out["vol_ratio"] > 0 else np.nan
        f = v_post / v_pre if v_pre > 0 else np.nan
        if np.isfinite(f):
            p_one = stats.f.sf(f, len(post) - 1, len(pre) - 1)
            out["p_vol_change"] = float(min(1.0, 2 * min(p_one, 1 - p_one)))
        else:
            out["p_vol_change"] = np.nan
    else:
        out.update(vol_pre=np.nan, vol_post=np.nan, vol_ratio=np.nan, log_vol_ratio=np.nan, p_vol_change=np.nan)
    ar0 = win.loc[win["tau"] == 0, "ar"]
    out["ar_day0"] = float(ar0.iloc[0]) if len(ar0) else np.nan
    out["abvar_day0"] = out["ar_day0"] ** 2 / info["sigma"] ** 2 if info["sigma"] > 0 else np.nan

    # Abnormal volume: mean log(volume / estimation-window normal volume)
    for name, w in [("day0", (0, 0))] + list(params.car_windows.items()):
        sl = _window_slice(win, w)["abvol"]
        L = w[1] - w[0] + 1
        if sl.notna().sum() < L or not np.isfinite(info["lvol_mean"]):
            out[f"abvol_{name}"] = np.nan
            out[f"abvol_t_{name}"] = np.nan
            continue
        m = float(sl.mean())
        out[f"abvol_{name}"] = m
        sd = info["lvol_sd"]
        out[f"abvol_t_{name}"] = m / (sd / np.sqrt(L)) if sd and sd > 0 else np.nan

    # Recovery / continuation after the announcement reaction
    out.update(_recovery(win, params))
    return out


def _recovery(win: pd.DataFrame, params: EventStudyParams) -> dict:
    ann = params.car_windows.get("ann", (0, 1))
    post = params.car_windows.get("post", (ann[1] + 1, params.max_event_tau))
    reaction_sl = _window_slice(win, ann)["ar"]
    post_sl = _window_slice(win, post)
    res = {"reaction": np.nan, "post_car": np.nan, "recovery_pct": np.nan,
           "days_to_reversal": np.nan, "post_pattern": None}
    if reaction_sl.isna().any() or len(reaction_sl) == 0:
        return res
    reaction = float(reaction_sl.sum())
    res["reaction"] = reaction
    path = post_sl.dropna(subset=["ar"])
    if len(path) == 0:
        return res
    cum = reaction + path["ar"].cumsum().to_numpy()
    post_car = float(path["ar"].sum())
    res["post_car"] = post_car
    if reaction != 0:
        res["recovery_pct"] = -post_car / reaction * 100.0
        crossed = np.where(np.sign(cum) != np.sign(reaction))[0]
        if len(crossed):
            res["days_to_reversal"] = float(path["tau"].to_numpy()[crossed[0]])
    if len(path) == post[1] - post[0] + 1:
        res["post_pattern"] = "Reversal" if np.sign(post_car) == -np.sign(reaction) else "Continuation"
    return res


def run_event_study(prices: pd.DataFrame, market: pd.DataFrame, earnings: pd.DataFrame,
                    params: Optional[EventStudyParams] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Run the event study for every earnings announcement.

    Parameters
    ----------
    prices : columns ``symbol, date, price, volume`` (price = adjusted close)
    market : columns ``date, price`` for the benchmark
    earnings : columns ``symbol, reported_date`` and optionally ``report_time,
        reported_eps, estimated_eps, surprise_pct, fiscal_date_ending`` plus any
        metadata (``name, sector, industry``) which is carried through.

    Returns
    -------
    events : one row per announcement with model estimates, CARs, tests,
        volatility, volume and recovery metrics. ``status`` is "ok" or the
        reason the event was skipped.
    paths : long table (event_id, tau, date, ret, ar, abvol) for plotting.
    """
    params = params or EventStudyParams()
    ev = compute_surprise(earnings, params.surprise_threshold_pct)
    ev["reported_date"] = pd.to_datetime(ev["reported_date"])
    ev = ev.sort_values(["symbol", "reported_date"]).reset_index(drop=True)
    ev["event_id"] = ev["symbol"].astype(str) + "@" + ev["reported_date"].dt.strftime("%Y-%m-%d")
    prices = prices.copy()
    prices["date"] = pd.to_datetime(prices["date"])
    market = market.copy()
    market["date"] = pd.to_datetime(market["date"])

    rows: List[dict] = []
    paths: List[pd.DataFrame] = []
    for sym, group in ev.groupby("symbol", sort=False):
        stock = prices[prices["symbol"] == sym]
        if stock.empty:
            for _, e in group.iterrows():
                rows.append({**e.to_dict(), "status": "No price data for symbol"})
            continue
        df = _returns_frame(stock, market)
        dates = df.index
        for _, e in group.iterrows():
            base = e.to_dict()
            pos, msg = _locate_day0(dates, e["reported_date"], e.get("report_time"), params)
            if pos is None:
                rows.append({**base, "status": msg})
                continue
            info, win, msg = _event(df, pos, params)
            if info is None:
                rows.append({**base, "status": msg})
                continue
            metrics = _per_event_metrics(info, win, params)
            rows.append({**base, **{k: v for k, v in info.items() if k not in ("lvol_mean", "lvol_sd")},
                         **metrics, "status": "ok"})
            w = win[["tau", "date", "ret", "mret", "ar", "abvol"]].copy()
            w["event_id"] = e["event_id"]
            paths.append(w)

    events = pd.DataFrame(rows)
    path_df = pd.concat(paths, ignore_index=True) if paths else pd.DataFrame(
        columns=["tau", "date", "ret", "mret", "ar", "abvol", "event_id"])
    if not events.empty:
        events["surprise_class"] = pd.Categorical(events["surprise_class"], SURPRISE_ORDER)
    return events, path_df


# --------------------------------------------------------------------------- #
# Cross-sectional aggregation and tests
# --------------------------------------------------------------------------- #
def cross_sectional_tests(events: pd.DataFrame, window: str) -> dict:
    """Significance tests for the average CAR of a set of events in one window."""
    ok = events[events["status"] == "ok"] if "status" in events else events
    car = pd.to_numeric(ok.get(f"car_{window}"), errors="coerce")
    scar = pd.to_numeric(ok.get(f"scar_{window}"), errors="coerce")
    dof = pd.to_numeric(ok.get("dof"), errors="coerce")
    mask = car.notna() & scar.notna()
    car, scar, dof = car[mask].to_numpy(), scar[mask].to_numpy(), dof[mask].to_numpy()
    N = len(car)
    res = {"N": N, "CAAR": np.nan, "median": np.nan, "pct_positive": np.nan,
           "t_cs": np.nan, "p_cs": np.nan, "patell_z": np.nan, "p_patell": np.nan,
           "bmp_t": np.nan, "p_bmp": np.nan, "wilcoxon_p": np.nan, "sign_p": np.nan}
    if N == 0:
        return res
    res["CAAR"] = float(car.mean())
    res["median"] = float(np.median(car))
    res["pct_positive"] = float((car > 0).mean() * 100)
    if N >= 2:
        sd = car.std(ddof=1)
        if sd > 0:
            res["t_cs"] = float(car.mean() / (sd / np.sqrt(N)))
            res["p_cs"] = float(2 * stats.t.sf(abs(res["t_cs"]), N - 1))
        adj = np.where(dof > 2, dof / (dof - 2), np.nan)
        if np.isfinite(adj).all():
            res["patell_z"] = float(scar.sum() / np.sqrt(adj.sum()))
            res["p_patell"] = float(2 * stats.norm.sf(abs(res["patell_z"])))
        sd_s = scar.std(ddof=1)
        if sd_s > 0:
            res["bmp_t"] = float(scar.mean() / (sd_s / np.sqrt(N)))
            res["p_bmp"] = float(2 * stats.t.sf(abs(res["bmp_t"]), N - 1))
        nz = car[car != 0]
        if len(nz) >= 2:
            try:
                res["wilcoxon_p"] = float(stats.wilcoxon(nz).pvalue)
            except ValueError:
                pass
        k = int((car > 0).sum())
        res["sign_p"] = float(stats.binomtest(k, N, 0.5).pvalue)
    return res


def summary_table(events: pd.DataFrame, windows: Dict[str, Window], by: Optional[str] = None) -> pd.DataFrame:
    """CAAR + tests for each window, optionally split by a grouping column."""
    ok = events[events["status"] == "ok"]
    rows = []
    groups = [("All events", ok)] if by is None else [
        (str(k), g) for k, g in ok.groupby(by, observed=True, dropna=False)]
    for gname, g in groups:
        for wname, w in windows.items():
            r = cross_sectional_tests(g, wname)
            rows.append({"group": gname, "window": wname, "window_days": wlabel(w), **r})
    return pd.DataFrame(rows)


def caar_path(events: pd.DataFrame, paths: pd.DataFrame, start: int, end: int,
              by: Optional[str] = None, level: float = 0.95) -> pd.DataFrame:
    """Cumulative average abnormal return from ``start`` to each tau with a CI band."""
    ok_ids = events.loc[events["status"] == "ok", ["event_id"] + ([by] if by else [])]
    p = paths[(paths["tau"] >= start) & (paths["tau"] <= end)]
    p = p.merge(ok_ids, on="event_id")
    if p.empty:
        return pd.DataFrame(columns=["group", "tau", "caar", "lo", "hi", "n", "aar"])
    wide = p.pivot_table(index="event_id", columns="tau", values="ar")
    wide = wide.reindex(columns=range(start, end + 1))
    wide = wide.dropna()  # only events with a complete path, so N is constant over tau
    cum = wide.cumsum(axis=1)
    groups = {"All events": wide.index}
    if by:
        g = ok_ids.drop_duplicates("event_id").set_index("event_id")[by].reindex(wide.index)
        keys = list(g.cat.categories) if isinstance(g.dtype, pd.CategoricalDtype) else sorted(g.dropna().unique())
        groups = {str(k): g.index[g == k] for k in keys if (g == k).any()}
    z = stats.norm.ppf(0.5 + level / 2)
    out = []
    for name, idx in groups.items():
        c = cum.loc[idx]
        a = wide.loc[idx]
        n = len(c)
        if n == 0:
            continue
        mean = c.mean()
        se = c.std(ddof=1) / np.sqrt(n) if n > 1 else pd.Series(np.nan, index=c.columns)
        out.append(pd.DataFrame({"group": name, "tau": c.columns, "caar": mean.values,
                                 "lo": (mean - z * se).values, "hi": (mean + z * se).values,
                                 "aar": a.mean().values, "n": n}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(
        columns=["group", "tau", "caar", "lo", "hi", "n", "aar"])


def compare_groups(events: pd.DataFrame, metric: str, by: str) -> dict:
    """Test whether ``metric`` differs across groups (Welch t / ANOVA + Kruskal-Wallis)."""
    ok = events[events["status"] == "ok"]
    samples = {str(k): pd.to_numeric(g[metric], errors="coerce").dropna().to_numpy()
               for k, g in ok.groupby(by, observed=True)}
    samples = {k: v for k, v in samples.items() if len(v) >= 2}
    res = {"groups": len(samples), "test": None, "stat": np.nan, "p": np.nan,
           "kruskal_p": np.nan}
    if len(samples) < 2:
        return res
    vals = list(samples.values())
    if len(samples) == 2:
        t = stats.ttest_ind(vals[0], vals[1], equal_var=False)
        res.update(test="Welch t-test", stat=float(t.statistic), p=float(t.pvalue))
        res["kruskal_p"] = float(stats.mannwhitneyu(vals[0], vals[1]).pvalue)
    else:
        f = stats.f_oneway(*vals)
        res.update(test="One-way ANOVA", stat=float(f.statistic), p=float(f.pvalue))
        res["kruskal_p"] = float(stats.kruskal(*vals).pvalue)
    return res


def metric_test(values: Sequence[float]) -> dict:
    """One-sample t-test and Wilcoxon for a metric whose null mean is zero."""
    v = pd.to_numeric(pd.Series(values), errors="coerce").dropna().to_numpy()
    res = {"N": len(v), "mean": np.nan, "median": np.nan, "t": np.nan, "p": np.nan, "wilcoxon_p": np.nan}
    if len(v) == 0:
        return res
    res["mean"], res["median"] = float(v.mean()), float(np.median(v))
    if len(v) >= 2 and v.std(ddof=1) > 0:
        t = stats.ttest_1samp(v, 0.0)
        res["t"], res["p"] = float(t.statistic), float(t.pvalue)
        nz = v[v != 0]
        if len(nz) >= 2:
            res["wilcoxon_p"] = float(stats.wilcoxon(nz).pvalue)
    return res


def surprise_regression(events: pd.DataFrame, window: str = "ann", winsor: float = 0.01) -> dict:
    """Earnings response: CAR = a + b * surprise% with HC1 robust standard errors.

    Surprise % is winsorised at ``winsor``/``1-winsor`` because tiny estimates
    produce extreme percentages.
    """
    ok = events[events["status"] == "ok"]
    d = ok[[f"car_{window}", "surprise_pct_calc"]].apply(pd.to_numeric, errors="coerce").dropna()
    res = {"N": len(d), "intercept": np.nan, "slope": np.nan, "se_slope": np.nan,
           "t_slope": np.nan, "p_slope": np.nan, "r2": np.nan, "x": None, "y": None}
    if len(d) < 5:
        return res
    x = d["surprise_pct_calc"].to_numpy()
    if winsor:
        lo, hi = np.quantile(x, [winsor, 1 - winsor])
        x = np.clip(x, lo, hi)
    y = d[f"car_{window}"].to_numpy()
    X = np.column_stack([np.ones_like(x), x])
    XtX_inv = np.linalg.pinv(X.T @ X)
    b = XtX_inv @ X.T @ y
    e = y - X @ b
    n, k = X.shape
    meat = (X * e[:, None] ** 2).T @ X
    cov = XtX_inv @ meat @ XtX_inv * n / (n - k)
    se = np.sqrt(np.diag(cov))
    t = b[1] / se[1] if se[1] > 0 else np.nan
    ss_tot = ((y - y.mean()) ** 2).sum()
    res.update(intercept=float(b[0]), slope=float(b[1]), se_slope=float(se[1]), t_slope=float(t),
               p_slope=float(2 * stats.t.sf(abs(t), n - k)) if np.isfinite(t) else np.nan,
               r2=float(1 - (e ** 2).sum() / ss_tot) if ss_tot > 0 else np.nan, x=x, y=y)
    return res
