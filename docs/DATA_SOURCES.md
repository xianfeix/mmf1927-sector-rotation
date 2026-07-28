# Data sources and provenance policy

## Source inventory

| Source | Raw content | Access | Point-in-time issue | Raw cache |
| --- | --- | --- | --- | --- |
| Yahoo Finance chart endpoint | Daily OHLC, adjusted close, volume, splits, dividends | Public unofficial endpoint; educational/personal-use constraints | Adjusted history can change after corporate actions; no vendor guarantee | Exact JSON response per ticker |
| FRED graph CSV | Treasury yields, breakeven inflation, dollar, oil, NFCI, fed funds | Public no-key CSV | Latest revised vintage; release timing and revisions are not reconstructed | Exact CSV response per series |
| ALFRED initial-release API | First-published values plus observation and real-time dates | Public API with a personal key | Conservative first-release-only history does not incorporate later revisions once known | Exact JSON response per series |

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
  alfred_initial_release/<snapshot_id>/<series_id>.json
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

Schema-v2 manifests are composite snapshots. They reference the immutable Yahoo
responses from the Day 1 parent snapshot and new ALFRED files, so a Day 2 macro
upgrade never silently changes the price history under study.

## Timestamp convention

Raw timestamps remain exactly as supplied. The processed price table includes
the vendor epoch converted to UTC and a New York trading date. The model's
information set is defined at the US equity close.

The Day 1 FRED CSV prototype retains its documented lag assumptions. The Day 2
panel instead uses ALFRED's initial-release `realtime_start` date and makes a
value usable on the first observed SPY session strictly after that date. It
therefore never assumes an unknown same-day release time. A daily series may be
carried for at most five trading sessions; weekly NFCI may be carried for ten.
Older values are flagged stale and set missing. No backward interpolation,
weekend rows, or future observations are introduced.

## Licensing and redistribution

The project uses the data only for course research. Yahoo Finance data has
educational/personal-use constraints and comes without an official supported
API contract. The committed FRED selection avoids ICE BofA and CBOE series whose
copyright terms make raw redistribution less appropriate; it uses
government/Federal Reserve series and records citation requirements. No
credentials or paid/licensed raw data may be committed.

If the group later adds Bloomberg, WRDS, or other licensed data, only code and
permitted aggregates belong in Git unless redistribution is explicitly allowed.

## Day 2 point-in-time policy

The ALFRED pull uses each team member's own `FRED_API_KEY`; the key is loaded
from an ignored `.env` or the process environment and is removed from stored
URLs and errors. Initial-release-only values are conservative and
point-in-time-safe, but they do not incorporate a later revision after that
revision becomes public. Full vintage replay remains a possible extension, not
a claim made by the current panel.
