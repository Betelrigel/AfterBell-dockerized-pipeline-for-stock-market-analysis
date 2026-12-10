"""Shared Streamlit helpers: DB access, sidebar settings, cached study runs, charts."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from analytics import event_study as es  # noqa: E402
from pipeline import config, db  # noqa: E402

SURPRISE_COLORS = {"Positive": "#257de0", "Negative": "#f47230", "Neutral": "#8a8a8a", "Unknown": "#c4c4c4"}
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK = "#666666"

SETTING_KEYS = ["s_benchmark", "s_model", "s_est", "s_minobs", "s_pre", "s_ann", "s_post",
                "s_prevol", "s_postvol", "s_thresh", "s_shift", "s_symbols"]


APP_NAME = "AfterBell"


def page_setup(title: str) -> None:
    st.set_page_config(page_title=f"{title} · {APP_NAME}", layout="wide")
    st.sidebar.markdown(f"### {APP_NAME}")
    # Keep sidebar widget values when switching pages (Streamlit drops unrendered widget state).
    for k in SETTING_KEYS:
        if k in st.session_state:
            st.session_state[k] = st.session_state[k]


@st.cache_resource
def engine():
    return db.get_engine()


@st.cache_data(ttl=300, show_spinner=False)
def load_securities() -> pd.DataFrame:
    return db.read_securities(engine())


@st.cache_data(ttl=300, show_spinner=False)
def load_coverage() -> pd.DataFrame:
    return db.coverage(engine())


@st.cache_data(ttl=300, show_spinner="Loading prices…")
def load_prices(symbols: tuple) -> pd.DataFrame:
    return db.read_prices(engine(), list(symbols))


@st.cache_data(ttl=300, show_spinner=False)
def load_earnings(symbols: tuple) -> pd.DataFrame:
    return db.read_earnings(engine(), list(symbols))


def clear_caches() -> None:
    st.cache_data.clear()


def db_ready() -> bool:
    try:
        engine()
        return True
    except Exception as e:  # pragma: no cover - shown in UI
        st.error(f"Cannot reach the database: {e}")
        st.info("With Docker: `docker compose up -d`. Locally: set DATABASE_URL (e.g. sqlite:///local.db).")
        return False


# --------------------------------------------------------------------------- sidebar
def sidebar_settings():
    """Render the global analysis settings and return (params, benchmark, symbols)."""
    sec = load_securities()
    cov = load_coverage()
    if sec.empty:
        st.sidebar.info("No data yet. Open **Data** to fetch tickers or load the demo dataset.")
        return None, None, []
    with_prices = set(cov.loc[cov["n_days"].fillna(0) > 0, "symbol"])
    bms = sec.loc[sec["is_benchmark"].fillna(False).astype(bool) & sec["symbol"].isin(with_prices), "symbol"].tolist()
    bm_options = bms or sorted(with_prices)
    if not bm_options:
        st.sidebar.info("No price data yet. Open **Data** first.")
        return None, None, []
    sb = st.sidebar
    sb.header("Analysis settings")
    default_bm = config.default_benchmark()
    if st.session_state.get("s_benchmark") not in bm_options:
        st.session_state["s_benchmark"] = default_bm if default_bm in bm_options else bm_options[0]
    benchmark = sb.selectbox("Market benchmark", bm_options, key="s_benchmark",
                             help="Index/ETF used for the market model (e.g. SPY, or a sector ETF).")
    bm_is_demo = bool(sec.loc[sec["symbol"] == benchmark, "is_demo"].fillna(False).astype(bool).any())
    has_earn = set(cov.loc[cov["n_earnings"].fillna(0) > 0, "symbol"])
    cand = sec[(~sec["is_benchmark"].fillna(False).astype(bool)) & sec["symbol"].isin(has_earn & with_prices)]
    cand = cand[cand["is_demo"].fillna(False).astype(bool) == bm_is_demo]["symbol"].tolist()
    if "s_symbols" not in st.session_state or not set(st.session_state["s_symbols"]) <= set(cand):
        st.session_state["s_symbols"] = [s for s in st.session_state.get("s_symbols", cand) if s in cand] or cand
    symbols = sb.multiselect("Companies in the study", cand, key="s_symbols")
    if bm_is_demo:
        sb.caption("Warning: demo benchmark selected: results use **synthetic** data.")

    with sb.expander("Model & windows", expanded=False):
        st.session_state.setdefault("s_model", "market")
        model = st.selectbox("Expected-return model", list(es.MODELS), key="s_model",
                             format_func=lambda m: es.MODELS[m])
        st.session_state.setdefault("s_est", (-250, -31))
        est = st.slider("Estimation window (trading days)", -500, -21, key="s_est")
        st.session_state.setdefault("s_minobs", 120)
        minobs = st.number_input("Min. estimation days", 30, 500, step=10, key="s_minobs")
        st.session_state.setdefault("s_pre", (-10, -1))
        pre = st.slider("Pre-announcement window", -30, -1, key="s_pre")
        st.session_state.setdefault("s_ann", (0, 1))
        ann = st.slider("Announcement window", -2, 5, key="s_ann")
        st.session_state.setdefault("s_post", (2, 20))
        post = st.slider("Post-announcement window", 1, 60, key="s_post")
        st.session_state.setdefault("s_prevol", (-20, -1))
        prevol = st.slider("Volatility: before", -60, -1, key="s_prevol")
        st.session_state.setdefault("s_postvol", (1, 20))
        postvol = st.slider("Volatility: after", 1, 60, key="s_postvol")
    with sb.expander("Earnings surprise", expanded=False):
        st.session_state.setdefault("s_thresh", 2.0)
        thresh = st.number_input("Neutral band ± (% of estimate)", 0.0, 50.0, step=0.5, key="s_thresh",
                                 help="|reported − estimated| / |estimated| within this band counts as Neutral.")
        st.session_state.setdefault("s_shift", True)
        shift = st.toggle("Post-market reports react next day", key="s_shift",
                          help="Announcements after the close get day 0 = next trading day.")
    windows = {"pre": tuple(pre), "ann": tuple(ann), "post": tuple(post),
               "event": (-1, 1), "full": (pre[0], post[1])}
    try:
        params = es.EventStudyParams(model=model, estimation_window=tuple(est), min_estimation_obs=int(minobs),
                                     car_windows=windows, pre_vol_window=tuple(prevol),
                                     post_vol_window=tuple(postvol), surprise_threshold_pct=float(thresh),
                                     shift_post_market=bool(shift))
    except ValueError as e:
        sb.error(str(e))
        return None, benchmark, symbols
    return params, benchmark, symbols


def params_key(p: es.EventStudyParams) -> tuple:
    return (p.model, p.estimation_window, p.min_estimation_obs, tuple(sorted(p.car_windows.items())),
            p.pre_vol_window, p.post_vol_window, p.surprise_threshold_pct, p.shift_post_market)


@st.cache_data(ttl=600, show_spinner="Running event study…")
def _run(benchmark: str, symbols: tuple, key: tuple):
    model, est, minobs, wins, prevol, postvol, thr, shift = key
    params = es.EventStudyParams(model=model, estimation_window=est, min_estimation_obs=minobs,
                                 car_windows=dict(wins), pre_vol_window=prevol, post_vol_window=postvol,
                                 surprise_threshold_pct=thr, shift_post_market=shift)
    prices = load_prices(tuple(sorted(set(symbols) | {benchmark})))
    market = prices[prices["symbol"] == benchmark]
    stock = prices[prices["symbol"] != benchmark]
    earn = load_earnings(symbols)
    sec = load_securities()[["symbol", "name", "sector", "industry"]]
    earn = earn.merge(sec, on="symbol", how="left")
    for c in ("sector", "industry"):
        earn[c] = earn[c].fillna("Unknown")
    return es.run_event_study(stock, market, earn, params)


def get_results(params, benchmark, symbols):
    if params is None or not symbols:
        return None, None
    ev, paths = _run(benchmark, tuple(sorted(symbols)), params_key(params))
    return ev, paths


def require_results():
    params, benchmark, symbols = sidebar_settings()
    if params is None:
        st.stop()
    if not symbols:
        st.warning("Pick at least one company in the sidebar (companies need both prices and earnings data).")
        st.stop()
    ev, paths = get_results(params, benchmark, symbols)
    ok = ev[ev["status"] == "ok"] if ev is not None and not ev.empty else pd.DataFrame()
    if ok.empty:
        st.warning("No announcement could be analysed with the current settings. "
                   "Check that the price history starts well before the first earnings date "
                   "(the estimation window needs ~250 trading days).")
        if ev is not None and not ev.empty:
            st.dataframe(ev[["symbol", "reported_date", "status"]], hide_index=True)
        st.stop()
    return params, benchmark, symbols, ev, paths


# --------------------------------------------------------------------------- formatting
def pct(x, digits=2):
    return "–" if x is None or (isinstance(x, float) and not np.isfinite(x)) else f"{x * 100:.{digits}f}%"


def stars(p):
    if p is None or not np.isfinite(p):
        return ""
    return "***" if p < 0.01 else "**" if p < 0.05 else "*" if p < 0.10 else ""


def format_summary(tbl: pd.DataFrame) -> pd.DataFrame:
    out = tbl.copy()
    out["CAAR"] = out.apply(lambda r: f"{pct(r['CAAR'])} {stars(r['p_bmp'])}".strip(), axis=1)
    out["median"] = out["median"].map(pct)
    out["% > 0"] = out["pct_positive"].map(lambda v: f"{v:.0f}%" if np.isfinite(v) else "–")
    cols = {"group": "Group", "window": "Window", "window_days": "Days", "N": "N", "CAAR": "CAAR",
            "median": "Median CAR", "% > 0": "% > 0", "t_cs": "t (cross-sect.)", "p_cs": "p",
            "patell_z": "Patell Z", "p_patell": "p (Patell)", "bmp_t": "BMP t", "p_bmp": "p (BMP)",
            "wilcoxon_p": "p (Wilcoxon)", "sign_p": "p (sign)"}
    out["window"] = out["window"].map(lambda w: es.WINDOW_DESCRIPTIONS.get(w, w))
    out = out[list(cols)].rename(columns=cols)
    for c in ["t (cross-sect.)", "Patell Z", "BMP t"]:
        out[c] = out[c].round(2)
    for c in ["p", "p (Patell)", "p (BMP)", "p (Wilcoxon)", "p (sign)"]:
        out[c] = out[c].map(lambda v: "–" if not np.isfinite(v) else ("<0.001" if v < 0.001 else f"{v:.3f}"))
    return out


def base_layout(fig: go.Figure, title: str = "", height: int = 380, yfmt: str | None = ".1%") -> go.Figure:
    fig.update_layout(template="plotly_white",
                      title=dict(text=title, x=0, y=0.98, yanchor="top", font=dict(size=15)),
                      height=height, margin=dict(l=10, r=10, t=90 if title else 30, b=10),
                      legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0, title=None),
                      hovermode="x unified", font=dict(color="#191919"))
    fig.update_xaxes(showgrid=False, linecolor="#d0d0d0", tickfont=dict(color=INK))
    fig.update_yaxes(gridcolor="#eeeeee", zerolinecolor="#bdbdbd", tickfont=dict(color=INK))
    if yfmt:
        fig.update_yaxes(tickformat=yfmt)
    return fig


def _rgba(hex_color: str, a: float) -> str:
    h = hex_color.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


def color_for(group: str, i: int) -> str:
    return SURPRISE_COLORS.get(group, SERIES[i % len(SERIES)] if i < len(SERIES) else "#9e9e9e")


def caar_chart(path: pd.DataFrame, title: str, shade_windows: dict | None = None, height: int = 420) -> go.Figure:
    fig = go.Figure()
    for i, (g, d) in enumerate(path.groupby("group", sort=False)):
        c = color_for(g, i)
        n = int(d["n"].iloc[0])
        fig.add_trace(go.Scatter(x=d["tau"], y=d["hi"], line=dict(width=0), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=d["tau"], y=d["lo"], line=dict(width=0), fill="tonexty",
                                 fillcolor=_rgba(c, 0.15), hoverinfo="skip", showlegend=False))
        fig.add_trace(go.Scatter(x=d["tau"], y=d["caar"], name=f"{g} (n={n})", mode="lines",
                                 line=dict(color=c, width=2),
                                 hovertemplate="%{y:.2%}"))
    fig.add_vline(x=0, line=dict(color="#9e9e9e", dash="dot", width=1))
    fig.add_hline(y=0, line=dict(color="#bdbdbd", width=1))
    if shade_windows:
        add_window_marks(fig, shade_windows)
    fig = base_layout(fig, title, height)
    fig.update_xaxes(title="Trading days relative to announcement (day 0)")
    fig.update_yaxes(title="Cumulative abnormal return")
    return fig


def add_window_marks(fig: go.Figure, windows: dict) -> None:
    """Shade the reaction window; mark other windows with boundary lines and a label."""
    for name, (a, b) in windows.items():
        if name == "reaction":
            fig.add_vrect(x0=a - 0.5, x1=b + 0.5, fillcolor="#e8e8e8", opacity=0.6, line_width=0, layer="below")
        else:
            for x in (a - 0.5, b + 0.5):
                fig.add_vline(x=x, line=dict(color="#d6d6d6", width=1, dash="dot"))
        fig.add_annotation(x=(a + b) / 2, y=1, yref="paper", yanchor="top", text=name, showarrow=False,
                           font=dict(size=10, color=INK))


def mean_ci_bar(df: pd.DataFrame, metric: str, by: str, title: str, yfmt=".1%", order=None) -> go.Figure:
    g = df.groupby(by, observed=True)[metric].agg(["mean", "std", "count"]).dropna(subset=["mean"])
    if order:
        g = g.reindex([o for o in order if o in g.index])
    g["ci"] = 1.96 * g["std"] / np.sqrt(g["count"])
    colors = [SURPRISE_COLORS.get(str(k), SERIES[0]) for k in g.index]
    fig = go.Figure(go.Bar(x=[str(k) for k in g.index], y=g["mean"], marker_color=colors,
                           error_y=dict(type="data", array=g["ci"], color="#7a7a7a", thickness=1.2),
                           customdata=g["count"],
                           hovertemplate="%{x}<br>mean %{y:" + (yfmt or ".3f") + "}<br>n=%{customdata}<extra></extra>"))
    fig.add_hline(y=0, line=dict(color="#bdbdbd", width=1))
    fig = base_layout(fig, title, 340, yfmt)
    fig.update_layout(hovermode="closest", bargap=0.35)
    return fig


def sample_note(ev: pd.DataFrame) -> None:
    ok = ev[ev["status"] == "ok"]
    skipped = len(ev) - len(ok)
    msg = f"{len(ok)} announcements analysed across {ok['symbol'].nunique()} companies"
    if skipped:
        msg += f" · {skipped} skipped (see **Event table → Skipped**)"
    st.caption(msg + ". Significance: * p<0.10, ** p<0.05, *** p<0.01 (BMP test).")
