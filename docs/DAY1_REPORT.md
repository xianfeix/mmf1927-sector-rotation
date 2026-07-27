# Day 1 data-sourcing report

## Final snapshot

- Snapshot ID: `20260727T233758Z`
- Pull date: 2026-07-27 UTC
- Requested window: 2004-01-01 through 2026-07-27
- Raw responses: 19
- Raw bytes: 7,432,649
- Integrity result: pass; every file matches the manifest byte count and
  SHA-256 digest

## Price layer

Twelve exact Yahoo Finance chart JSON responses were cached: the 11 ranked
sector ETFs plus SPY as benchmark.

- Nine sector ETFs and SPY begin on 2004-01-02.
- XLRE begins on 2015-10-08.
- XLC begins on 2018-06-19.
- All series extend through 2026-07-27.
- Yahoo returned placeholder rows with missing OHLC/adjusted close for XLE and
  XLRE on 2026-07-24. They remain untouched in raw data, are flagged invalid in
  the processed panel, and are not imputed.

The changing 9-to-10-to-11 sector breadth is intentional. A post-2018 common
sample is reserved as a robustness check.

## Macro layer

Seven exact FRED graph CSV responses were cached:

- DGS2 and DGS10 Treasury yields;
- T10YIE breakeven inflation;
- DTWEXBGS broad US dollar index;
- DCOILWTICO WTI spot price;
- NFCI financial conditions;
- DFF effective federal funds rate.

The initial source audit rejected raw ICE BofA high-yield and CBOE VIX files
from the committed snapshot because their redistribution terms were less
suitable for a team GitHub repository. NFCI and price-derived realized
volatility provide the corresponding prototype concepts.

## Availability convention

The raw files record observation dates, not a fully reconstructed release
calendar. The processed prototype applies explicit conservative trading-day
lags:

| Series | Lag |
| --- | ---: |
| DGS2, DGS10, T10YIE, DTWEXBGS, DFF | 1 |
| NFCI | 3 |
| DCOILWTICO | 5 |

This reduces same-day release leakage. It does not remove latest-vintage
revision bias; an ALFRED vintage/release-aware join remains the main Day 2
upgrade.

## Alpha panel result

The reproducible build produces:

- 55,834 ETF-date rows;
- 43 documented columns, including an explicit price-validity flag;
- 2004-01-02 through 2026-07-27 coverage;
- zero duplicate `(date, ticker)` keys;
- zero OHLC logic failures;
- 9-11 valid prices per trading date;
- target labels clearly separated from model features.

Generated panels remain untracked because they can be rebuilt byte-for-byte in
structure from the committed raw snapshot. The manifest and raw responses are
the Day 1 graded artifacts.

## Disclosed limitations

- Yahoo adjusted histories can be revised after corporate actions.
- The ETF universe is today's named suite and fund histories have unequal
  inception dates.
- FRED responses are the latest revised vintage.
- The publication lags are documented assumptions, not exact release
  timestamps.
- Small-\(N\) daily IC will be noisy; time-series and portfolio metrics are
  required.
