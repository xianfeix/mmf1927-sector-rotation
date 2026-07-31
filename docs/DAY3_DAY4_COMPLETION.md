# Day 3 and Day 4 completion evidence

## Research design

- Target: 21-session sector return from next open through the 21st close,
  relative to SPY.
- Full-history benchmark window: feature-ready price data from 2005-01-03
  through 2026-06-25.
- Fair price-versus-macro window: common macro-ready data from 2019-03-14
  through 2026-06-25.
- Development folds: calendar years 2021, 2022, 2023, and 2024.
- Final holdout: 2025-01-02 through 2026-06-25, evaluated once.
- Purge: 21 observed trading sessions before every outer test window.

The configured development start remains 2019-02-12. The effective common
sample begins on 2019-03-14 because the paper-derived 12-minus-1 feature needs
252 sessions of price history and every retained macro feature must be ready.

## Day 3 deliverables

- `reports/results/feature_manifest.csv` documents formula, category,
  risk-model bucket, timing, rationale, source, and screening status for 15
  features.
- Price features include 21-, 63-, and 126-session momentum ranks, 21-session
  volatility rank, and the paper-derived 12-minus-1 momentum rank.
- Macro features include the 10y-2y curve, 21-session changes in 2y/10y rates,
  breakeven inflation, NFCI and the funds rate, dollar and oil returns, plus
  curve-inversion and tight-financial-condition regimes.
- The macro linear design contains sector indicators, macro main effects, and
  sector-macro interactions.
- Training-period absolute Spearman correlation screening uses a 0.90 cutoff;
  no candidate exceeded the threshold in the accepted run.
- Compared models: six-month momentum benchmark, price-only Elastic Net,
  macro Elastic Net, and macro LightGBM.
- `reports/results/experiment_log.csv` contains 135 audited candidates in the
  accepted run: 12 Elastic Net settings for each information set and 3
  LightGBM settings in every outer fold. The log is append-only and records
  completion/failure status.

## Day 4 validation evidence

| Fold | Training end | Test window | Purge |
| --- | --- | --- | ---: |
| 2021 | 2020-12-01 | 2021-01-04 to 2021-12-31 | 21 sessions |
| 2022 | 2021-12-01 | 2022-01-03 to 2022-12-30 | 21 sessions |
| 2023 | 2022-11-30 | 2023-01-06 to 2023-12-29 | 21 sessions |
| 2024 | 2023-11-22 | 2024-01-02 to 2024-12-31 | 21 sessions |
| Holdout | 2024-11-29 | 2025-01-02 to 2026-06-25 | 21 sessions |

All sectors from a date stay in one fold. Hyperparameters are tuned only inside
the outer training window. Strategy observations rebalance on non-overlapping
21-session dates.

## Headline evidence

Development mean rank IC:

| Model | Mean rank IC |
| --- | ---: |
| Macro Elastic Net | 0.014 |
| Macro LightGBM | 0.013 |
| Price-only Elastic Net | 0.008 |
| Six-month momentum | 0.006 |

The selected macro model is Elastic Net and the selected price-only model is
Elastic Net. Macro beats price-only in only 2 of 4 development folds.

Untouched holdout:

| Model | Rank IC | 5-bp net return | 5-bp net Sharpe | Max drawdown | Avg. turnover |
| --- | ---: | ---: | ---: | ---: | ---: |
| Price-only Elastic Net | 0.128 | 7.86% | 0.959 | -6.87% | 0.337 |
| Macro Elastic Net | 0.066 | 0.20% | 0.063 | -7.15% | 0.457 |
| Macro LightGBM | 0.070 | 5.96% | 0.768 | -5.26% | 0.537 |
| Six-month momentum | -0.160 | -7.91% | -1.096 | -12.87% | 0.311 |

The primary macro portfolio has 18 holdout rebalances, a 55.6% period hit rate,
and realized SPY beta 0.166. The beta-hedge trigger is therefore not activated.
At 2, 5, and 10 bps one-way costs, its holdout annualized returns are 0.36%,
0.20%, and -0.08%, respectively.

## Residual interpretation

Only out-of-sample residuals are used, sampled every 21 sessions within each
fold to avoid mechanical dependence from overlapping labels. Breusch-Pagan and
White do not reject homoskedasticity; Jarque-Bera rejects normality. Ljung-Box
with false-discovery control flags 0 of 11 ETFs. The residual structure is
classified as inconclusive and is not an authorized trading signal.

## Acceptance checks

- [x] Every feature is causal and labels are blocked from the model matrix.
- [x] Macro interactions vary across sectors.
- [x] Date groups and the 21-session purge are unit tested.
- [x] The holdout is excluded from feature and parameter selection.
- [x] Neutrality, position caps, costs, turnover, and drawdown have known-example
  tests.
- [x] Ruff passes.
- [x] All 20 tests pass.
- [x] The end-to-end build succeeds and records output hashes.
- [ ] Replace all four member placeholders and record one attributable commit
  per member before final submission.
