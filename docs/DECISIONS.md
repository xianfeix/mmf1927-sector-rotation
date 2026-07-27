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
