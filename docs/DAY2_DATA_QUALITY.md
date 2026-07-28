# Day 2 data-quality memo

## Accepted artifact

The accepted build uses ALFRED composite snapshot `20260728T231348Z`, whose
parent is the unchanged Day 1 Yahoo snapshot `20260727T233758Z`. The clean
producing commit is `3c132ad1f29eabfe965ab2da8bb801e693393107`. Its committed
derived manifest is
`data/derived/manifests/20260728T231348Z_3c132ad1f29e.json`.

The Zstandard-compressed Parquet file is rebuildable and therefore ignored by
Git. It contains 55,834 rows, 127 columns, and 11 sector ETFs from 2004-01-02
through 2026-07-27. The output is 11,821,214 bytes with SHA-256
`b5c565808ab57b543585c8f42cac99883982898009a452115796abaabbc47ef3`.
There are 20,324 feature-ready rows and 20,095 training-ready rows. The first
feature-ready date is 2019-02-12 because that is when every configured macro
series has a knowable initial-release history.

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
vendor errors. The accepted panel has exactly two invalid price rows and 233
missing primary targets.

Macro values use a backward as-of join from ALFRED initial releases. A release
becomes available on the next SPY session because ALFRED supplies a date but no
intraday timestamp. Last observations are carried causally for at most five
trading sessions for daily series and ten for weekly NFCI. The panel stores
observation, release, availability, age, carried-forward, and stale fields.
Values older than the limit become missing; backward interpolation is never
used.

ALFRED does not supply initial-release history for every series back to 2004.
The exact vendor responses saying that a series did not yet exist in ALFRED are
preserved and hashed as empty real-time chunks. Initial-release coverage begins
on 2005-07-06 for DGS2, DGS10, and DFF; 2011-04-13 for DCOILWTICO;
2011-06-02 for NFCI; 2014-01-28 for T10YIE; and 2019-02-11 for DTWEXBGS.
Those earlier cells remain missing rather than being filled from a later
vintage.

One DCOILWTICO vendor record has observation date 2012-12-27 and release date
2012-12-26. The raw dates and an explicit anomaly flag are retained. Its
availability basis is conservatively floored at the observation date, so the
value first enters on the next SPY session, 2012-12-28. This prevents a value
from becoming usable before the date it describes.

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
The accepted panel preserves 878 cash-dividend events and six split events.
No adjusted daily return exceeded the 40% review threshold.

## Target and lineage

The primary continuous label enters at adjusted open on \(t+1\), exits at
adjusted close on \(t+21\), and subtracts SPY over the same interval. A
close-to-close robustness label remains separate. All labels are named in the
schema as forbidden model inputs.

The generated lineage manifest records the producing Git commit, input and
configuration hashes, cleaning parameters, pinned package versions, output
hash, schema hash, and quality report. Hash verification passed, Parquet
round-tripped dates, nullable integers, and booleans, and the model-feature
interface has zero overlap with the six future target columns.

## Acceptance results

- Zero duplicate `(date, instrument_id)` keys, pre-listing rows, impossible
  OHLC rows, and future macro joins.
- Membership is nine funds from 2004-01-02, ten from XLRE's 2015-10-08
  listing, and eleven from XLC's 2018-06-19 listing.
- Zero stale observations or invalid prices are marked feature-ready.
- Exactly the two known XLE/XLRE 2026-07-24 placeholder rows are retained and
  flagged invalid.
- Raw prices remain distinct from adjusted prices; adjusted returns avoid
  artificial split-day crashes.
- The primary next-open label and close-to-close robustness labels are all
  declared future information and excluded from candidate model features.
