"""Cross-sectional comparisons: surprise groups, sectors, industries, companies."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import (SURPRISE_COLORS, base_layout, caar_chart, es, format_summary, mean_ci_bar, page_setup,
                    pct, require_results, sample_note)

page_setup("Cross-section")
st.title("Cross-sectional analysis")
params, benchmark, symbols, ev, paths = require_results()
w = params.car_windows

# ---------------------------------------------------------------- filters
ok_all = ev[ev["status"] == "ok"]
with st.container(border=True):
    f1, f2, f3, f4 = st.columns([2, 2, 2, 3])
    sectors = f1.multiselect("Sectors", sorted(ok_all["sector"].dropna().unique()))
    inds = f2.multiselect("Industries", sorted(ok_all.loc[ok_all["sector"].isin(sectors) if sectors else
                                                          slice(None), "industry"].dropna().unique()))
    classes = f3.multiselect("Surprise groups", es.SURPRISE_ORDER, default=["Positive", "Neutral", "Negative"])
    dmin, dmax = ok_all["reported_date"].min().date(), ok_all["reported_date"].max().date()
    dates = f4.slider("Announcement dates", dmin, dmax, (dmin, dmax), format="YYYY-MM-DD") if dmin < dmax else (dmin, dmax)

mask = ev["reported_date"].dt.date.between(*dates)
if sectors:
    mask &= ev["sector"].isin(sectors)
if inds:
    mask &= ev["industry"].isin(inds)
if classes:
    mask &= ev["surprise_class"].isin(classes)
ev_f = ev[mask]
ok = ev_f[ev_f["status"] == "ok"]
if ok.empty:
    st.warning("No events match the filters.")
    st.stop()
sample_note(ev_f)

GROUPINGS = {"Surprise group": "surprise_class", "Sector": "sector", "Industry": "industry", "Company": "symbol",
             "Report timing": "report_time"}
tabs = st.tabs(["Abnormal returns", "Drift & recovery", "Volatility", "Volume", "Surprise response",
                "Compare groups"])

# ---------------------------------------------------------------- 1. abnormal returns
with tabs[0]:
    gname = st.radio("Group by", list(GROUPINGS)[:4], horizontal=True, key="cs_group")
    by = GROUPINGS[gname]
    n_groups = ok[by].nunique()
    if by != "surprise_class" and n_groups > 8:
        st.caption(f"{n_groups} groups: chart shows the 8 largest; the table shows all.")
        top = ok[by].value_counts().head(8).index
        path = es.caar_path(ok[ok[by].isin(top)], paths, w["pre"][0], w["post"][1], by=by)
    else:
        path = es.caar_path(ok, paths, w["pre"][0], w["post"][1], by=by)
    st.plotly_chart(caar_chart(path, f"CAAR by {gname.lower()} (95% CI)",
                               {"pre": w["pre"], "reaction": w["ann"], "post": w["post"]}),
                    width="stretch")
    tbl = es.summary_table(ok, {k: w[k] for k in ("pre", "ann", "post", "event", "full")}, by=by)
    st.dataframe(format_summary(tbl), hide_index=True, width="stretch", height=380)
    st.markdown("**Do the groups differ?**")
    rows = []
    for k in ("pre", "ann", "post"):
        r = es.compare_groups(ok, f"car_{k}", by)
        rows.append({"Window": f"{es.WINDOW_DESCRIPTIONS[k]} {es.wlabel(w[k])}", "Groups": r["groups"],
                     "Test": r["test"], "Statistic": r["stat"], "p": r["p"], "p (rank test)": r["kruskal_p"]})
    st.dataframe(pd.DataFrame(rows).round(4), hide_index=True, width="stretch")
    st.caption("2 groups: Welch t-test and Mann-Whitney U. More: one-way ANOVA and Kruskal-Wallis.")

# ---------------------------------------------------------------- 2. drift & recovery
with tabs[1]:
    a, b = st.columns(2)
    a.plotly_chart(mean_ci_bar(ok, "car_pre", "surprise_class",
                               f"Pre-announcement drift: mean CAR {es.wlabel(w['pre'])}", order=es.SURPRISE_ORDER),
                   width="stretch")
    b.plotly_chart(mean_ci_bar(ok, "car_post", "surprise_class",
                               f"Post-announcement drift: mean CAR {es.wlabel(w['post'])}", order=es.SURPRISE_ORDER),
                   width="stretch")
    st.markdown("##### Recovery after the announcement reaction")
    only_sig = st.toggle("Only events with a significant reaction (|t| ≥ 1.96)", value=True)
    rec = ok[ok["post_pattern"].notna()]
    if only_sig:
        rec = rec[rec["t_ann"].abs() >= 1.96]
    if rec.empty:
        st.info("No events with a complete post-announcement window match.")
    else:
        rec = rec.assign(direction=np.where(rec["reaction"] < 0, "Negative reaction", "Positive reaction"))
        summ = rec.groupby("direction").agg(
            events=("event_id", "count"),
            mean_reaction=("reaction", "mean"),
            mean_post_car=("post_car", "mean"),
            reversal_share=("post_pattern", lambda s: (s == "Reversal").mean()),
            median_recovered=("recovery_pct", "median"),
            reversed_within_window=("days_to_reversal", lambda s: s.notna().mean()),
            median_days_to_reversal=("days_to_reversal", "median"),
        ).reset_index()
        st.dataframe(summ, hide_index=True, width="stretch", column_config={
            "mean_reaction": st.column_config.NumberColumn("Mean reaction CAR", format="percent"),
            "mean_post_car": st.column_config.NumberColumn("Mean post CAR", format="percent"),
            "reversal_share": st.column_config.NumberColumn("Share reversing", format="percent"),
            "median_recovered": st.column_config.NumberColumn("Median % of reaction reversed", format="%.0f%%"),
            "reversed_within_window": st.column_config.NumberColumn("Fully reversed in window", format="percent"),
            "median_days_to_reversal": st.column_config.NumberColumn("Median days to full reversal", format="%.0f"),
        })
        tests = []
        for d, g in rec.groupby("direction"):
            t = es.metric_test(g["post_car"])
            tests.append({"Reaction": d, "N": t["N"], "Mean post CAR": pct(t["mean"]), "t": round(t["t"], 2),
                          "p": round(t["p"], 4), "p (Wilcoxon)": round(t["wilcoxon_p"], 4)})
        st.dataframe(pd.DataFrame(tests), hide_index=True)
        st.caption("Reversal = the post-window CAR has the opposite sign to the reaction (prices recover); "
                   "Continuation = drift in the same direction. A post CAR significantly opposite to the reaction "
                   "suggests over-reaction; same sign suggests under-reaction (post-earnings-announcement drift).")

# ---------------------------------------------------------------- 3. volatility
with tabs[2]:
    by = GROUPINGS[st.radio("Group by", list(GROUPINGS)[:4], horizontal=True, key="vol_group")]
    g = ok.groupby(by, observed=True).agg(n=("event_id", "count"), vol_pre=("vol_pre", "mean"),
                                          vol_post=("vol_post", "mean")).dropna().reset_index()
    fig = go.Figure()
    fig.add_trace(go.Bar(x=g[by].astype(str), y=g["vol_pre"], name=f"Before {es.wlabel(params.pre_vol_window)}",
                         marker_color="#8a8a8a"))
    fig.add_trace(go.Bar(x=g[by].astype(str), y=g["vol_post"], name=f"After {es.wlabel(params.post_vol_window)}",
                         marker_color="#257de0"))
    fig = base_layout(fig, "Mean abnormal-return volatility (annualised)", 360, ".0%")
    fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08, hovermode="closest")
    st.plotly_chart(fig, width="stretch")
    rows = []
    for k, grp in [("All events", ok)] + [(str(k), d) for k, d in ok.groupby(by, observed=True)]:
        t = es.metric_test(grp["log_vol_ratio"])
        d0 = es.metric_test(grp["abvar_day0"] - 1)
        rows.append({"Group": k, "N": t["N"], "Mean vol ratio (after/before)": np.exp(t["mean"]) if t["N"] else np.nan,
                     "t (log ratio)": t["t"], "p": t["p"], "p (Wilcoxon)": t["wilcoxon_p"],
                     "Day-0 variance ÷ normal": d0["mean"] + 1 if d0["N"] else np.nan, "p (day-0 variance)": d0["p"],
                     "% events with sig. change": (grp["p_vol_change"] < 0.05).mean() * 100})
    st.dataframe(pd.DataFrame(rows).round(3), hide_index=True, width="stretch")
    st.caption("Volatility ratio test: one-sample t / Wilcoxon on log(σ_after/σ_before) = 0. "
               "Day-0 variance ÷ normal = AR₀²/σ² (1 under no event effect). Per-event change: F-test.")

# ---------------------------------------------------------------- 4. volume
with tabs[3]:
    sub = paths[paths["event_id"].isin(ok["event_id"]) & paths["tau"].between(w["pre"][0], w["post"][1])]
    sub = sub.merge(ok[["event_id", "surprise_class"]], on="event_id")
    fig = go.Figure()
    for cls, d in sub.groupby("surprise_class", observed=True):
        m = d.groupby("tau")["abvol"].mean()
        fig.add_trace(go.Scatter(x=m.index, y=np.expm1(m.values), name=str(cls), mode="lines",
                                 line=dict(color=SURPRISE_COLORS[str(cls)], width=2),
                                 hovertemplate="%{y:+.0%}"))
    fig.add_vline(x=0, line=dict(color="#9e9e9e", dash="dot"))
    fig = base_layout(fig, "Abnormal trading volume vs. normal (geometric mean)", 380, "+.0%")
    fig.update_xaxes(title="Trading days relative to announcement")
    st.plotly_chart(fig, width="stretch")
    rows = []
    for name, col in [("Day 0", "abvol_day0"), (f"Pre {es.wlabel(w['pre'])}", "abvol_pre"),
                      (f"Reaction {es.wlabel(w['ann'])}", "abvol_ann"), (f"Post {es.wlabel(w['post'])}", "abvol_post")]:
        for cls, d in [("All", ok)] + [(str(k), g) for k, g in ok.groupby("surprise_class", observed=True)]:
            t = es.metric_test(d[col])
            rows.append({"Window": name, "Group": cls, "N": t["N"],
                         "Abnormal volume": f"{np.expm1(t['mean']) * 100:+.0f}%" if t["N"] else "–",
                         "t": round(t["t"], 2), "p": round(t["p"], 4)})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Abnormal volume = log(volume) minus its estimation-window mean, shown as % above normal.")

# ---------------------------------------------------------------- 5. surprise response
with tabs[4]:
    win = st.selectbox("CAR window", ["ann", "event", "post", "pre"], format_func=lambda k:
                       f"{es.WINDOW_DESCRIPTIONS[k]} {es.wlabel(w[k])}")
    r = es.surprise_regression(ok, win)
    if r["x"] is None:
        st.info("Need at least 5 events with EPS estimates.")
    else:
        d = ok[[f"car_{win}", "surprise_pct_calc", "surprise_class", "event_id"]].dropna(
            subset=[f"car_{win}", "surprise_pct_calc"])
        fig = go.Figure()
        for cls in es.SURPRISE_ORDER:
            dd = d[d["surprise_class"] == cls]
            if dd.empty:
                continue
            fig.add_trace(go.Scatter(x=dd["surprise_pct_calc"], y=dd[f"car_{win}"], mode="markers", name=cls,
                                     marker=dict(color=SURPRISE_COLORS[cls], size=8, opacity=0.75,
                                                 line=dict(color="white", width=1)),
                                     text=dd["event_id"], hovertemplate="%{text}<br>surprise %{x:.1f}%<br>CAR %{y:.2%}<extra></extra>"))
        xs = np.linspace(np.min(r["x"]), np.max(r["x"]), 50)
        fig.add_trace(go.Scatter(x=xs, y=r["intercept"] + r["slope"] * xs, mode="lines", name="OLS fit",
                                 line=dict(color="#191919", width=2, dash="dash")))
        fig = base_layout(fig, "Reaction vs. EPS surprise", 420)
        fig.update_layout(hovermode="closest")
        fig.update_xaxes(title="EPS surprise (% of estimate)", range=[np.quantile(r["x"], 0.0) - 2,
                                                                       np.quantile(r["x"], 1.0) + 2])
        st.plotly_chart(fig, width="stretch")
        c = st.columns(4)
        c[0].metric("Slope (CAR per 1% surprise)", f"{r['slope'] * 100:.3f} pp")
        c[1].metric("t (HC1 robust)", f"{r['t_slope']:.2f}")
        c[2].metric("p-value", f"{r['p_slope']:.4f}")
        c[3].metric("R²", f"{r['r2']:.3f}")
        st.caption(f"N = {r['N']}. Surprise % winsorised at 1%/99% for the regression; the x-axis is clipped to "
                   "the winsorised range.")

# ---------------------------------------------------------------- 6. compare groups
with tabs[5]:
    metrics = {f"CAR reaction {es.wlabel(w['ann'])}": ("car_ann", ".1%"),
               f"CAR pre {es.wlabel(w['pre'])}": ("car_pre", ".1%"),
               f"CAR post {es.wlabel(w['post'])}": ("car_post", ".1%"),
               "Absolute reaction |CAR|": ("abs_car_ann", ".1%"),
               "Volatility ratio (after/before)": ("vol_ratio", ".2f"),
               "Abnormal volume day 0 (log)": ("abvol_day0", ".2f"),
               "EPS surprise %": ("surprise_pct_calc", ".1f"),
               "Market beta": ("beta", ".2f")}
    c1, c2 = st.columns(2)
    mname = c1.selectbox("Metric", list(metrics))
    gname = c2.selectbox("Compare", list(GROUPINGS), index=1)
    col, fmt = metrics[mname]
    by = GROUPINGS[gname]
    data = ok.assign(abs_car_ann=ok["car_ann"].abs())
    data = data[data[by].notna()]
    order = es.SURPRISE_ORDER if by == "surprise_class" else \
        list(data.groupby(by, observed=True)[col].mean().sort_values(ascending=False).index)
    st.plotly_chart(mean_ci_bar(data, col, by, f"Mean {mname} by {gname.lower()} (95% CI)", fmt, order),
                    width="stretch")
    r = es.compare_groups(data, col, by)
    st.markdown(f"**{r['test'] or 'Not enough groups'}**: statistic {r['stat']:.3f}, p = {r['p']:.4f}; "
                f"rank test p = {r['kruskal_p']:.4f} ({r['groups']} groups with ≥2 events)."
                if r["test"] else "Need at least two groups with two or more events.")
    if by != "surprise_class":
        st.markdown("**By group and surprise**")
        pv = data.pivot_table(index=by, columns="surprise_class", values=col, aggfunc="mean", observed=True)
        st.dataframe(pv.style.format("{:.2%}" if "%" in fmt else "{:.2f}", na_rep="–"), width="stretch")
