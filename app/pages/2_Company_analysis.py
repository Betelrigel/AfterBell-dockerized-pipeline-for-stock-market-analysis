"""Single-company view: price with announcements, CAR paths, volatility and volume."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from common import (SURPRISE_COLORS, add_window_marks, base_layout, caar_chart, es, format_summary, load_prices, page_setup,
                    pct, require_results, stars)

page_setup("Company analysis")
st.title("Company analysis")
params, benchmark, symbols, ev, paths = require_results()
ok = ev[ev["status"] == "ok"]
w = params.car_windows

sym = st.selectbox("Company", sorted(ok["symbol"].unique()),
                   format_func=lambda s: f"{s} · {ok.loc[ok['symbol'] == s, 'name'].dropna().iloc[0]}"
                   if ok.loc[ok["symbol"] == s, "name"].notna().any() else s)
cev = ev[ev["symbol"] == sym]
cok = cev[cev["status"] == "ok"]
meta = cok.iloc[-1]
st.caption(f"Sector: **{meta.get('sector', '–')}** · Industry: **{meta.get('industry', '–')}** · "
           f"Benchmark: **{benchmark}** · Model: {es.MODELS[params.model]}")

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Announcements", len(cok))
c2.metric("Avg reaction CAR " + es.wlabel(w["ann"]), pct(cok["car_ann"].mean()))
c3.metric("Avg |reaction|", pct(cok["car_ann"].abs().mean()))
c4.metric("Beta (latest)", f"{meta['beta']:.2f}" if np.isfinite(meta["beta"]) else "–")
c5.metric("Beat rate", f"{(cok['surprise_class'] == 'Positive').mean() * 100:.0f}%")

# ---------------------------------------------------------------- price chart with events
prices = load_prices((sym,))
fig = go.Figure(go.Scatter(x=prices["date"], y=prices["price"], name=sym, mode="lines",
                           line=dict(color="#4d4d4d", width=1.5), hovertemplate="%{y:.2f}<extra></extra>"))
for cls in ["Positive", "Neutral", "Negative", "Unknown"]:
    d = cok[cok["surprise_class"] == cls]
    if d.empty:
        continue
    px_ = prices.set_index("date")["price"].reindex(pd.to_datetime(d["day0"]))
    fig.add_trace(go.Scatter(
        x=d["day0"], y=px_.values, mode="markers", name=f"{cls} surprise",
        marker=dict(color=SURPRISE_COLORS[cls], size=9, line=dict(color="white", width=1.5)),
        customdata=np.stack([d["surprise_pct_calc"].fillna(np.nan), d["car_ann"]], axis=1),
        hovertemplate="Day 0 %{x|%Y-%m-%d}<br>Surprise %{customdata[0]:.1f}%<br>"
                      "Reaction CAR %{customdata[1]:.2%}<extra></extra>"))
fig = base_layout(fig, f"{sym} adjusted price with earnings announcements", 360, yfmt=None)
fig.update_layout(hovermode="closest")
st.plotly_chart(fig, width="stretch")

# ---------------------------------------------------------------- CAR paths
st.subheader("Abnormal returns around announcements")
lo, hi = w["pre"][0], w["post"][1]
choices = ["Average by surprise group"] + list(cok.sort_values("reported_date", ascending=False)["event_id"])
pick = st.selectbox("Show", choices, format_func=lambda e: e if e == choices[0] else
                    f"{e.split('@')[1]} · {cok.loc[cok['event_id'] == e, 'surprise_class'].iloc[0]} surprise")
shade = {"pre": w["pre"], "reaction": w["ann"], "post": w["post"]}
if pick == choices[0]:
    path = es.caar_path(cok, paths, lo, hi, by="surprise_class")
    st.plotly_chart(caar_chart(path, f"{sym}: CAAR by surprise group (95% CI)", shade), width="stretch")
else:
    p = paths[(paths["event_id"] == pick) & paths["tau"].between(lo, hi)].copy()
    p["car"] = p["ar"].cumsum()
    e = cok[cok["event_id"] == pick].iloc[0]
    col = SURPRISE_COLORS.get(str(e["surprise_class"]), "#257de0")
    f1 = go.Figure(go.Scatter(x=p["tau"], y=p["car"], mode="lines+markers", name="CAR",
                              line=dict(color=col, width=2), marker=dict(size=5),
                              customdata=p["date"], hovertemplate="%{customdata|%Y-%m-%d}: %{y:.2%}<extra></extra>"))
    f1.add_vline(x=0, line=dict(color="#9e9e9e", dash="dot"))
    f1.add_hline(y=0, line=dict(color="#bdbdbd"))
    add_window_marks(f1, shade)
    f1 = base_layout(f1, f"Cumulative abnormal return · announced {e['reported_date']:%Y-%m-%d} "
                         f"({e.get('report_time') or 'time n/a'}), day 0 = {pd.Timestamp(e['day0']):%Y-%m-%d}", 360)
    f2 = go.Figure(go.Bar(x=p["tau"], y=p["ar"], marker_color=np.where(p["ar"] >= 0, "#257de0", "#f47230"),
                          hovertemplate="day %{x}: %{y:.2%}<extra></extra>"))
    f2 = base_layout(f2, "Daily abnormal return", 260)
    a, b = st.columns([3, 2])
    a.plotly_chart(f1, width="stretch")
    b.plotly_chart(f2, width="stretch")
    m = st.columns(5)
    m[0].metric("EPS reported / est.", f"{e['reported_eps']:.2f} / {e['estimated_eps']:.2f}"
                if pd.notna(e["reported_eps"]) and pd.notna(e["estimated_eps"]) else "–")
    m[1].metric("Surprise", f"{e['surprise_pct_calc']:.1f}%" if pd.notna(e["surprise_pct_calc"]) else "–",
                str(e["surprise_class"]), delta_color="off")
    for i, k in enumerate(["pre", "ann", "post"]):
        m[2 + i].metric(f"CAR {es.wlabel(w[k])}", f"{pct(e[f'car_{k}'])} {stars(e[f'p_{k}'])}",
                        f"t = {e[f't_{k}']:.2f}" if np.isfinite(e[f"t_{k}"]) else None, delta_color="off")

# ---------------------------------------------------------------- volatility & volume
st.subheader("Volatility and trading volume")
a, b = st.columns(2)
vol = cok[["day0", "vol_pre", "vol_post"]].dropna().sort_values("day0")
fv = go.Figure()
fv.add_trace(go.Scatter(x=vol["day0"], y=vol["vol_pre"], name=f"Before {es.wlabel(params.pre_vol_window)}",
                        mode="lines+markers", line=dict(color="#8a8a8a", width=2), marker=dict(size=8)))
fv.add_trace(go.Scatter(x=vol["day0"], y=vol["vol_post"], name=f"After {es.wlabel(params.post_vol_window)}",
                        mode="lines+markers", line=dict(color="#257de0", width=2), marker=dict(size=8)))
fv = base_layout(fv, "Abnormal-return volatility (annualised) before vs after each announcement", 340, ".0%")
a.plotly_chart(fv, width="stretch")
ab = paths[paths["event_id"].isin(cok["event_id"]) & paths["tau"].between(lo, hi)]
ab = ab.groupby("tau")["abvol"].mean()
fa = go.Figure(go.Bar(x=ab.index, y=np.expm1(ab.values), marker_color="#257de0",
                      hovertemplate="day %{x}: %{y:+.0%} vs normal<extra></extra>"))
fa = base_layout(fa, "Average abnormal volume (vs estimation-window normal)", 340, "+.0%")
b.plotly_chart(fa, width="stretch")

# ---------------------------------------------------------------- tests & table
st.subheader(f"Significance tests for {sym}")
tbl = es.summary_table(cok, {k: w[k] for k in ("pre", "ann", "post", "full")})
st.dataframe(format_summary(tbl).drop(columns=["Group"]), hide_index=True, width="stretch")

st.subheader("Announcements")
show = cok[["reported_date", "report_time", "day0", "estimated_eps", "reported_eps", "surprise_pct_calc",
            "surprise_class", "car_pre", "car_ann", "p_ann", "car_post", "post_pattern", "vol_ratio",
            "abvol_day0"]].sort_values("reported_date", ascending=False).copy()
show["abvol_day0"] = np.expm1(show["abvol_day0"])
st.dataframe(show, hide_index=True, width="stretch", column_config={
    "reported_date": st.column_config.DateColumn("Reported"), "day0": st.column_config.DateColumn("Day 0"),
    "surprise_pct_calc": st.column_config.NumberColumn("Surprise %", format="%.1f"),
    "car_pre": st.column_config.NumberColumn("CAR pre", format="percent"),
    "car_ann": st.column_config.NumberColumn("CAR reaction", format="percent"),
    "p_ann": st.column_config.NumberColumn("p (reaction)", format="%.3f"),
    "car_post": st.column_config.NumberColumn("CAR post", format="percent"),
    "vol_ratio": st.column_config.NumberColumn("Vol after/before", format="%.2f"),
    "abvol_day0": st.column_config.NumberColumn("Abn. volume day 0", format="percent"),
})
skipped = cev[cev["status"] != "ok"]
if not skipped.empty:
    with st.expander(f"{len(skipped)} announcements skipped"):
        st.dataframe(skipped[["reported_date", "status"]], hide_index=True)
