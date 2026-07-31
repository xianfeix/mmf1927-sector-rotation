# Data sources and provenance policy

## Source inventory

| Source | Raw content | Access | Point-in-time issue | Raw cache |
| --- | --- | --- | --- | --- |
| Yahoo Finance chart endpoint | Daily OHLC, adjusted close, volume, splits, dividends | Public unofficial endpoint; educational/personal-use constraints | Adjusted history can change after corporate actions; no vendor guarantee | Exact JSON response per ticker |
| FRED graph CSV | Treasury yields, breakeven inflation, dollar, oil, NFCI, fed funds | Public no-key CSV | Latest revised vintage; release timing and revisions are not reconstructed | Exact CSV response per series |
| ALFRED initial-release API | First-published values plus observation and real-time dates | Public API with a personal key | Conservative first-release-only history does not incorporate later revisions once known | Exact JSON response per series |
| Kenneth French Data Library | Daily five-factor returns and the daily momentum factor | Public download, no key | Published with a lag and revised as CRSP updates; no vintage archive exists | Exact zip response per dataset |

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

## Kenneth French Data Library (factor-exposure baseline)

Sector ETFs have no directly observable size, value, profitability, or
investment characteristics: those are constituent-level quantities needing
point-in-time holdings and constituent fundamentals, both rejected on Day 1 as
not freely available. Fama and French's already-constructed factor returns are
the workaround, letting a later step estimate each ETF's rolling *exposure* to
SMB, HML, RMW, and CMA from prices alone.

| Field | Value |
| --- | --- |
| Library page | <https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html> |
| Five-factor file | `ftp/F-F_Research_Data_5_Factors_2x3_daily_CSV.zip` |
| Momentum file | `ftp/F-F_Momentum_Factor_daily_CSV.zip` |
| Retrieved (UTC) | 2026-07-31T03:22:38Z, snapshot `20260731T032238Z` |
| Frequency | Daily |
| Coverage | 1963-07-01 to 2026-05-29 (five factors); momentum starts earlier and is left-joined onto the five-factor calendar |
| Source database | 202605 CRSP, per the file preamble |
| Units as published | Percent |
| Units as stored | Decimal; divided by 100 once, at parse time |
| Missing-value sentinels | `-99.99` and `-999`, per the file preamble. None occur in either file as pulled |
| Licence | "Copyright 2026 Eugene F. Fama and Kenneth R. French". Free public download, no key or account, no stated acknowledgement requirement on the page |

Series retained: `mkt_rf`, `smb`, `hml`, `rmw`, `cma`, `rf`, `mom`. The parsed
frame stays at daily frequency and is never resampled, because step 2 needs
252-session rolling regressions.

### Point-in-time limitation, disclosed

**These files are not point-in-time and cannot be made so.** French publishes
with a lag and revises history as CRSP data is updated, and there is no
ALFRED-style vintage archive. Unlike the macro series in this project, it is
impossible to reconstruct what this file said on any past date. Only the
retrieval timestamp is knowable, and it is recorded in the snapshot manifest.

Two consequences to state when results are reported:

* Any backtest using these factors is using today's revised view of history, so
  a factor exposure estimated for 2008 uses numbers that may not have existed in
  that form in 2008. This is a genuine look-ahead channel that the project's
  ALFRED discipline closes for macro data and cannot close here.
* Re-running the pull on a later date may produce different values for the same
  historical dates. Snapshots are therefore immutable and are compared by
  SHA-256 rather than assumed stable.

**The data ends 2026-05-29**, roughly two months behind the price panel's
2026-07-27. Any strategy built on these factors has to truncate there, or carry
the last available exposure forward with that staleness disclosed.

### Raw layout

```text
data/raw/fama_french/<snapshot_id>/
  F-F_Research_Data_5_Factors_2x3_daily.zip
  F-F_Momentum_Factor_daily.zip
  manifest.json
```

The manifest lives inside the snapshot directory rather than in
`data/raw/manifests/`. That directory is the Yahoo/ALFRED snapshot registry that
`validation.find_manifest` scans, returning the newest entry; an unrelated
manifest there would silently change which snapshot the panel and feature builds
pick up by default.

### Why the raw archive is kept in the repository

The Kenneth French library is freely and publicly downloadable with no
registration and permits research use, so the raw archive is retained for
reproducibility alongside its URL, retrieval timestamp and SHA-256. It is kept
in-repo as the evidence behind a committed result, not republished as a
redistributable dataset — the manifest's own `access_note` is the governing
instruction there: redistribute derived results, not the raw file.

Retention is not a matter of taste. `data/processed/*` is gitignored, so deleting
these two ZIPs would leave no copy of the factor data anywhere in the repository
and make `reports/ff_baseline_report.md` unreproducible without network access —
against a source that revises history and publishes no vintage archive, so a
later re-pull would not reconstruct the same inputs.

| File | SHA-256 |
| --- | --- |
| `F-F_Research_Data_5_Factors_2x3_daily.zip` | `bcf32ecc9e2bb20383784ac98891e42146a0091eec6ec77d3b5bf0d4e981e3f6` |
| `F-F_Momentum_Factor_daily.zip` | `f4237e2e36dffa13fd7823f55376316a94b5ac663af951dd9eaca8ed2c678bcf` |

Both hashes, the request URLs, and the per-file retrieval timestamps are recorded
in `manifest.json` inside the snapshot directory; the table above is a
convenience copy for snapshot `20260731T032238Z`.

## Day 2 point-in-time policy

The ALFRED pull uses each team member's own `FRED_API_KEY`; the key is loaded
from an ignored `.env` or the process environment and is removed from stored
URLs and errors. Initial-release-only values are conservative and
point-in-time-safe, but they do not incorporate a later revision after that
revision becomes public. Full vintage replay remains a possible extension, not
a claim made by the current panel.
