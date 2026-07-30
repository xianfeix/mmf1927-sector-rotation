# Day 3 feature-quality memo

## Scope of this memo

Day 3 has two halves. This memo covers the first: constructing and documenting the
feature set. Model fitting, the walk-forward validation scheme, and the first IC and
hit-rate read are not yet done and are recorded as open work at the end.

## Accepted artifact

The accepted build reads analysis panel
`data/processed/analysis_panel_20260728T231348Z_3e20edfcadc8.parquet`, rebuilt from
ALFRED composite snapshot `20260728T231348Z`. That rebuild is byte-identical to the
Day 2 accepted build: SHA-256
`b5c565808ab57b543585c8f42cac99883982898009a452115796abaabbc47ef3`, matching the
value recorded in the Day 2 memo.

The feature matrix is
`data/processed/feature_matrix_20260728T231348Z_3e20edfcadc8.parquet`, 17,997,730
bytes, SHA-256
`c4eff4a9e17d86f95161a270774229ebd3612bb211fd009abd04302259f0debe`. It contains
55,834 rows and 120 columns covering 2004-01-02 through 2026-07-27, and like the
panel it is rebuildable and therefore ignored by Git. Its derived manifest is
`data/derived/manifests/20260728T231348Z_3e20edfcadc8_features.json`.

The producing commit recorded in that manifest is
`3e20edfcadc806f0ca786dbd5981ddf95512cf6d` with
`git_worktree_clean_at_build: false`, because the build ran before the Day 3 files
were committed. The build must be re-run from a clean worktree before this artifact
is quoted as final; that is listed as open work below.

## Feature set

Twenty features are kept and two candidates are rejected. The registry
`config/features.toml` is the single source of truth: it holds each feature's
formula, economic rationale, expected sign, minimum history, cleaning decision,
risk-model bucket, and citation. `docs/DAY3_FEATURES.md` is generated from it on
every build and must not be edited by hand.

Risk-model buckets are all populated: eleven statistical, five fundamental, four
macroeconomic. The physical framing splits into thirteen internal, four external,
and three cross features. Six computation blocks produce them: trend, risk,
market-relative, macro-beta, statistical, and interaction.

The paper-derived feature is the Frazzini and Pedersen (2014) shrunk beta, with
volatility from one-day log returns over 252 sessions, correlation from three-day
overlapping log returns over the same window, and the published 0.6/0.4 shrinkage
toward one. The single deviation is the correlation window: the paper uses five
years, this build uses one. A five-year window would leave XLC, which lists
2018-06-19, without a value until 2023 and would hold the ranked cross-section at
ten members for five additional years. Only the estimator is borrowed. The BAB
portfolio weighting scheme, which is what the Novy-Marx and Velikov (2022)
replication critique targets, is not used.

## Why macro series enter as exposures, not as levels

Every `macro_level_*`, `macro_change_*`, and `macro_return_*` column takes one
identical value across all eleven ETFs on a given date. Measured on the accepted
panel, the maximum within-date standard deviation of those columns is exactly
`0.000e+00`. A constant cannot change a within-date ordering, so no raw macro column
can contribute to a cross-sectional rank; per-date demeaning sends it to exactly
zero. `macro_level_NFCI_direct` is retained in the registry as a rejected candidate
so this argument is on the record rather than implied by omission.

The macro overlay therefore enters two ways. Four rolling 126-session betas give each
sector its own sensitivity to the ten-year yield, financial conditions, oil, and the
dollar, and these do vary across sectors. Three interaction terms let momentum and
beta carry a different slope when financial conditions are tight or the curve is
inverted.

Sector separation is as expected. Over the macro-eligible window the mean rolling
market beta is 1.31 for XLK, 1.12 for XLY, 0.53 for XLU, and 0.48 for XLP, and the
BAB estimator visibly compresses those toward one, at 1.18 and 0.68 respectively.

## Point-in-time discipline

Every feature reads observations up to and including its own date. Every rolling
window sets `min_periods` equal to the window, so a window containing any missing
value yields a missing feature rather than a thin estimate. Nothing is imputed at the
feature layer; an unavailable feature stays missing and its readiness flag is false.

Two guards are executed rather than asserted. `tests/test_features.py` recomputes the
whole feature set on a panel truncated at an earlier date and requires every shared
row to match the untruncated run exactly. A second test scans the module source and
fails on `center=True` or a negative `shift`, the two patterns named on the Day 3
look-ahead slide.

The truncation test caught a real defect during development. The first version of the
rolling PCA block refit on the last observed date of each month, but whether a date is
a month's final session is not knowable without future data, so loadings changed when
the sample was extended. Refits are now keyed to the first observed session of each
month and estimate the covariance on the 252 sessions ending on the previous session,
which is both strictly trailing and independent of how much data follows.

## Feature-level cleaning, measured

Winsorization is applied to each constructed feature per date, separately from the
Day 2 treatment of its inputs. On this cross-section its effect is small and can be
quantified rather than assumed. For `volatility_126d`, 20.4 percent of non-null values
are clipped; 100.0 percent of those clipped values are the per-date minimum or
maximum; the median clip is 0.034 cross-sectional standard deviations; and the
percentile rank is identical with and without it.

That is the expected behaviour of p1/p99 bounds on nine to eleven observations: the
percentiles interpolate close to the observed extremes, so winsorization nudges the
two tails of each date and nothing else. Because rank is invariant to any monotone
clip, winsorization matters only for the raw and z-score paths, not for the ranked
inputs the models will consume. The clipped-value count is recorded per feature in
the coverage report so this stays a measured fact.

Percentile rank per date is the primary normalization, consistent with the Day 2
decision to rank the small cross-section. Ranks are computed over each date's panel
cross-section, the same basis the Day 2 panel used for its own rank columns; model
eligibility is applied separately through readiness flags rather than by narrowing the
ranking basis.

## Usable window by feature family

The Day 2 memo records that the panel's first feature-ready date is 2019-02-12,
because `feature_ready` requires every configured macro series to have a knowable
initial release and DTWEXBGS has none before then. That gate is correct for a model
that reads macro inputs, but applying it to a price-only model would discard fourteen
years of otherwise valid history, including the financial crisis.

`price_base_ready` reproduces the non-macro half of the panel's gate from the panel's
own published columns: universe membership, a valid price observation, the
126-observation minimum history, and non-missing six-month momentum and 21-day
volatility. Families that read no macro input are gated on it. Nothing is recomputed;
every input is a column the panel already publishes.

| Family | Eligibility base | Eligible rows | Trainable rows | First date |
| --- | --- | --- | --- | --- |
| `ready_risk` | `price_base_ready` | 54,444 | 54,215 | 2004-07-06 |
| `ready_trend` | `price_base_ready` | 53,058 | 52,829 | 2005-01-03 |
| `ready_market_relative` | `price_base_ready` | 53,036 | 52,807 | 2005-01-05 |
| `ready_statistical` | `price_base_ready` | 52,854 | 52,625 | 2005-02-01 |
| `ready_price_only` | `price_base_ready` | 52,854 | 52,625 | 2005-02-01 |
| `ready_interaction` | `feature_ready` | 20,233 | 20,004 | 2019-02-12 |
| `ready_macro_beta` | `feature_ready` | 10,622 | 10,439 | 2019-08-13 |
| `training_ready_all_features` | `feature_ready` | 10,622 | 10,439 | 2019-08-13 |

All families end 2026-07-27. When every feature is available the ranked cross-section
has a median of eleven members and a minimum of nine.

This maps onto the charter's model ladder. The momentum benchmark and the price-only
penalized regression can use 52,625 training rows from 2005-02-01, which spans the
financial crisis, the post-crisis expansion, COVID, and the 2022 rate shock. The
macro-aware rungs are limited to 10,439 rows from 2019-08-13, which spans COVID and
2022 but not the crisis. The feature-family ablation must therefore be reported on the
common window to be a fair comparison, with the longer price-only window reported
separately rather than compared directly.

## Known limitations

**The macro drivers are step functions.** Availability lags and causal
carry-forward mean the one-day point-in-time change is exactly zero on 80.9 percent of
sessions for NFCI, 79.5 percent for DCOILWTICO, and 79.3 percent for DTWEXBGS. Only
DGS10 moves on most sessions, at 11.7 percent zero. A 126-session beta on such a
driver rests on roughly twenty-five effective observations while presenting as a
126-observation regression, and the mean oil beta for XLE is +0.001 as a direct
consequence. The four macro-beta features should be read as sensitivity to lagged
macro updates, not to contemporaneous macro moves. Re-estimating them on the 21-day
macro changes the panel already publishes is the identified fix and is open work.

**Beta is close to a static sector characteristic.** On this universe the market-beta
and BAB rankings are highly persistent, which scores well on turnover and stability
and poorly on time variation. Their time-varying content is expected to come from the
regime interaction rather than from the level.

**PC3 stability is untested.** The third principal component is carried deliberately
to test whether the data supports a third factor. Loading stability across refits has
not yet been measured and is expected to be the weakest of the three.

**Interaction terms inherit the macro window.** Because the regime dummies come from
macro levels, all three interactions are limited to 2019-02-12 onward even though
their price-side input reaches back to 2005.

## Inherited and environment issues found during this build

These are outside the feature layer but were found while running it and are recorded
so they are not rediscovered later.

- `config/project.toml` sets `end_date = "today"`, so `scripts/validate_raw.py` and
  `scripts/build_alpha_panel.py` fail one day after any pull: ALFRED chunk coverage
  no longer spans the project window. The Day 3 panel rebuild was produced by calling
  `build_alpha_panel` directly. Pinning `end_date` to the snapshot date would make
  the accepted build reproducible on any later day.
- The local virtual environment had drifted from `requirements.lock`: `pyarrow` and
  `python-dotenv` were both absent, which blocks every Parquet write and the
  collection of `tests/test_sources.py`. Both were reinstalled at their locked
  versions. The lock file itself is correct.
- `python -m ruff check .` reports five pre-existing errors in
  `notebooks/01_clean_eda.ipynb`: three E402, one E501, and one B023. Because CI runs
  that command over the repository root, the workflow is currently failing. The Day 2
  checklist records Actions as passing, so that line needs revisiting. No `src`,
  `scripts`, or `tests` file reports an error.

## Acceptance results

- Registry validation passes: unique names, no collision with any label column, every
  rejected candidate carries a written reason, and at least one kept paper-derived
  feature with a citation, a reproduced section, and stated deviations.
- Twenty kept features populate all three risk-model buckets.
- Maximum within-date standard deviation of every raw macro column is exactly zero,
  which is the recorded basis for rejecting them as direct ranking features.
- Recomputing every feature on a truncated panel reproduces all shared rows.
- The module contains no centred window and no negative shift.
- Zero feature names collide with the six label columns, and the schema names all six
  as forbidden model inputs.
- Ranks are identical with and without winsorization, confirming the clip cannot move
  a ranked input.
- 35 tests pass, 19 of them new. `ruff check src scripts tests` is clean.

## Open work before Day 3 is complete

- Re-run the feature build from a clean worktree so the manifest records
  `git_worktree_clean_at_build: true`, then update the hashes above.
- Decide whether the macro-beta drivers move to 21-day changes.
- Build `metrics.py`: rank IC, IC-IR, directional hit rate, and top-three minus
  bottom-three spread.
- Build the purged and embargoed walk-forward splitter. With a 21-session overlapping
  label, train and validation folds need at least a 21-session gap.
- Fit the four-rung model ladder and record the first IC and hit-rate read.
- Add `lightgbm` to the environment and regenerate `requirements.lock`.
- Measure the correlation clusters and VIF across the twenty kept features and record
  any resulting drop.
