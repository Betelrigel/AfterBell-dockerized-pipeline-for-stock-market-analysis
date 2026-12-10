"""AfterBell: Streamlit entry page."""
import streamlit as st

from common import (caar_chart, db_ready, format_summary, load_coverage, page_setup,
                    require_results, sample_note, es)

page_setup("Overview")
st.title("AfterBell 𓄀")
st.caption("Earnings announcement event study")
st.markdown(
    "How do stocks react to quarterly earnings? This app measures **abnormal returns** around each "
    "announcement (market model), **pre-announcement drift**, **post-announcement drift / recovery**, "
    "changes in **volatility** and **trading volume**, and compares **positive, neutral and negative "
    "EPS surprises** across companies and industries, with significance tests."
)

if not db_ready():
    st.stop()

cov = load_coverage()
if cov.empty or cov["n_earnings"].fillna(0).sum() == 0:
    st.info("**Start here:** open the **Data** page to fetch tickers (e.g. AAPL, MSFT, JPM) or load the "
            "synthetic demo dataset to try the app without an API key.")
    st.page_link("pages/1_Data.py", label="Go to Data")
    st.stop()

params, benchmark, symbols, ev, paths = require_results()
ok = ev[ev["status"] == "ok"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Announcements analysed", f"{len(ok):,}")
c2.metric("Companies", ok["symbol"].nunique())
c3.metric("Industries", ok["industry"].nunique())
c4.metric("Positive surprises", f"{(ok['surprise_class'] == 'Positive').mean() * 100:.0f}%")

w = params.car_windows
path = es.caar_path(ev, paths, w["pre"][0], w["post"][1], by="surprise_class")
shade = {"pre": w["pre"], "reaction": w["ann"], "post": w["post"]}
st.plotly_chart(caar_chart(path, f"Average cumulative abnormal return by EPS surprise (benchmark {benchmark})",
                           shade), width="stretch")
st.caption("Shaded bands are 95% confidence intervals of the cross-sectional mean.")

st.subheader("Average CARs by surprise group")
tbl = es.summary_table(ev, {k: w[k] for k in ("pre", "ann", "post")}, by="surprise_class")
st.dataframe(format_summary(tbl), hide_index=True, width="stretch")
sample_note(ev)

st.markdown("""
**Pages**
- **Data**: fetch tickers, load demo data, import CSVs, see coverage and fetch errors.
- **Company analysis**: one company's announcements, its CAR paths, volatility and volume.
- **Cross-section**: compare surprise groups, sectors, industries and companies; drift, recovery,
  volatility, volume and the earnings-response regression.
- **Event table**: every announcement with its metrics; download as CSV.
- **Methodology**: formulas and test definitions.
""")
