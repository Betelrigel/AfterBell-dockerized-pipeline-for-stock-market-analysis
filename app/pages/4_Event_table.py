"""All announcements with their metrics; CSV download."""
import numpy as np
import streamlit as st

from common import es, page_setup, require_results

page_setup("Event table")
st.title("Event table")
params, benchmark, symbols, ev, paths = require_results()

ok = ev[ev["status"] == "ok"].copy()
skipped = ev[ev["status"] != "ok"]
t1, t2, t3 = st.tabs([f"Analysed ({len(ok)})", f"Skipped ({len(skipped)})", "Daily abnormal returns"])

with t1:
    q = st.text_input("Filter by ticker / sector / industry", "")
    if q:
        m = np.zeros(len(ok), bool)
        for c in ("symbol", "sector", "industry", "name"):
            m |= ok[c].astype(str).str.contains(q, case=False, na=False).to_numpy()
        ok = ok[m]
    cols = ["event_id", "symbol", "name", "sector", "industry", "reported_date", "report_time", "day0",
            "estimated_eps", "reported_eps", "surprise_pct_calc", "surprise_class", "alpha", "beta", "sigma",
            "r2", "n_est"]
    for k in params.car_windows:
        cols += [f"car_{k}", f"t_{k}", f"p_{k}"]
    cols += ["vol_pre", "vol_post", "vol_ratio", "p_vol_change", "ar_day0", "abvar_day0", "abvol_day0",
             "abvol_pre", "abvol_ann", "abvol_post", "reaction", "post_car", "recovery_pct",
             "days_to_reversal", "post_pattern"]
    cols = [c for c in cols if c in ok]
    st.dataframe(ok[cols], hide_index=True, width="stretch", height=520)
    st.download_button("Download CSV", ok[cols].to_csv(index=False).encode(), "event_study_results.csv",
                       "text/csv", type="primary")
    st.caption("Column guide: car_* cumulative abnormal return per window (" +
               ", ".join(f"{k} = {es.wlabel(w)}" for k, w in params.car_windows.items()) +
               "); t_*/p_* per-event test using the estimation-window residual variance; "
               "abvol_* mean log volume vs normal; recovery_pct = share of the reaction reversed in the post window.")

with t2:
    if skipped.empty:
        st.success("Every announcement could be analysed.")
    else:
        st.dataframe(skipped[["symbol", "reported_date", "report_time", "status"]], hide_index=True,
                     width="stretch")
        st.caption("Most skips mean the price history does not start early enough for the estimation window, "
                   "or the announcement is too recent. Fetch more history on the Data page or shorten the window.")

with t3:
    st.download_button("Download daily abnormal returns (long format)",
                       paths.to_csv(index=False).encode(), "abnormal_returns_daily.csv", "text/csv")
    st.dataframe(paths.head(2000), hide_index=True, width="stretch")
