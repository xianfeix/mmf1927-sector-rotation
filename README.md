# MMF1927 Sector Rotation

Reproducible research pipeline for a macro-regime-aware extension of **Option 2:
Sector ETF Rotation** in MMF1927H, Workshop in Mathematical Finance.

Private course repository: <https://github.com/xianfeix/mmf1927-sector-rotation>

## Research question

Can market-observable macro and financial-condition signals improve 21-trading-day
relative-return forecasts across the 11 Select Sector SPDR ETFs beyond a
price-momentum baseline?

The first candidate model will rank sectors using:

- 1-, 3-, and 6-month sector momentum and realized volatility;
- the Treasury curve, inflation expectations, US dollar, oil, broad financial
  conditions, and market-derived realized volatility;
- interactions between sector characteristics and macro regimes.

This is deliberately a small-\(N\) problem. Cross-sectional rank metrics will be
reported, but time-series hit rate, out-of-sample spread returns, turnover,
Sharpe ratio, and drawdown will carry more weight than daily IC alone.

See [docs/PROJECT_CHARTER.md](docs/PROJECT_CHARTER.md) for the hypotheses and
evaluation plan.

## Day 1 status

- [x] Universe and research question defined.
- [x] Immutable, date-stamped raw-layer design.
- [x] Provenance and known-bias documentation.
- [x] Reproducible Python environment and tests.
- [x] Initial raw snapshot pulled and validated.
- [x] Alpha research panel built from that snapshot.
- [x] Private GitHub repository created; protection plan limitation documented.

## Day 2 status

- [x] ALFRED initial-release composite snapshot pulled and validated.
- [x] Dated security master and permanent instrument identifiers added.
- [x] Corporate actions reconciled without overwriting raw prices.
- [x] Causal macro as-of joins and maximum-staleness rules implemented.
- [x] Next-open primary target and cross-sectional outlier treatment fixed.
- [x] Parquet, schema, quality, and derived-lineage outputs implemented.
- [x] Real analysis-ready panel built from the committed ALFRED snapshot.

The accepted build uses composite snapshot `20260728T231348Z` and producing
commit `3c132ad`. It contains 55,834 ETF-date rows and 127 columns, with 20,324
feature-ready rows and 20,095 training-ready rows. See
[docs/DAY2_DATA_QUALITY.md](docs/DAY2_DATA_QUALITY.md) for the quality results
and limitations.

## Day 3 status

Feature construction is complete; model fitting is not yet started.

- [x] Registry-driven feature layer added without modifying the cleaning layer.
- [x] Twenty features kept, each tagged internal/external and mapped to a
      statistical, fundamental, or macroeconomic risk-model bucket.
- [x] Paper-derived feature reproduced from Frazzini and Pedersen (2014), with
      its one deviation stated.
- [x] Two candidates rejected with written reasons, forming the feature-search
      log.
- [x] Feature-level cleaning applied and its effect measured.
- [x] Look-ahead guards enforced by tests, including a full recompute on a
      truncated panel.
- [x] Per-family readiness flags so price-only models are not capped by the
      shortest macro history.
- [ ] Multicollinearity diagnostic, penalized regression, gradient boosting, and
      the first IC and hit-rate read.

The accepted feature matrix has 55,834 rows and 120 columns. The price-only
feature families give 52,625 trainable rows from 2005-02-01; including the macro
families reduces that to 10,439 rows from 2019-08-13, because ALFRED has no
initial-release history for DTWEXBGS before February 2019. See
[docs/DAY3_FEATURES.md](docs/DAY3_FEATURES.md) for the generated feature table
and [docs/DAY3_FEATURE_QUALITY.md](docs/DAY3_FEATURE_QUALITY.md) for coverage,
measured cleaning effects, limitations, and open work.

## Repository map

```text
config/                  Research universe, source, and feature configuration
data/raw/                Immutable vendor responses and pull manifests (committed)
data/derived/            Committed lineage manifests for rebuilt artifacts
data/processed/          Rebuildable analysis and feature panels (not committed)
docs/                    Charter, provenance, decisions, and team workflow
notebooks/               Exploration only; production logic belongs in src/
reports/                 Final report assets and figures
scripts/                 Thin command-line entry points
src/sector_rotation/     Ingestion, validation, panel, and feature code
tests/                   Unit tests using synthetic fixtures only
```

The course PDFs are intentionally not committed or redistributed.

## Reproduce the environment

Python 3.12 is the supported version.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

### macOS/Linux

```bash
python3.12 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements.lock
./.venv/bin/python -m pip install --no-deps -e .
```

If `requirements.lock` is not present during the initial scaffold, install
`requirements-dev.txt`; the lock is generated from the verified Day 1
environment before the first project commit.

## Run the source pipelines

```powershell
.\.venv\Scripts\python.exe scripts\pull_data.py
.\.venv\Scripts\python.exe scripts\validate_raw.py
```

The first command creates the preserved Day 1 latest-vintage snapshot. Day 2
uses a personal FRED API key to add ALFRED initial-release observations without
repulling Yahoo prices:

```powershell
Copy-Item .env.example .env
# Add FRED_API_KEY to .env; never commit that file.
.\.venv\Scripts\python.exe scripts\pull_alfred.py `
  --base-snapshot-id 20260727T233758Z
.\.venv\Scripts\python.exe scripts\validate_raw.py `
  --snapshot-id 20260728T231348Z
```

Each pull creates a new UTC-stamped snapshot. Existing raw files are never
overwritten.

## Build the Day 2 panel

```powershell
.\.venv\Scripts\python.exe scripts\build_alpha_panel.py
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest
```

To rebuild from a specific ALFRED composite snapshot, pass its ID:

```powershell
.\.venv\Scripts\python.exe scripts\build_alpha_panel.py `
  --snapshot-id 20260728T231348Z
```

The Zstandard-compressed Parquet panel, schema, and quality report are written
to `data/processed/` and ignored by Git. A lightweight derived manifest is
committed under `data/derived/manifests/`; it records the producing Git commit,
input hashes, parameters, environment, and output hash.

Note that `config/project.toml` sets `end_date = "today"`, so `validate_raw.py`
fails one day after a pull because ALFRED chunk coverage no longer spans the
project window. Pin `end_date` to the snapshot date to rebuild an older accepted
snapshot through the scripts.

## Build the Day 3 feature matrix

```powershell
.\.venv\Scripts\python.exe scripts\build_features.py `
  --snapshot-id 20260728T231348Z
```

Features are declared in [config/features.toml](config/features.toml), which is
the single source of truth for construction, rationale, risk-model bucket,
cleaning rule, and citations. The build regenerates
[docs/DAY3_FEATURES.md](docs/DAY3_FEATURES.md) from that registry, so edit the
registry rather than the generated table. Alongside the feature-matrix Parquet it
writes a schema, a coverage report, and a derived lineage manifest, using the same
conventions as the Day 2 panel.

## Collaboration rules

Every member must configure their own Git identity and make at least one
meaningful commit on each session night. Use short-lived branches and pull
requests, keep raw-data commits separate from cleaning/modeling commits, never
force-push shared branches, and record research decisions as they are made.

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/GITHUB_SETUP.md](docs/GITHUB_SETUP.md).

## Data-use note

Yahoo Finance data is accessed for educational research through a public,
unofficial chart endpoint and is subject to Yahoo's terms. The Day 1 FRED files
are latest-vintage prototypes; the Day 2 analysis panel uses ALFRED
initial-release observations. Do not use this repository or its outputs as
investment advice.
