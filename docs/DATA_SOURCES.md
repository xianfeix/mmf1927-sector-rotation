# Data sources and provenance policy

## Source inventory

| Source | Raw content | Access | Point-in-time issue | Raw cache |
| --- | --- | --- | --- | --- |
| Yahoo Finance chart endpoint | Daily OHLC, adjusted close, volume, splits, dividends | Public unofficial endpoint; educational/personal-use constraints | Adjusted history can change after corporate actions; no vendor guarantee | Exact JSON response per ticker |
| FRED graph CSV | Treasury yields, breakeven inflation, dollar, oil, NFCI, fed funds | Public no-key CSV | Latest revised vintage; release timing and revisions are not reconstructed | Exact CSV response per series |

Universe names are checked against State Street's official Select Sector ETF
list. SPY is added only as a benchmark.

## Configured FRED series

| Series | Intended role |
| --- | --- |
| DGS2 | Front-end rate level/change |
| DGS10 | Long rate and curve slope |
| T10YIE | Market-implied inflation regime |
| DTWEXBGS | Broad US dollar |
| DCOILWTICO | Oil shock and Energy-sector exposure |
| NFCI | Broad financial conditions, including credit stress |
| DFF | Policy-rate regime |

## Snapshot layout

```text
data/raw/
  yahoo_finance/<snapshot_id>/<ticker>.json
  fred/<snapshot_id>/<series_id>.csv
  manifests/<snapshot_id>.json
```

`snapshot_id` is the UTC pull start time in `YYYYMMDDTHHMMSSZ` format. The
manifest records:

- source and dataset identifier;
- exact request URL and requested date range;
- pull start and completion timestamps in UTC;
- response content type, ETag, and Last-Modified when supplied;
- byte count and SHA-256 digest;
- relative raw path;
- declared caveats and license/access note.

The pull script refuses to reuse an existing snapshot ID. A retry creates a new
snapshot, so the raw layer is append-only.

## Timestamp convention

Raw timestamps remain exactly as supplied. The processed price table includes
the vendor epoch converted to UTC and a New York trading date. The model's
information set is defined at the US equity close. FRED series are shifted by a
configured publication-delay assumption: one trading day for daily rates,
breakeven inflation, the dollar, and fed funds; three for the Friday NFCI value
released the following Wednesday; and five for delayed WTI spot observations.
These are conservative prototype rules, not substitutes for release timestamps.

No weekend/holiday rows are invented. Macro values are carried forward only
onto an observed SPY trading calendar, then lagged.

## Licensing and redistribution

The project uses the data only for course research. Yahoo Finance data has
educational/personal-use constraints and comes without an official supported
API contract. The committed FRED selection avoids ICE BofA and CBOE series whose
copyright terms make raw redistribution less appropriate; it uses
government/Federal Reserve series and records citation requirements. No
credentials or paid/licensed raw data may be committed.

If the group later adds Bloomberg, WRDS, or other licensed data, only code and
permitted aggregates belong in Git unless redistribution is explicitly allowed.

## Day 2 point-in-time upgrade

The highest-value upgrade is an ALFRED/FRED vintage pull using a team member's
own `FRED_API_KEY`, plus a release-aware as-of join. The no-key latest-vintage
snapshot remains preserved as the Day 1 record and is never overwritten.
