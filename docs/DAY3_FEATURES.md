# Day 3 feature set

This file is generated from `config/features.toml` by
`src/sector_rotation/features.py`. Edit the registry, not this file.

- Registry version: 1
- Primary target: `target_relative_return_21d_next_open`
- Kept features: 20
- Rejected candidates: 2

Every feature is computed from information available at the close of date t, using only trailing windows. Cross-sectional normalization is per date, over that date's panel cross-section, which is the same basis the Day 2 panel uses for its own rank columns; model eligibility is applied separately through the readiness flags rather than by narrowing the ranking basis. Winsorization is recorded with a clipped-value count because at N=11 the 1st and 99th percentiles sit close to the observed extremes, and a rank is invariant to any monotone clip, so the effect is measured rather than assumed.

## Feature table

| Feature | Category | Risk model | Construction | Rationale |
| --- | --- | --- | --- | --- |
| `momentum_252_21d` | Internal | Fundamental | adjusted_close[t-21] / adjusted_close[t-252] - 1 | Intermediate-term trend continuation with the most recent month skipped, so the signal is not contaminated by short-horizon reversal and bid-ask bounce (Jegadeesh-Titman). The Day 2 panel carries only unskipped momentum. |
| `momentum_acceleration_21_126d` | Internal | Fundamental | momentum_21d - momentum_126d | Separates sectors whose recent trend is strengthening from those coasting on a stale six-month move. Rotation timing depends on the change in leadership, not its level. |
| `distance_from_252d_high` | Internal | Fundamental | adjusted_close[t] / max(adjusted_close[t-251..t]) - 1 | Proximity to a 52-week high is a bounded, scale-free trend measure that behaves differently from a return-based momentum column near turning points. |
| `volatility_126d` | Internal | Statistical | std(return_1d[t-125..t]) * sqrt(252) | Six-month realized volatility. Slower-moving companion to the panel's 21-day volatility and the denominator for risk-scaled momentum. |
| `volatility_ratio_21_126d` | Internal | Statistical | volatility_21d / volatility_126d | Volatility regime change at the sector level. A ratio above one means risk is being repriced now, which is when defensive rotation tends to pay. |
| `downside_volatility_63d` | Internal | Statistical | sqrt(mean(min(return_1d, 0)^2)[t-62..t]) * sqrt(252) | Semi-deviation isolates left-tail risk, which total volatility blurs. Sector drawdown risk is not symmetric around zero. |
| `vol_scaled_momentum_126d` | Internal | Fundamental | momentum_126d / volatility_126d | Risk-scaled momentum in the spirit of Barroso and Santa-Clara (2015): momentum per unit of realized risk is more stable through volatility regimes than the raw return, and it directly targets the momentum-crash problem. |
| `market_beta_252d` | Internal | Statistical | cov(return_1d, benchmark_return_1d) / var(benchmark_return_1d), 252d | Systematic market exposure. On an 11-sector cross-section this is the primary axis separating cyclical from defensive sectors, and it is the exposure a market-relative target does not remove. |
| `idiosyncratic_volatility_252d` | Internal | Statistical | sqrt(var(return_1d) - cov(return_1d, benchmark_return_1d)^2 / var(benchmark_return_1d)) * sqrt(252), 252d | Residual volatility from a rolling one-factor market model: the part of sector risk the benchmark does not explain. Closed-form residual variance avoids fitting a regression per date. |
| `bab_shrunk_beta` | Internal | Statistical | beta_hat = rho * (sigma_i / sigma_m), then beta = 0.6 * beta_hat + 0.4 * 1.0. sigma from 1-day log returns over 252 trading days; rho from 3-day overlapping log returns over the same 252-day window. | Paper-derived feature. Frazzini and Pedersen estimate beta from separate volatility and correlation components because the two converge at different speeds, use overlapping 3-day returns to correct for non-synchronous trading, and shrink toward one to damp estimation noise. The estimator is what this project borrows; the BAB portfolio weighting scheme, which is what the Novy-Marx and Velikov (2022) critique targets, is not used. |
| `beta_dgs10_change_126d` | External | Macro | rolling 126d beta of return_1d on the daily change in macro_level_DGS10_asof | Duration-like exposure. Utilities and real estate trade against long rates while financials often trade with them, so the sensitivity itself separates sectors even though the yield series does not. |
| `beta_nfci_change_126d` | External | Macro | rolling 126d beta of return_1d on the daily change in macro_level_NFCI_asof | Sensitivity to tightening financial conditions, which is the transmission channel this project argues drives sector leadership in stress. |
| `beta_oil_return_126d` | External | Macro | rolling 126d beta of return_1d on the daily return of macro_level_DCOILWTICO_asof | Energy input and output exposure. Positive for energy and materials, negative for transport-heavy and consumer sectors. |
| `beta_usd_return_126d` | External | Macro | rolling 126d beta of return_1d on the daily return of macro_level_DTWEXBGS_asof | Dollar exposure proxies foreign revenue share, which the ETF price series reveals without holdings look-through data. |
| `pca_loading_pc1_252d` | Internal | Statistical | loading on the 1st principal component of the trailing 252d sector return covariance, refit monthly | Statistical risk model. PC1 behaves like a broad market factor and captures systematic co-movement that a pre-specified characteristic list can miss. Refit on trailing data only; loadings are held constant between refits and signed so the loading vector sums positive, because eigenvector sign is arbitrary. |
| `pca_loading_pc2_252d` | Internal | Statistical | loading on the 2nd principal component of the trailing 252d sector return covariance, refit monthly | PC2 typically separates cyclical from defensive sectors. Statistically optimal but economically unlabelled, so it is carried as a risk control rather than an alpha story. |
| `pca_loading_pc3_252d` | Internal | Statistical | loading on the 3rd principal component of the trailing 252d sector return covariance, refit monthly | Included to test whether the data supports a third factor. Expected to be the least stable across refits, which is itself a reportable diagnostic. |
| `momentum_126d_rank_x_tight_conditions` | Cross | Macro | (momentum_126d_rank - 0.5) * regime_tight_financial_conditions_asof | Momentum's payoff is regime-dependent, and momentum crashes cluster in stressed, high-volatility states (Daniel and Moskowitz, 2016). This term lets the model give momentum a different slope when NFCI signals tight conditions, which is the mechanism behind Hypothesis 3 in the project charter. |
| `bab_shrunk_beta_rank_x_tight_conditions` | Cross | Macro | (bab_shrunk_beta_rank - 0.5) * regime_tight_financial_conditions_asof | The defensive-rotation hypothesis in one term: low-beta sectors should be favoured when financial conditions tighten and high-beta sectors when they loosen. Beta is close to a static sector characteristic on this universe, so the regime interaction is where its time variation comes from. |
| `momentum_126d_rank_x_curve_inverted` | Cross | Macro | (momentum_126d_rank - 0.5) * regime_curve_inverted_asof | An inverted curve is a distinct late-cycle regime from tight financial conditions. Carried to test whether the momentum slope shifts with the curve as well as with credit and funding stress. |

## Risk-model coverage

- **Fundamental** (4): momentum_252_21d, momentum_acceleration_21_126d, distance_from_252d_high, vol_scaled_momentum_126d
- **Macro** (7): beta_dgs10_change_126d, beta_nfci_change_126d, beta_oil_return_126d, beta_usd_return_126d, momentum_126d_rank_x_tight_conditions, bab_shrunk_beta_rank_x_tight_conditions, momentum_126d_rank_x_curve_inverted
- **Statistical** (9): volatility_126d, volatility_ratio_21_126d, downside_volatility_63d, market_beta_252d, idiosyncratic_volatility_252d, bab_shrunk_beta, pca_loading_pc1_252d, pca_loading_pc2_252d, pca_loading_pc3_252d

## Internal versus external

- **Cross** (3): momentum_126d_rank_x_tight_conditions, bab_shrunk_beta_rank_x_tight_conditions, momentum_126d_rank_x_curve_inverted
- **External** (4): beta_dgs10_change_126d, beta_nfci_change_126d, beta_oil_return_126d, beta_usd_return_126d
- **Internal** (13): momentum_252_21d, momentum_acceleration_21_126d, distance_from_252d_high, volatility_126d, volatility_ratio_21_126d, downside_volatility_63d, vol_scaled_momentum_126d, market_beta_252d, idiosyncratic_volatility_252d, bab_shrunk_beta, pca_loading_pc1_252d, pca_loading_pc2_252d, pca_loading_pc3_252d

## Paper-derived features

### `bab_shrunk_beta`

- **Source:** Frazzini, A. and Pedersen, L. H. (2014). Betting against beta. Journal of Financial Economics, 111(1), 1-25.
- **Link:** https://doi.org/10.1016/j.jfineco.2013.10.005
- **Reproduced from:** Section 3.1, equations for beta estimation and shrinkage
- **Construction as implemented:** beta_hat = rho * (sigma_i / sigma_m), then beta = 0.6 * beta_hat + 0.4 * 1.0. sigma from 1-day log returns over 252 trading days; rho from 3-day overlapping log returns over the same 252-day window.
- **Why it belongs here:** Paper-derived feature. Frazzini and Pedersen estimate beta from separate volatility and correlation components because the two converge at different speeds, use overlapping 3-day returns to correct for non-synchronous trading, and shrink toward one to damp estimation noise. The estimator is what this project borrows; the BAB portfolio weighting scheme, which is what the Novy-Marx and Velikov (2022) critique targets, is not used.
- **Deviations from the paper:** The paper uses a 5-year correlation window and a 1-year volatility window. This project uses 1 year for both. A 5-year window would leave XLC, which lists 2018-06-19, with no value until 2023 and would shrink the ranked cross-section from 11 back to 10 for five of the sample's years. The shrinkage weights 0.6/0.4 and the 3-day overlapping correlation are as published.

## Feature-search log

Every candidate considered is listed here, not only the survivors. Searching
many features and keeping the ones that work in sample is a multiple-testing
problem, so the rejected rows and the reason for rejection are part of the
record.

| Candidate | Status | Reason |
| --- | --- | --- |
| `momentum_252_21d` | kept | Kept. |
| `momentum_acceleration_21_126d` | kept | Kept. |
| `distance_from_252d_high` | kept | Kept. |
| `volatility_126d` | kept | Kept. |
| `volatility_ratio_21_126d` | kept | Kept. |
| `downside_volatility_63d` | kept | Kept. |
| `vol_scaled_momentum_126d` | kept | Kept. |
| `market_beta_252d` | kept | Kept. |
| `idiosyncratic_volatility_252d` | kept | Kept. |
| `bab_shrunk_beta` | kept | Kept. |
| `relative_strength_126d` | rejected | Rank-identical to momentum_126d. The benchmark term is one number per date, so subtracting it is a constant shift within each cross-section and cannot change the within-date ordering. It would add a redundant column and dilute feature-importance attribution without adding information to a ranking model. |
| `beta_dgs10_change_126d` | kept | Kept. |
| `beta_nfci_change_126d` | kept | Kept. |
| `beta_oil_return_126d` | kept | Kept. |
| `beta_usd_return_126d` | kept | Kept. |
| `macro_level_NFCI_direct` | rejected | Zero cross-sectional variance. Every macro level column takes one identical value across all 11 ETFs on a given date, so it is constant within each cross-section and contributes nothing to a within-date ranking; per-date demeaning sends it to exactly zero. This is why the macro overlay enters this project as per-sector rolling betas and as regime interactions instead. The same argument rejects every raw macro_level_*, macro_change_*, and macro_return_* column as a direct ranking feature. |
| `pca_loading_pc1_252d` | kept | Kept. |
| `pca_loading_pc2_252d` | kept | Kept. |
| `pca_loading_pc3_252d` | kept | Kept. |
| `momentum_126d_rank_x_tight_conditions` | kept | Kept. |
| `bab_shrunk_beta_rank_x_tight_conditions` | kept | Kept. |
| `momentum_126d_rank_x_curve_inverted` | kept | Kept. |

## Cleaning and normalization policy

| Feature | Winsorized | Normalization | Min periods | Expected sign |
| --- | --- | --- | --- | --- |
| `momentum_252_21d` | yes | pct_rank | 253 | + |
| `momentum_acceleration_21_126d` | yes | pct_rank | 127 | + |
| `distance_from_252d_high` | yes | pct_rank | 252 | + |
| `volatility_126d` | yes | pct_rank | 126 | - |
| `volatility_ratio_21_126d` | yes | pct_rank | 126 | - |
| `downside_volatility_63d` | yes | pct_rank | 63 | - |
| `vol_scaled_momentum_126d` | yes | pct_rank | 126 | + |
| `market_beta_252d` | yes | pct_rank | 252 | none |
| `idiosyncratic_volatility_252d` | yes | pct_rank | 252 | - |
| `bab_shrunk_beta` | yes | pct_rank | 254 | none |
| `beta_dgs10_change_126d` | yes | pct_rank | 126 | none |
| `beta_nfci_change_126d` | yes | pct_rank | 126 | none |
| `beta_oil_return_126d` | yes | pct_rank | 126 | none |
| `beta_usd_return_126d` | yes | pct_rank | 126 | none |
| `pca_loading_pc1_252d` | yes | pct_rank | 252 | none |
| `pca_loading_pc2_252d` | yes | pct_rank | 252 | none |
| `pca_loading_pc3_252d` | yes | pct_rank | 252 | none |
| `momentum_126d_rank_x_tight_conditions` | no | pct_rank | 126 | none |
| `bab_shrunk_beta_rank_x_tight_conditions` | no | pct_rank | 254 | none |
| `momentum_126d_rank_x_curve_inverted` | no | pct_rank | 126 | none |

## Coverage of the accepted build

- Rows: 55834
- Columns: 120
- Rows with every kept feature available: 10622
- Rows also carrying a realized label: 10439
- First such date: 2019-08-13
- Last such date: 2026-07-27
- Cross-section when every feature is available: median 11, minimum 9

### Usable window by feature family

Requiring the full feature set shortens the sample to the shortest-lived
input. Each family therefore carries its own readiness flag so a model
rung can use the longest window its own inputs support.

| Family | Eligible rows | Trainable rows | First date | Last date |
| --- | --- | --- | --- | --- |
| `ready_trend` | 53058 | 52829 | 2005-01-03 | 2026-07-27 |
| `ready_risk` | 54444 | 54215 | 2004-07-06 | 2026-07-27 |
| `ready_market_relative` | 53036 | 52807 | 2005-01-05 | 2026-07-27 |
| `ready_macro_beta` | 10622 | 10439 | 2019-08-13 | 2026-07-27 |
| `ready_statistical` | 52854 | 52625 | 2005-02-01 | 2026-07-27 |
| `ready_interaction` | 20233 | 20004 | 2019-02-12 | 2026-07-27 |
| `ready_price_only` | 52854 | 52625 | 2005-02-01 | 2026-07-27 |

| Feature | Non-null rows | First date | Values clipped by winsorization |
| --- | --- | --- | --- |
| `momentum_252_21d` | 53062 | 2005-01-03 | 10848 |
| `momentum_acceleration_21_126d` | 54446 | 2004-07-06 | 11100 |
| `distance_from_252d_high` | 53069 | 2004-12-31 | 9538 |
| `volatility_126d` | 54444 | 2004-07-06 | 11100 |
| `volatility_ratio_21_126d` | 54444 | 2004-07-06 | 11100 |
| `downside_volatility_63d` | 55137 | 2004-04-02 | 11226 |
| `vol_scaled_momentum_126d` | 54444 | 2004-07-06 | 11100 |
| `market_beta_252d` | 53058 | 2005-01-03 | 10848 |
| `idiosyncratic_volatility_252d` | 53058 | 2005-01-03 | 10848 |
| `bab_shrunk_beta` | 53036 | 2005-01-05 | 10844 |
| `beta_dgs10_change_126d` | 51024 | 2006-01-05 | 10340 |
| `beta_nfci_change_126d` | 36213 | 2011-12-01 | 7106 |
| `beta_oil_return_126d` | 27976 | 2011-10-13 | 5508 |
| `beta_usd_return_126d` | 19213 | 2019-08-13 | 3494 |
| `pca_loading_pc1_252d` | 52858 | 2005-02-01 | 10808 |
| `pca_loading_pc2_252d` | 52858 | 2005-02-01 | 10808 |
| `pca_loading_pc3_252d` | 52858 | 2005-02-01 | 10808 |
| `momentum_126d_rank_x_tight_conditions` | 54446 | 2004-07-06 | 0 |
| `bab_shrunk_beta_rank_x_tight_conditions` | 53036 | 2005-01-05 | 0 |
| `momentum_126d_rank_x_curve_inverted` | 54446 | 2004-07-06 | 0 |
