"""Methodology reference."""
import streamlit as st

from common import page_setup

page_setup("Methodology")
st.title("Methodology")
st.markdown(r"""
### Event timing
Day 0 is the first trading day the market can react: the report date for pre-market / intraday releases and
the **next** trading day for post-market releases (toggle in the sidebar). Relative days count trading days.

### Expected returns and abnormal returns
Estimated over the estimation window (default trading days −250 to −31, at least 120 observations):

* **Market model**: $R_{it} = \alpha_i + \beta_i R_{mt} + \varepsilon_{it}$, so $AR_{it} = R_{it} - \hat\alpha_i - \hat\beta_i R_{mt}$
* **Market-adjusted**: $AR_{it} = R_{it} - R_{mt}$
* **Constant mean**: $AR_{it} = R_{it} - \bar R_i$

$CAR_i(\tau_1,\tau_2) = \sum_{t=\tau_1}^{\tau_2} AR_{it}$. Default windows: pre-announcement drift [−10,−1],
reaction [0,+1], post-announcement drift/recovery [+2,+20], plus [−1,+1] and the full window.

The variance of each AR uses the market-model prediction error
$\hat\sigma^2_i\,(1 + 1/L + (R_{mt}-\bar R_m)^2/\sum (R_{m}-\bar R_m)^2)$;
the standardized CAR is $SCAR_i = CAR_i / \sqrt{\sum_t \operatorname{Var}(AR_{it})}$, with a $t_{L-2}$ p-value per event.

### Significance tests for the average (CAAR)
| Test | Statistic | Notes |
|---|---|---|
| Cross-sectional t | $\overline{CAR}/(s_{CAR}/\sqrt N)$ | robust to event-induced variance, not to cross-correlation |
| Patell Z | $\sum SCAR_i / \sqrt{\sum (L_i-2)/(L_i-4)}$ | assumes no event-induced variance increase |
| BMP (Boehmer et al. 1991) | $\overline{SCAR}/(s_{SCAR}/\sqrt N)$ | standardized cross-sectional test; **used for the stars** |
| Wilcoxon signed-rank | on $CAR_i$ | non-parametric |
| Sign test | binomial on share of $CAR_i > 0$ | non-parametric |

Group differences: Welch t-test + Mann-Whitney U (2 groups) or one-way ANOVA + Kruskal-Wallis (3+ groups).

### Earnings surprise
$\text{Surprise \%} = (EPS_{reported} - EPS_{estimated}) / |EPS_{estimated}| \times 100$.
**Positive** above the neutral band (default ±2%), **Negative** below it, **Neutral** inside it,
**Unknown** without an estimate. The earnings-response regression is
$CAR_i = a + b \cdot \text{Surprise\%}_i + e_i$ with HC1 robust errors and the surprise winsorised at 1%/99%.

### Volatility
Annualised standard deviation of abnormal returns in the windows before (default [−20,−1]) and after
([+1,+20]) the announcement. Per event: F-test of equal variances. Across events: t-test / Wilcoxon on
$\log(\sigma_{after}/\sigma_{before})$. Day-0 abnormal variance $AR_0^2/\hat\sigma^2$ (≈1 without an effect).

### Trading volume
Abnormal volume $AV_{it} = \ln(1+V_{it}) - \overline{\ln(1+V_i)}_{est}$ (≈ log ratio to normal volume),
averaged over the windows and tested with a t-test (per event, using the estimation-window std; across events,
cross-sectional t).

### Recovery
Reaction = CAR over the announcement window. **Reversal** if the post-window CAR has the opposite sign,
otherwise **Continuation** (drift). "% reversed" = −post CAR / reaction. "Days to full reversal" = first day
in the post window where the cumulative CAR since day 0 crosses back through zero.

### Caveats
* Free Alpha Vantage price data is not split-adjusted and covers ~100 days; Yahoo adjusted closes are used by default.
* Overlapping announcements in the same calendar period (clustering) make cross-sectional tests over-reject;
  compare with the non-parametric tests and per-company results.
* Yahoo earnings history covers only the last few years; Alpha Vantage EARNINGS goes back much further.
""")
