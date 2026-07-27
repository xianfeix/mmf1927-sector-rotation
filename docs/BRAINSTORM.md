# Option 2 extension brainstorm

The current code supports the recommended first direction, but the team should
challenge it before Day 3 rather than treating the starter thesis as settled.

## Direction A - Macro-regime-aware sector rotation (recommended)

**Question:** Do rates, inflation expectations, financial conditions, the
dollar, and oil improve 21-day sector rankings beyond momentum?

**Why it fits:** Strong economic story, free data, multiple regimes, and a clean
price-only baseline.

**Main risk:** Revised macro history can make small gains look stronger than
they are. The ALFRED/release-aware upgrade matters.

## Direction B - Sector leadership breadth and dispersion

**Question:** Does cross-sector return dispersion predict whether momentum will
persist or mean-revert?

**Features:** Cross-sectional dispersion, fraction above moving averages,
rolling rank stability, and SPY realized volatility.

**Why it fits:** Uses only the already cached ETF data, avoids macro release
timing, and makes a strong robustness model.

**Main risk:** With only 9-11 sectors, breadth statistics are coarse.

## Direction C - Conditional cyclical-versus-defensive allocation

**Question:** Can the model first predict a cyclical/defensive regime and then
rank ETFs within the selected sleeve?

**Possible groups:** Cyclical (XLB, XLE, XLF, XLI, XLK, XLY) versus defensive
(XLP, XLU, XLV, XLRE), with XLC handled explicitly.

**Why it fits:** Easy to explain under Q&A and directly tied to macro regimes.

**Main risk:** Hand-defined sector labels can bake the expected result into the
design. Groups and decision rules must be fixed before looking at final returns.

## Direction D - Add factor/smart-beta ETFs

**Question:** Does the same model generalize from sectors to value, momentum,
quality, and low-volatility ETFs?

**Why it fits:** Enlarges the cross-section and tests generalization.

**Main risk:** Different inception dates, overlapping exposures, and an expanded
scope could dilute the core one-week deliverable.

## Recommended minimum experiment matrix

| Test | Purpose |
| --- | --- |
| 6-month relative momentum | Naive baseline |
| Price-only regularized model | Fair ML baseline |
| Price + macro regularized model | Main incremental test |
| Price + macro boosted-tree model | Nonlinearity test |
| Dynamic 2006+ sample | Main multi-regime panel |
| Common post-2018 sample | Equal-universe robustness |
| Feature-family ablations | Identify what actually helps |
| Gross and net portfolio results | Check turnover/cost fragility |

## Decisions to make with teammates

1. Keep 21 trading days or compare 5/21/63-day horizons?
2. Use the dynamic universe as primary, or the post-2018 common sample?
3. How much Day 2 time should go to ALFRED vintages versus a price-only
   robustness model?
4. Long top three/short bottom three, or rank-weight all available sectors?
5. What transaction-cost assumption is defensible for liquid sector ETFs?
6. Which teammate owns the baseline, macro data audit, alternative model, and
   evaluation?

The current recommendation is Direction A as the main story and Direction B as
the most valuable robustness extension.
