# Project charter

## Working title

**Macro Regimes and Sector Leadership: A Point-in-Time-Aware ETF Rotation
Study**

## Primary question

At each US market close, can information available by that close rank the
21-trading-day relative returns of the 11 Select Sector SPDR ETFs better than a
price-momentum-only benchmark?

## Why this extension is worth testing

Sector leadership has an economic link to rates, inflation expectations,
financial conditions, realized volatility, the dollar, and commodity prices.
A macro overlay is therefore more defensible than adding arbitrary predictors.
It also extends the course's base Option 2 without requiring expensive holdings
or constituent history.

## Universe

The current 11 Select Sector SPDR ETFs:

| Ticker | Sector |
| --- | --- |
| XLB | Materials |
| XLC | Communication Services |
| XLE | Energy |
| XLF | Financials |
| XLI | Industrials |
| XLK | Technology |
| XLP | Consumer Staples |
| XLRE | Real Estate |
| XLU | Utilities |
| XLV | Health Care |
| XLY | Consumer Discretionary |

SPY is a benchmark, not a member of the ranked universe.

The initial window begins in 2004 to cover the global financial crisis, the
post-crisis expansion, COVID, the 2022 inflation/rate shock, and subsequent
regimes. XLC and XLRE enter only when real observations become available. No
pre-inception values will be fabricated.

## Prediction and execution convention

- Observation unit: ETF-date.
- Forecast origin: information available by the close of trading day \(t\).
- Label: adjusted-close return from \(t\) through \(t+21\), minus SPY's return
  over the same interval.
- Intended later execution: positions formed no earlier than \(t+1\), with the
  exact close-to-close or open-to-close convention fixed before backtesting.
- Macro prototype: FRED observations aligned to trading days and lagged one
  trading day. This is conservative for daily market series but does not make
  revised latest-vintage values historically point-in-time correct.

## Hypotheses

1. A momentum-only rank has positive out-of-sample directional value.
2. Macro/financial-condition features improve rank stability and long-short
   spread returns after turnover costs.
3. Improvements are concentrated in stressed or rapidly changing regimes, not
   uniform through time.
4. A simple regularized linear model will be competitive with a nonlinear model
   once leakage-safe validation and the small sample are respected.

## Planned model ladder

1. Naive benchmark: prior 6-month relative momentum.
2. Regularized linear model: price features only.
3. Regularized linear model: price plus macro/regime features.
4. Gradient-boosted trees: same leakage-safe feature set.

The final model is selected on walk-forward validation, not the full-sample
backtest.

## Evaluation

Primary:

- out-of-sample top-minus-bottom portfolio return;
- annualized Sharpe and maximum drawdown;
- turnover and net performance under explicit cost assumptions;
- time-series directional hit rate.

Secondary:

- daily Spearman rank IC with confidence intervals;
- top/bottom selection stability;
- subperiod results for major macro regimes;
- ablation of each feature family.

## Falsification criteria

The macro extension is not supported if it fails to improve the momentum
baseline across walk-forward folds, if gains vanish under modest transaction
costs, or if results depend on one regime or one sector.

## Known limitations at Day 1

- Yahoo adjusted prices can be revised after later corporate actions.
- The selected ETF list is today's named suite, though fund survivorship risk is
  much smaller than for single stocks.
- Latest-vintage FRED data are revised history, not an ALFRED point-in-time
  panel.
- XLC and XLRE create changing cross-sectional breadth.
- A universe of 9-11 assets makes daily IC noisy.
- ETF returns include sector-index methodology changes and expenses.

These are disclosed research constraints, not claims that the issues are
resolved.
