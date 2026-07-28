# Day 2 data-quality memo

## Panel definition

The analysis unit is one dated Select Sector SPDR ETF. Membership comes from a
dated security master using official exchange listing dates, permanent ISINs,
and optional delisting dates. The original nine funds are in the sample from
2004-01-02, XLRE enters on 2015-10-08, and XLC enters on 2018-06-19. No
pre-listing history is fabricated. SPY supplies the trading calendar and
benchmark return but is not a ranked member.

## Missingness

Price fields are never imputed. Yahoo's XLE and XLRE placeholder rows on
2026-07-24 remain missing, invalidate return windows that touch them, and
cannot be feature-ready. Pre-listing history, 126-observation warm-up periods,
and the final 21-session target horizon are structural missingness rather than
vendor errors.

Macro values use a backward as-of join from ALFRED initial releases. A release
becomes available on the next SPY session because ALFRED supplies a date but no
intraday timestamp. Last observations are carried causally for at most five
trading sessions for daily series and ten for weekly NFCI. The panel stores
observation, release, availability, age, carried-forward, and stale fields.
Values older than the limit become missing; backward interpolation is never
used.

## Outliers and corporate actions

Hard data errors fail validation: duplicate keys, nonpositive prices or
adjustment factors, negative volume, impossible OHLC ranges, pre-listing rows,
and future macro joins. Adjusted one-day returns beyond 40% are review flags,
not automatic deletions. Momentum and volatility retain their original values,
gain per-date p1/p99 winsorized copies, and are percentile-ranked for the
small 9-11 member cross-section.

Yahoo raw OHLC, adjusted close, the adjustment factor, adjusted OHLC, cash
dividends, and split ratios are separate columns. Returns and labels use
adjusted prices, so splits do not create artificial crashes. Yahoo can revise
its adjusted history after later corporate actions; preserving the exact Day 1
response and disclosing this vendor limitation is the available control.

## Target and lineage

The primary continuous label enters at adjusted open on \(t+1\), exits at
adjusted close on \(t+21\), and subtracts SPY over the same interval. A
close-to-close robustness label remains separate. All labels are named in the
schema as forbidden model inputs.

The generated lineage manifest records the producing Git commit, input and
configuration hashes, cleaning parameters, pinned package versions, output
hash, and quality report. Exact final row, readiness, and missing-target counts
are taken from that committed manifest rather than copied manually between
documents.
