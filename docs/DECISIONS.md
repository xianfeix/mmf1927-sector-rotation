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

## 2026-07-29 - Build features in a separate additive layer

**Decision:** Add `src/sector_rotation/features.py` on top of the accepted panel
instead of extending `panel.py`. The cleaning layer, its outputs, and its
committed manifests are left unchanged.

**Reason:** The Day 2 panel is an accepted artifact with a published hash and a
lineage manifest. Keeping feature construction in its own module preserves that
record, keeps the raw-clean-feature commit separation the course expects, and
means a feature bug cannot invalidate the cleaning layer.

**Consequence:** The benchmark is not in the panel, because the panel filters to
the ranked universe and retains only forward-looking benchmark labels.
Market-relative features rebuild SPY's trailing series from the same immutable
snapshot by reusing the panel's own price-adjustment function, so there is one
adjustment code path rather than two.

## 2026-07-29 - Drive features from a registry file

**Decision:** Declare every feature in `config/features.toml` with its formula,
rationale, expected sign, minimum history, cleaning rule, risk-model bucket, and
citation. Generate `docs/DAY3_FEATURES.md` from it on every build.

**Reason:** The deliverable table and the code cannot drift apart if both come
from one file. Rejected candidates stay in the registry with a written reason,
which makes the feature-search log a by-product of the build rather than a
separate document that has to be maintained.

**Consequence:** `docs/DAY3_FEATURES.md` is generated and must not be
hand-edited.

## 2026-07-29 - Macro series enter as exposures and interactions, never as levels

**Decision:** Do not use any `macro_level_*`, `macro_change_*`, or
`macro_return_*` column as a direct ranking feature. Use four rolling
126-session per-sector betas and three regime interaction terms instead.

**Reason:** Measured on the accepted panel, the maximum within-date standard
deviation of those columns is exactly zero: each takes one identical value across
all eleven ETFs on a date. A constant cannot change a within-date ordering, so a
raw macro column contributes nothing to a cross-sectional rank and per-date
demeaning sends it to exactly zero.

**Recorded as:** `macro_level_NFCI_direct` is retained in the registry as a
rejected candidate so the argument is on the record rather than implied by
omission. `relative_strength_126d` is rejected on the same logic, being
rank-identical to `momentum_126d` once the per-date benchmark constant is removed.

## 2026-07-29 - Split model eligibility from macro freshness

**Decision:** Publish readiness flags per feature family. Families that read no
macro input are gated on a new `price_base_ready` predicate rather than on the
panel's `feature_ready`.

**Reason:** `feature_ready` requires every configured macro series to be present
and non-stale, so it starts on 2019-02-12. Applying it to a price-only model
would discard fourteen years of otherwise valid history, including the financial
crisis, for inputs that never touch macro data. The price-only family reaches
52,625 trainable rows from 2005-02-01 against 10,439 from 2019-08-13 with the
macro families included.

**Supersedes:** the open question in the Day 1 handoff about choosing between the
dynamic universe and the post-2018 common sample. Both are now available and
flagged, so the choice is made per model rung and reported rather than made once
for the whole project.

**Required when reporting:** the feature-family ablation must be run on the common
window. The longer price-only window is reported separately, not compared across
windows.

## 2026-07-29 - Keep winsorization but report its measured effect

**Decision:** Winsorize each constructed feature per date at p1/p99, keep the raw
and winsorized copies, and record the number of values clipped per feature.

**Reason:** The Day 2 decision to preserve magnitudes and rank the cross-section
carries over to constructed features, which can produce extremes from their own
construction even on a clean panel. On nine to eleven observations the effect is
small enough that it should be measured rather than assumed: for
`volatility_126d`, 20.4 percent of values are clipped, all of them the per-date
minimum or maximum, with a median clip of 0.034 cross-sectional standard
deviations, and the percentile rank is provably identical with and without it.

**Consequence:** Winsorization affects only the raw and z-score paths. It cannot
move a ranked model input, which is what the models will consume.

## 2026-07-29 - Use Frazzini-Pedersen shrunk beta as the paper feature

**Decision:** Reproduce the shrunk-beta estimator: volatility from one-day log
returns over 252 sessions, correlation from three-day overlapping log returns
over the same window, and the published 0.6/0.4 shrinkage toward one.

**Reason:** The construction is fully specified in the paper, needs only prices,
and produces genuine cross-sectional variation on this universe.

**Deviation:** The paper uses a five-year correlation window; this build uses one
year. Five years would leave XLC, listed 2018-06-19, without a value until 2023
and would hold the ranked cross-section at ten members for five more years.

**Boundary:** Only the estimator is borrowed. The BAB portfolio weighting scheme,
which is what the Novy-Marx and Velikov (2022) replication critique targets, is
not used.

**Known weakness:** Sector betas are highly persistent, so this feature is close
to a static sector characteristic. Its time-varying content is expected to come
from the regime interaction rather than from the level.

## 2026-07-29 - Refit rolling PCA on the first session of each month

**Decision:** Key monthly PCA refits to the first observed session of each month
and estimate the covariance on the 252 sessions ending on the previous session.

**Reason:** The first implementation refit on the last observed session of each
month. Whether a date is a month's final session is not knowable without future
data, so feature values changed when the sample was extended. The truncation test
caught it. The current rule depends only on the preceding session's calendar
month and is therefore reproducible on any sample end date.

**Also fixed by this rule:** loadings in force at date \(t\) were computable at
the close of \(t-1\), which is stricter than the project's general convention
that a feature may read date \(t\).

## 2026-07-29 - Defer moving the macro-beta drivers to 21-day changes

**Decision:** Ship the four macro betas on one-day driver changes for now, and
record the horizon question as open before the ablation is interpreted.

**Reason:** Availability lags and causal carry-forward make the point-in-time
one-day change exactly zero on 80.9 percent of sessions for NFCI, 79.5 percent
for DCOILWTICO, and 79.3 percent for DTWEXBGS; only DGS10 moves on most sessions.
A 126-session beta on such a driver rests on roughly twenty-five effective
observations while presenting as a 126-observation regression, and the mean oil
beta for XLE is +0.001 as a direct consequence.

**Options:** regress on the 21-day macro changes the panel already publishes, or
estimate the betas at weekly frequency. Either is a one-line registry change plus
one line in the macro-beta block.

**Interim reading:** these four features measure sensitivity to lagged macro
updates, not to contemporaneous macro moves, and must be described that way.
