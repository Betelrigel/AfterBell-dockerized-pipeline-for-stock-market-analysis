"""Data management: fetch tickers, demo data, CSV import, coverage and fetch log."""
import pandas as pd
import streamlit as st

from common import clear_caches, config, db, db_ready, engine, load_coverage, page_setup
from pipeline import ingest

page_setup("Data")
st.title("Data")
if not db_ready():
    st.stop()

key_set = bool(config.alpha_vantage_key())
st.caption(
    f"Alpha Vantage key: {'set' if key_set else 'not set (Yahoo will be used for everything)'} · "
    f"Default price source: **{config.price_source()}** · default earnings source: **{config.earnings_source()}**"
)

tab_fetch, tab_cov, tab_demo, tab_csv, tab_log = st.tabs(
    ["Fetch tickers", "Coverage", "Demo data", "Import CSV", "Fetch log"])

with tab_fetch:
    st.markdown("Fetch daily prices, quarterly earnings (reported vs. estimated EPS) and sector/industry for "
                "each ticker, plus the market benchmark. Re-running updates existing rows.")
    with st.form("fetch"):
        tickers = st.text_area("Tickers (comma or newline separated)",
                               ", ".join(config.load_universe()), height=90)
        c1, c2, c3, c4 = st.columns(4)
        benchmark = c1.text_input("Benchmark", config.default_benchmark(),
                                  help="SPY (S&P 500 ETF) by default. Sector ETFs like XLK also work.")
        srcs = ["yahoo", "alphavantage"]
        psrc = c2.selectbox("Price source", srcs, index=srcs.index(config.price_source())
                            if config.price_source() in srcs else 0)
        esrc = c3.selectbox("Earnings source", ["alphavantage", "yahoo"],
                            index=0 if config.earnings_source() == "alphavantage" else 1)
        start = c4.date_input("History from", pd.Timestamp(config.history_start()))
        go = st.form_submit_button("Fetch data", type="primary")
    if psrc == "alphavantage":
        st.warning("Free Alpha Vantage keys return only the last ~100 trading days of prices, which is too short "
                   "for a 250-day estimation window. Use Yahoo for prices unless ALPHA_VANTAGE_PREMIUM=true.")
    if esrc == "alphavantage" and not key_set:
        st.error("Earnings source Alpha Vantage needs ALPHA_VANTAGE_API_KEY in .env (free key at alphavantage.co).")
    if go:
        syms = [s.strip().upper() for s in tickers.replace("\n", ",").split(",") if s.strip()]
        bar = st.progress(0.0, text="Starting…")
        res = ingest.ingest_many(engine(), syms, benchmark=benchmark.strip().upper() or None,
                                 price_source=psrc, earnings_source=esrc, start=str(start),
                                 progress=lambda i, n, s: bar.progress(i / max(n, 1), text=f"{s} ({i}/{n})"))
        clear_caches()
        df = pd.DataFrame([{"symbol": r.symbol, "price rows": r.prices, "earnings rows": r.earnings,
                            "errors": "; ".join(r.errors)} for r in res])
        bad = df[df["errors"] != ""]
        if bad.empty:
            st.success(f"Fetched {len(df)} tickers.")
        else:
            st.warning(f"{len(bad)} of {len(df)} tickers had errors (details below and in Fetch log).")
        st.dataframe(df, hide_index=True, width="stretch")

with tab_cov:
    cov = load_coverage()
    if cov.empty:
        st.info("No data yet.")
    else:
        st.dataframe(cov, hide_index=True, width="stretch", column_config={
            "is_benchmark": st.column_config.CheckboxColumn("benchmark"),
            "is_demo": st.column_config.CheckboxColumn("demo"),
            "n_days": "price days", "n_earnings": "earnings"})
        with st.expander("Edit sector / industry or remove a ticker"):
            sym = st.selectbox("Ticker", cov["symbol"])
            row = cov[cov["symbol"] == sym].iloc[0]
            c1, c2 = st.columns(2)
            sector = c1.text_input("Sector", row["sector"] or "")
            industry = c2.text_input("Industry", row["industry"] or "")
            b1, b2, b3 = st.columns(3)
            if b1.button("Save"):
                db.upsert_security(engine(), {"symbol": sym, "sector": sector or None, "industry": industry or None},
                                   is_benchmark=bool(row["is_benchmark"]), is_demo=bool(row["is_demo"]))
                clear_caches()
                st.rerun()
            if b2.button("Mark as benchmark"):
                db.upsert_security(engine(), {"symbol": sym}, is_benchmark=True, is_demo=bool(row["is_demo"]))
                clear_caches()
                st.rerun()
            if b3.button(f"Delete {sym}", type="secondary"):
                db.delete_symbol(engine(), sym)
                clear_caches()
                st.rerun()

with tab_demo:
    st.markdown("Load a **synthetic** dataset (8 fictional companies in 4 sectors, ticker prefix `DEMO_`, "
                "benchmark `DEMO_MKT`). Effects are planted on purpose, so use it to learn the app, "
                "not to draw conclusions.")
    c1, c2 = st.columns(2)
    if c1.button("Load demo data", type="primary"):
        with st.spinner("Generating…"):
            out = ingest.load_demo(engine())
        clear_caches()
        for k in ("s_benchmark", "s_symbols"):
            st.session_state.pop(k, None)
        st.success(f"Loaded {out['symbols']} demo symbols, {out['prices']:,} price rows, {out['earnings']} announcements. "
                   "Pick benchmark DEMO_MKT in the sidebar of the analysis pages.")
    if c2.button("Remove demo data"):
        ingest.remove_demo(engine())
        clear_caches()
        for k in ("s_benchmark", "s_symbols"):
            st.session_state.pop(k, None)
        st.success("Demo data removed.")

with tab_csv:
    st.markdown("""Bring your own data (e.g. from a data vendor or WRDS).

* **Prices CSV**: `symbol, date, close` required; optional `adj_close, volume, open, high, low`.
* **Earnings CSV**: `symbol, reported_date` required; optional `reported_eps, estimated_eps, surprise_pct,
  report_time (pre-market / post-market), fiscal_date_ending, name, sector, industry`.""")
    c1, c2 = st.columns(2)
    with c1:
        f = st.file_uploader("Prices CSV", type="csv", key="up_prices")
        bm = st.checkbox("These are benchmark/index prices")
        if f is not None and st.button("Import prices"):
            try:
                n = ingest.import_prices_csv(engine(), pd.read_csv(f), is_benchmark=bm)
                clear_caches()
                st.success(f"Imported {n:,} price rows.")
            except Exception as e:
                st.error(str(e))
    with c2:
        f2 = st.file_uploader("Earnings CSV", type="csv", key="up_earn")
        if f2 is not None and st.button("Import earnings"):
            try:
                n = ingest.import_earnings_csv(engine(), pd.read_csv(f2))
                clear_caches()
                st.success(f"Imported {n:,} announcements.")
            except Exception as e:
                st.error(str(e))

with tab_log:
    log = db.read_log(engine())
    if log.empty:
        st.info("Nothing fetched yet.")
    else:
        only_err = st.toggle("Errors only")
        if only_err:
            log = log[log["status"] == "error"]
        st.dataframe(log, hide_index=True, width="stretch")
