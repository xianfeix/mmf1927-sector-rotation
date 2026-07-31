# Factor-exposure baseline: results

Generated from `ff_baseline_20260728T231348Z_8394be38166c`. Every number below is computed from the
committed artifacts by `src/sector_rotation/ff_report.py`; none is transcribed
by hand.

> **This rung is an ex-post factor-exposure diagnostic, not an investable
> backtest**, because the factor data is neither point-in-time nor lag-adjusted
> in the headline specification. See [Limitations](#limitations) for the two
> channels that make it so, and the publication-lag section for a measured bound
> on one of them.

## What this strategy is

Sector ETFs have no directly observable size, value, profitability, or
investment characteristics, because those are constituent-level quantities that
need point-in-time holdings and constituent fundamentals. Neither is freely
available, and both were rejected on Day 1. This rung borrows Fama and French's
construction instead: it estimates each ETF's rolling *exposure* to the factors
from its own past returns, then ranks sectors by exposure weighted by a forecast
of each factor's return.

It is a benchmark, not a model. Betas and the factor forecast are estimated, but
nothing is ever fitted to the forward-return target. There is no training step
and no hyperparameter, which is what makes it a fair bar for the Ridge and
LightGBM rungs to clear.

## Specification

| Item | Value |
| --- | --- |
| Regression | `(r_etf - RF) ~ Mkt-RF + SMB + HML + RMW + CMA, with intercept` |
| Beta window | 252 sessions, full window required |
| Factor forecast | trailing 252-session cumulative factor return, prod(1 + r) - 1 |
| Scored factors | smb, hml, rmw, cma |
| Market factor | estimated as a regressor, excluded from the score |
| Score | raw sum of beta times forecast; terms are not standardised |
| Invalid prices | price_observation_valid gates both the regression window and selectability |
| Rebalance | quarter end, entry at the next session's open |
| Book | long 3, short 3, equal weight, dollar-neutral, drift between rebalances |
| Rebalances | 85, 2005-04-01 to 2026-04-01 |
| Coverage | 2005-04-01 to 2026-05-29, 5324 sessions |
| Truncation | factor file ends 2026-05-29, 39 later sessions dropped |

## Headline metrics

Sizing is constant-notional: positions reset to plus or minus one third of a
fixed base at every rebalance and drift between them, so each session's recorded
value is P&L per unit of that base, not a return on current net asset value.
P&L is therefore accumulated **arithmetically** and never compounded. The
annualized return, volatility and Sharpe are unaffected by that choice -- a mean
and a standard deviation do not depend on how a curve is accumulated -- while
the total return and maximum drawdown are.

| Metric | Value |
| --- | --- |
| Annualized return (arithmetic) | -1.81% |
| CAGR | -2.26% |
| Annualized volatility | 15.41% |
| Sharpe | -0.1177 |
| Sortino | -0.1606 |
| Calmar (CAGR over max drawdown) | -0.0328 |
| Maximum drawdown | -68.87% |
| Drawdown window | 2008-07-14 to 2017-04-18 |
| Recovered | never |
| Total P&L (sum of sessions) | -38.31% |
| Realized beta vs SPY | -0.0275 |

Both growth figures are shown because they answer different questions. The
annualized return is the arithmetic one and is the figure consistent with the
sizing convention. CAGR compounds the same curve and appears only because Calmar
is conventionally a compound-growth ratio, so quoting Calmar against an
arithmetic numerator would be quoting a different ratio under a familiar name.

### Is the Sharpe distinguishable from zero?

| Quantity | Value |
| --- | --- |
| Sharpe | -0.1177 |
| Years of data | 21.1 |
| Standard error | 0.2183 |
| t-statistic | -0.54 |
| 95% interval | -0.5455 to 0.3102 |

**No.** The t-statistic is -0.54 over
21.1 years, and the interval covers zero
along with modestly positive values. The honest statement is that this rung's
risk-adjusted return is indistinguishable from zero, not that it loses money.
Two decades is not enough data to resolve a Sharpe of this size in either
direction, and any conclusion that the strategy is profitable or unprofitable
would be reading noise.

**Sharpe and the appraisal ratio are the same number here.** The book is
dollar-neutral and its realized beta against SPY is
-0.028, so the benchmark term contributes almost
nothing to either the residual return or the residual volatility. Measured
directly, the appraisal ratio is
-0.0955 against a
Sharpe of -0.1177. Reporting both as if they were
independent evidence would double-count one result.

This is an *appraisal* ratio, not an information ratio, and the distinction is
not cosmetic. The conventional IR divides the mean active return -- portfolio
minus benchmark, one for one -- by the standard deviation of that difference.
What is computed here regresses the portfolio on the benchmark first and
evaluates the residual, which is a different quantity at any beta other than
one. The two happen to be close for this book only because its beta is near
zero.

## Costs

Charged on traded notional, the sum of absolute weight changes at each
rebalance, so both legs pay. Mean traded notional is
1.5591 per rebalance, equivalently
0.7796 one-way, across 85
rebalances.

| Linear cost | Sharpe | Annualized return | Annualized drag |
| --- | --- | --- | --- |
| 0bps | -0.1177 | -1.81% | 0.00% |
| 5bps | -0.1380 | -2.13% | 0.31% |
| 10bps | -0.1584 | -2.44% | 0.63% |
| 20bps | -0.1989 | -3.07% | 1.25% |

Square-root impact, `c * sigma * sqrt(Q / ADV)`, assuming
$100M of capital and `c` =
1.0: mean
0.6493% per
rebalance, about 2.60%
a year. The constant is assumed rather than calibrated, and impact scales with
the square root of size, so this figure is an order of magnitude rather than an
estimate.

Capacity, taking the mean universe ADV at rebalance dates and dividing by the
fraction of book traded:

| Participation | Implied capacity |
| --- | --- |
| 5% | $0.2B |
| 10% | $0.4B |

This assumes the whole rebalance executes in a single session. Spreading it over
several days raises capacity and lowers impact.

## Rank IC

Per-date Spearman correlation between the daily score and the panel's
`target_relative_return_21d_next_open`.

| Metric | Value |
| --- | --- |
| Observations | 5385 |
| Mean IC | 0.0368 |
| IC standard deviation | 0.4451 |
| IC-IR | 0.0826 |
| IC hit rate (share of dates with positive IC) | 52.3% |
| Naive t-statistic | 6.06 |
| Newey-West t (21 lags) | 1.72 |
| Block t | 1.72 (256 blocks) |

The IC hit rate is the fraction of dates whose cross-sectional IC is positive.
It is not a directional hit rate: it says nothing about how often an individual
position made money, only how often the day's ranking pointed the right way on
average. It is the same quantity the sub-period tables report as `ic_hit_rate`.

### Rank against linear IC

Spearman scores an ordering; Pearson weights it by magnitude. Comparing them
tests directly whether the signal ranks well while losing money.

| Metric | Spearman (rank) | Pearson (linear) |
| --- | --- | --- |
| Mean IC | 0.0368 | 0.0370 |
| Standard deviation | 0.4451 | 0.4831 |
| IC-IR | 0.0826 | 0.0765 |
| Newey-West t | 1.72 | 1.55 |
| IC hit rate | 52.3% | 52.6% |

Spearman and Pearson share a sign, so magnitude-blindness is not confirmed by this comparison alone; the gap between them is one of degree rather than direction.

The 21-session label overlaps for 20 of its
21 observations, so consecutive IC values are mechanically
dependent and the naive t-statistic is inflated by roughly the square root of
the horizon. The Newey-West and block figures are the ones to read; the naive
number is shown only to make the size of the correction visible.

## Fundamental Law check

Breadth is `BR = g * N` = 4 rebalances a year times
11 names = 44. Implied information ratio is
mean IC times the square root of breadth.

| Quantity | Value |
| --- | --- |
| Mean Rank IC | 0.0368 |
| Breadth | 44 |
| Implied IR | 0.2440 |
| Realized Sharpe | -0.1177 |
| Ratio | -2.07 |

> **Inconsistency flagged.** Mean Rank IC is positive (0.0368) while realized Sharpe is negative (-0.1177); the signed ratio is -2.07. Breadth loss explains a magnitude gap but not a sign reversal: if the traded signal were the measured signal, the signs would agree however much breadth is lost. The likely mechanism is that Rank IC is magnitude-blind. Spearman correlation scores an ordering identically whether that day's cross-sectional spread is 0.5 percent or 15 percent, while P&L is magnitude-weighted. The regime split supports this: mean IC is higher under stressed conditions (0.0579 against 0.0315) while Sharpe is worse (-0.3861 against 0.0984), the signature of losses concentrated in high-dispersion periods.
>
> **The direct test does not confirm this.** Pearson IC (0.0370) and Spearman IC (0.0368) come out almost identical and share a sign. If magnitude-blindness were the mechanism, the magnitude-weighted correlation should have been materially weaker or negative. It is not, so the regime split remains suggestive rather than decisive, and the sign reversal is not yet explained. See the rank-against-linear table below.

## Which estimated component is at fault?

The rung estimates two things: the rolling betas and the factor forecast.
Replacing the forecast with a constant of +1 for all four
scored factors removes the timing decision while keeping identical betas,
schedule, and book, so the two can be separated. A shorter forecast window is
included as an additional variant, not as a headline: Ehsani and Linnainmaa
(2022) document factor momentum most strongly at roughly one-month horizons, so
a 252-session lookback may sit past trending and into mean reversion.

| Variant | Annualized return | Sharpe | Max drawdown | Mean Rank IC |
| --- | --- | --- | --- | --- |
| Factor momentum, 252-session lookback | -1.81% | -0.1177 | -68.87% | 0.0368 |
| Constant +1, no timing | 0.44% | 0.0320 | -34.13% | 0.0087 |
| Factor momentum, 21-session lookback | 1.51% | 0.0969 | -34.75% | 0.0001 |

The constant-forecast variant does better than the timed one, which points at the forecast rather than the betas: the exposures carry usable information and the timing overlay subtracts from it.

## Loss concentration

Each calendar year's share of the cumulative total. Under the constant-notional
convention the total is a plain sum of sessions, so yearly terms add exactly and
the shares are additive without a log transform. The three largest detractors:

| Year | Year return | Share of cumulative |
| --- | --- | --- |
| 2023 | -20.72% | 54.1% |
| 2008 | -18.07% | 47.2% |
| 2016 | -16.16% | 42.2% |

Excluding 2008 and 2009, the
annualized return is -0.42% with a
Sharpe of -0.0295 over 4819 sessions,
against -1.81% for the full sample. So
the strategy is roughly flat once the crisis years are removed.

That is not the same as the loss being confined to the crisis, and the table
above shows why: the single worst year is 2023 at
-20.72%, not 2008. Large losing and
winning years recur across the whole sample and roughly cancel. The accurate
reading is that the cumulative figure is the residue of a volatile,
near-zero-drift series, rather than one bad episode dragging down an otherwise
positive strategy.

## Score composition

Each factor's share of the cross-sectional variance of the score at a rebalance,
via `Cov(term, score) / Var(score)`. Shares sum to one; a negative share means
that factor partly offsets the others.

| Factor | Mean share | Median share | Max share |
| --- | --- | --- | --- |
| smb | 0.1125 | 0.0420 | 0.8309 |
| hml | 0.5233 | 0.4877 | 1.3674 |
| rmw | 0.1369 | 0.0512 | 1.1117 |
| cma | 0.2273 | 0.1162 | 1.4576 |

One factor exceeds half the dispersion at
69 of
85 rebalances. The score is a raw sum of beta times
forecast, deliberately unstandardised, so a factor with a wider spread of
exposures or a larger trailing move dominates.

### What that means economically

With HML carrying roughly half the dispersion and the forecast being factor
momentum, this rung is in substance a **value-timing bet**: it is long sectors
whose value exposure has recently paid and short those whose has not. That is a
hard thing to do well. Asness, "The Siren Song of Factor Timing" (2016), argues
that factor timing is far more difficult than its intuitive appeal suggests and
that most apparent timing gains are value spreads in disguise. Nothing in this
rung's construction escapes that critique; it was chosen as a transparent
benchmark, not as a claim that timing works.

This also explains a correlation that looks backwards at first glance. The daily
correlation with HML is -0.17 --
negative, for a strategy built on HML exposure. The forecast is signed: when
HML's trailing year is negative, the forecast flips and the book goes short the
high-HML-beta sectors, which is an anti-value position. That describes much of
2009 to 2020, when value underperformed persistently. The strategy is not
tracking HML; it is betting on HML's own momentum, which inverts the sign
whenever that momentum is negative.

## Charts

![Cumulative return](ff_baseline_cumulative.png)

The dashed line at 1.0 is the zero-return level, which is the benchmark this
book is actually measured against. The book is dollar-neutral. Its realized
full-sample SPY beta was -0.03 -- an ex-post
measurement, not a property of the construction, and a dollar-neutral book can
carry large beta. Either way it was never going to track a long-only index. SPY
and the equal-weight sector basket are drawn as context for what the sample
period looked like, not as the bar this strategy has to clear.

They occupy a separate panel because they are a different object: the strategy
accumulates arithmetically as constant-notional P&L on a fixed base, while the
benchmarks compound as returns on net asset value. Putting both on one axis
would either squash the strategy under a benchmark reaching several times its
starting value, or require a log scale, which implies a compounding process for
every series drawn on it. The panels share an x-axis, so periods still align.

![Drawdown](ff_baseline_drawdown.png)

![Baseline against HML](ff_baseline_vs_hml.png)

Daily correlation with HML is -0.17.

![Rolling Rank IC](ff_baseline_rolling_ic.png)

![Dispersion shares](ff_baseline_dispersion.png)

## Sub-periods

### By calendar year

| year | sessions | total_return | annualized_return | sharpe | ic_observations | mean_ic | ic_hit_rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2005 | 191 | 0.0507 | 0.0669 | 0.5393 | 252 | 0.1681 | 0.6508 |
| 2006 | 251 | -0.0461 | -0.0462 | -0.3691 | 251 | -0.0359 | 0.4741 |
| 2007 | 251 | 0.0684 | 0.0686 | 0.6731 | 251 | 0.1178 | 0.6653 |
| 2008 | 253 | -0.1807 | -0.1800 | -0.6731 | 253 | -0.0209 | 0.4466 |
| 2009 | 252 | -0.1213 | -0.1213 | -0.6571 | 252 | -0.0776 | 0.4008 |
| 2010 | 252 | -0.0506 | -0.0506 | -0.4854 | 252 | 0.0739 | 0.5357 |
| 2011 | 252 | -0.1200 | -0.1200 | -1.1285 | 252 | 0.0797 | 0.5754 |
| 2012 | 250 | 0.0210 | 0.0211 | 0.2012 | 250 | 0.1129 | 0.5680 |
| 2013 | 252 | 0.0201 | 0.0201 | 0.2752 | 252 | 0.0893 | 0.5556 |
| 2014 | 252 | -0.1183 | -0.1183 | -1.5511 | 252 | -0.0213 | 0.4444 |
| 2015 | 252 | 0.1520 | 0.1520 | 1.3232 | 252 | 0.1153 | 0.6151 |
| 2016 | 252 | -0.1616 | -0.1616 | -1.2738 | 252 | -0.1924 | 0.3214 |
| 2017 | 251 | -0.0072 | -0.0073 | -0.0802 | 251 | -0.0931 | 0.3625 |
| 2018 | 251 | 0.1688 | 0.1695 | 1.4395 | 251 | 0.1183 | 0.5936 |
| 2019 | 252 | -0.0147 | -0.0147 | -0.1212 | 252 | 0.1449 | 0.6230 |
| 2020 | 253 | 0.1018 | 0.1014 | 0.3494 | 253 | 0.1179 | 0.5613 |
| 2021 | 252 | -0.1598 | -0.1598 | -0.8733 | 252 | -0.0804 | 0.3889 |
| 2022 | 251 | 0.4286 | 0.4303 | 1.9479 | 251 | 0.2656 | 0.7410 |
| 2023 | 250 | -0.2072 | -0.2089 | -1.3369 | 250 | 0.0369 | 0.5880 |
| 2024 | 252 | 0.0284 | 0.0284 | 0.1732 | 252 | -0.0712 | 0.4563 |
| 2025 | 250 | -0.1574 | -0.1587 | -1.3018 | 250 | -0.0753 | 0.3880 |
| 2026 | 102 | -0.0780 | -0.1927 | -0.9794 | 102 | 0.0377 | 0.6176 |

### By financial-conditions regime

Stressed means NFCI above its 80% sample quantile
(-0.4867). NFCI itself only begins in
2011 in the point-in-time panel, so earlier sessions are unclassified and
excluded from this split.

| regime | sessions | total_return | annualized_return | sharpe | ic_observations | mean_ic | ic_hit_rate |
| --- | --- | --- | --- | --- | --- | --- | --- |
| calm | 3005 | 0.1633 | 0.0137 | 0.0984 | 3005 | 0.0315 | 0.5105 |
| stressed | 761 | -0.2267 | -0.0751 | -0.3861 | 761 | 0.0579 | 0.5664 |

## Publication lag, measured

The headline specification merges factor returns on `date` with no shift, so a
signal uses the same day's factor value and trades the next open. Kenneth French
does not publish same-day. This variant defers the finished score by
21 sessions, so the ranking applied at a session uses only
factor data through 21 sessions earlier.

The lag is applied to the *score*, not to the factor frame. Shifting the frame
would leave the beta regression fitting the ETF's return on factor values from
21 sessions earlier, which is not a delayed beta but a
different and wrong regression: contemporaneous alignment inside the window is
what makes a beta a beta.

| Quantity | Headline | Lagged 21 sessions |
| --- | --- | --- |
| Sharpe | -0.1177 | -0.0591 |
| Mean Rank IC | 0.0368 | 0.0257 |
| Annualized return | -1.81% | -0.89% |
| Sessions | 5324 | 5324 |

The deferred book does **better**, not worse, so the same-day factor value was not flattering the headline result -- removing the look-ahead improves it. The Sharpe moves by 0.0586, from -0.1177 to -0.0591, and the mean Rank IC from 0.0368 to 0.0257.

Two readings of that Sharpe move, and both belong here. In absolute terms it is 0.0586, smaller than the standard error on the Sharpe itself (0.2183), so the two specifications are not statistically distinguishable and neither is distinguishable from zero. In relative terms it is a large fraction of a small number: the headline Sharpe is near zero, so a move of this size changes it substantially in percentage terms while changing nothing that would survive a significance test. The relative framing is the one that misleads here, and the absolute one is the one to read.

Note that the deferral lowers the mean Rank IC while raising the Sharpe. That is the same sign disagreement between measured signal and earned return that the Fundamental Law section flags, appearing again under a different perturbation, and it is unexplained here too.

This bounds the publication-lag channel; it does not close it, and it does
nothing about factor revisions, which have no fix short of vintage files.

## Limitations

* **Factor publication lag.** Factor returns merge on `date` with no shift, so a
  signal uses the same-day factor value and trades the next open. Kenneth French
  does not publish same-day -- our file ended 2026-05-29
  when pulled 2026-07-31. This is a genuine
  look-ahead channel in the headline specification. The section above measures
  what closing it costs; it does not remove it from the headline numbers.
* **Factor revisions.** French revises history as CRSP updates and publishes no
  vintage archive, so every beta uses today's revised view of the past. This
  cannot be closed without vintage files.
* **IC and portfolio horizons differ.** IC is computed daily against a
  21-day target (5,385 observations) while the book
  rebalances quarterly (85 decisions). These measure
  different objects and are not directly reconcilable; the Fundamental Law
  comparison above is an order-of-magnitude check, not a validation.
* **Breadth is an upper bound.** BR = 44 assumes
  11 independent bets 4 times a
  year. 11 sector ETFs are highly correlated and successive
  factor-exposure signals are persistent, so genuine breadth is lower. The
  transfer coefficient is not estimated, so realized IR would be lower still.
* **Capacity is indicative only.** The estimate sums universe ADV, which assumes
  liquidity is transferable between names. The binding constraint is the hardest
  single trade, so the figure is an upper bound.
* **Lineage.** The report reads its panel and factor file from the run
  manifest, which records both by path and SHA-256, so it cannot describe a
  different build than the strategy ran on. `load_benchmark_returns` still
  selects the newest feature matrix by modification time, so the benchmark
  series could in principle come from a different build than the rest. It feeds
  only the realized-beta diagnostic, not the returns, weights, or scores.
* **Inherited from the price panel.** Yahoo adjusted prices are revised after
  later corporate actions, so all returns use current adjustment factors -- a
  project-wide limitation disclosed in the Day 1 charter.
* **The strategy stops at 2026-05-29**, about two months
  behind the price panel, because that is where the factor file ends.
* **HML and CMA are strongly correlated** in the Fama-French construction, so
  individual betas are unstable and can flip sign between adjacent windows. No
  single beta should be read in isolation.
* **Nine to eleven names is a thin cross-section.** Rank IC on eleven
  observations has a standard error near 0.3, so a single date's IC is close to
  meaningless and only the time series of ICs carries information.
* **Costs are modelled, not incurred.** The linear ladder and the square-root
  impact term both rest on assumptions stated above rather than on execution
  data.

## Not applicable, and why

* **Sharpe Ratio Efficiency.** Requires a true alpha vector and covariance
  matrix to compare a portfolio against its theoretical maximum. This rung
  estimates neither, so the comparison has no defined quantity on one side.
* **Residual diagnostics.** Tests on fitted residuals belong to the models that
  fit them. This rung fits nothing to the target, so there is no residual whose
  distribution would say anything about the strategy.
* **Estimation-risk sensitivity.** The standard check perturbs the inputs to an
  optimizer and measures how far the weights move. There is no optimizer here:
  weights are fixed at plus or minus one third by rank, so the sensitivity is
  structurally zero and reporting it would be misleading.
