# MMF1927 Sector Rotation

Reproducible research pipeline for a macro-regime-aware extension of **Option 2:
Sector ETF Rotation** in MMF1927H, Workshop in Mathematical Finance.

Private course repository: <https://github.com/xianfeix/mmf1927-sector-rotation>

## Research question

Can market-observable macro and financial-condition signals improve 21-trading-day
relative-return forecasts across the 11 Select Sector SPDR ETFs beyond a
price-momentum baseline?

The completed model comparison ranks sectors using:

- 1-, 3-, and 6-month sector momentum and realized volatility;
- the Treasury curve, inflation expectations, US dollar, oil, broad financial
  conditions, and market-derived realized volatility;
- interactions between sector characteristics and macro regimes.

This is deliberately a small-\(N\) problem. Cross-sectional rank metrics will be
reported, but time-series hit rate, out-of-sample spread returns, turnover,
Sharpe ratio, and drawdown will carry more weight than daily IC alone.

See [docs/PROJECT_CHARTER.md](docs/PROJECT_CHARTER.md) for the hypotheses and
evaluation plan.

## Headline result

The macro extension is **not supported** under the preregistered decision rule.
Macro-aware models beat the selected price-only model in only 2 of 4
development folds. On the untouched 2025-2026 holdout, price-only Elastic Net
also beats macro Elastic Net on rank IC (0.128 versus 0.066) and 5-bp net
portfolio Sharpe (0.959 versus 0.063). The macro portfolio remains slightly
positive after costs, but that is not enough to claim incremental value.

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

## Day 3 and Day 4 status

- [x] Feature dictionary, 12-minus-1 momentum, macro interactions, and causal
  readiness rules implemented.
- [x] Six-month momentum, price-only Elastic Net, macro Elastic Net, and
  LightGBM compared on the same information set.
- [x] Date-grouped expanding folds, 21-session purge, nested tuning, and an
  untouched 2025-2026 holdout implemented.
- [x] Non-overlapping 21-session top-three/bottom-three portfolio with 2/5/10
  bps costs, turnover, drawdown, and realized-beta checks implemented.
- [x] Out-of-sample residual tests, coefficient stability, permutation
  importance, figures, hashes, and append-only experiment audit implemented.
- [x] Ten-slide Day 5 deck and four-member run of show prepared.

See [docs/DAY3_DAY4_COMPLETION.md](docs/DAY3_DAY4_COMPLETION.md) for the
acceptance evidence and [docs/DAY5_RUN_OF_SHOW.md](docs/DAY5_RUN_OF_SHOW.md)
for the presentation handoff.

## Repository map

```text
config/                  Research universe and source configuration
data/raw/                Immutable vendor responses and pull manifests (committed)
data/derived/            Committed lineage manifests for rebuilt artifacts
data/processed/          Rebuildable analysis panels (not committed)
docs/                    Charter, provenance, decisions, and team workflow
notebooks/               Exploration only; production logic belongs in src/
reports/                 Final report assets and figures
scripts/                 Thin command-line entry points
src/sector_rotation/     Ingestion, validation, and panel-building code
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

## Run the complete Day 3 and Day 4 research build

```powershell
.\.venv\Scripts\python.exe scripts\run_research.py `
  --panel data\processed\analysis_panel_20260728T231348Z_3c132ad1f29e.parquet `
  --manifest data\raw\manifests\20260728T231348Z.json
```

This one command writes:

- the feature manifest, screening audit, fold manifest, selected parameters,
  and append-only experiment log under `reports/results/`;
- fold-level OOS predictions, residuals, and daily portfolio paths under
  `data/processed/`;
- signal, portfolio, cost, residual, and hypothesis-decision tables under
  `reports/results/`;
- presentation-ready figures under `reports/figures/`; and
- a run manifest containing the input snapshot, Git commit, complete modeling
  and backtest configuration, and output SHA-256 hashes.

Figures alone can be regenerated without refitting:

```powershell
.\.venv\Scripts\python.exe scripts\render_research_figures.py `
  --panel data\processed\analysis_panel_20260728T231348Z_3c132ad1f29e.parquet
```

## Final deliverables

- [Written report](reports/final/MMF1927_Sector_Rotation_Report.docx) and
  [static report PDF](reports/final/MMF1927_Sector_Rotation_Report.pdf)
- [Ten-slide Day 5 deck](reports/final/MMF1927_Sector_Rotation_Day5.pptx) and
  [static presentation PDF](reports/final/MMF1927_Sector_Rotation_Day5.pdf)
- [Four-member speaking and Q&A handoff](docs/DAY5_RUN_OF_SHOW.md)

Replace the Member 1–4 placeholders with the four course-registration names
before submission. The presentation has four equal three-minute speaking
blocks and source-tagged speaker notes.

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
