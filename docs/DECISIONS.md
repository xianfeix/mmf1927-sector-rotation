# Research decision log

Append decisions chronologically. Do not rewrite old entries when the team
changes course; add a new entry that supersedes the old one.

## 2026-07-27 - Extend Option 2 with a macro-regime overlay

**Decision:** Use the 11 Select Sector SPDR ETFs and test price-only versus
macro-aware relative-return models.

**Reason:** This retains the course's lower-friction Option 2 pipeline while
adding an economically motivated source of creativity. It is realistic for one
week and free public data.

**Alternative rejected for now:** Holdings look-through features. Historical
point-in-time holdings are harder to source reliably and could consume the
cleaning/modeling budget.

## 2026-07-27 - Use a 21-trading-day horizon

**Decision:** Start with roughly one month.

**Reason:** Daily horizons are likely dominated by noise and costs; quarterly
horizons create too few independent test observations for a one-week exercise.

**Revisit if:** Turnover remains excessive or predictive effects decay faster.

## 2026-07-27 - Preserve a dynamic 9-to-11 ETF universe

**Decision:** Begin in 2004 and let XLRE and XLC enter at inception.

**Reason:** This retains multiple market regimes without fabricating histories.
It requires reporting cross-sectional breadth by date.

**Alternative:** Restrict all models to the common post-2018 window as a
robustness check.

## 2026-07-27 - Use latest-vintage FRED only for the Day 1 prototype

**Decision:** Cache the no-key FRED graph CSV responses and lag them one trading
day in the starter panel.

**Reason:** It produces a real, reproducible raw layer immediately. It does not
solve historical revisions.

**Required follow-up:** Build or document an ALFRED-vintage upgrade before
claiming strong point-in-time macro results.

## 2026-07-27 - Avoid restricted credit and volatility raw series

**Decision:** Use NFCI for broad financial conditions and price-derived realized
volatility instead of committing ICE BofA high-yield-spread and CBOE VIX raw
files. Add the 10-year breakeven inflation rate as the macro-regime feature.

**Reason:** The initially tested ICE series supplied only a rolling three-year
download and carries restrictive redistribution language; the VIX series is
also copyrighted. The course requires documenting license terms, and a team
GitHub repository should not redistribute questionable raw data.

**Tradeoff:** NFCI is weekly and broader than a pure credit spread. That
difference must be reflected in feature interpretation.

## 2026-07-28 - Use ALFRED initial releases for the analysis panel

**Decision:** Replace the Day 1 latest-vintage macro prototype with ALFRED
`output_type=4` initial-release observations. Make each value available on the
first SPY session strictly after its release date.

**Reason:** This removes revision and unknown intraday-release look-ahead while
remaining feasible for a one-week project.

**Tradeoff:** The conservative panel does not incorporate later revisions once
they become public. A full vintage replay is deferred.

## 2026-07-28 - Fix next-open execution as the primary target

**Decision:** Predict sector return from adjusted open on \(t+1\) through
adjusted close on \(t+21\), relative to SPY. Keep the existing close-to-close
label only for robustness.

**Reason:** Features are observed at the close of \(t\), so a next-session
entry is implementable and prevents an unrealistic same-close fill.

## 2026-07-28 - Preserve magnitudes and rank the small cross-section

**Decision:** Keep every raw characteristic, add per-date p1/p99 winsorized
copies, and use percentile ranks as the primary standardized inputs.

**Reason:** The universe has only 9-11 members. Ranks match the planned IC and
portfolio sorts, while retained raw values and review flags prevent genuine
economic tails from being silently erased.

## 2026-07-28 - Use pandas and Parquet on one machine

**Decision:** Keep the eager pandas pipeline and store the cleaned panel as
Zstandard-compressed Parquet.

**Reason:** The Day 1 panel occupies about 34 MB in memory, so distributed
compute would add operational complexity without solving a real constraint.
Parquet preserves dtypes and supports column-selective Day 3 reads.

## 2026-07-28 - Preserve ALFRED coverage gaps and floor anomalous releases

**Decision:** Split ALFRED downloads into contiguous five-year real-time
windows, preserve exact vendor no-vintage responses, and leave those periods
missing. If a vendor release date precedes its observation date, retain both
dates and use the later date as the conservative availability basis.

**Reason:** The FRED JSON API limits a request to 2,000 vintage dates, and some
series genuinely do not exist in ALFRED for early real-time windows. Filling
those gaps from current FRED would reintroduce look-ahead. The later-date floor
also prevents a malformed release date from making an observation knowable
before the period it describes.

**Observed impact:** The common macro-ready window begins in February 2019
because DTWEXBGS is unavailable earlier. One DCOILWTICO record is conservatively
floored from release date 2012-12-26 to observation date 2012-12-27 before
next-session alignment.

## 2026-07-30 - Freeze leakage-safe validation and the final holdout

**Decision:** Use expanding outer test folds for 2021-2024, keep all sectors
from a date together, purge 21 sessions between training and test, and reserve
2025-01-02 onward for a single final evaluation.

**Reason:** The target overlaps for 21 sessions and cross-sectional rows from a
date share the same macro state. Random rows or unpurged folds would overstate
the independent evidence.

## 2026-07-30 - Require cross-sectional sector-macro interactions

**Decision:** Add macro main effects and sector-specific macro interactions to
the pooled linear model.

**Reason:** A macro value repeated across every sector on a date cannot change
that date's cross-sectional ranking without an interaction or sector-specific
exposure.

## 2026-07-30 - Select by rank IC, evaluate implementation by Sharpe

**Decision:** Tune inside each outer training window using mean rank IC, prefer
the simpler model within 0.005 IC, and evaluate the implemented portfolio using
net return, Sharpe, drawdown, turnover, and realized beta.

**Reason:** Model selection should match the ranking objective, while the
portfolio metrics answer whether the ranking survives construction and costs.

## 2026-07-30 - Reject the macro hypothesis

**Decision:** Report that the macro extension is not supported.

**Evidence:** Macro-aware models beat the selected price-only model in only 2
of 4 development folds. In the untouched 2025-2026 holdout, price-only Elastic
Net has rank IC 0.128 and 5-bp net Sharpe 0.959, versus 0.066 and 0.063 for
macro Elastic Net.

**Interpretation:** The macro portfolio is slightly positive after costs, but
the incremental claim fails both the majority-of-development-folds rule and the
holdout improvement tests. No new residual strategy will be introduced after
viewing diagnostics.
