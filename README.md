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

The last three boxes are updated after a successful source pull and GitHub
authentication.

## Repository map

```text
config/                  Research universe and source configuration
data/raw/                Immutable vendor responses and pull manifests (committed)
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

## Run the Day 1 pipeline

```powershell
.\.venv\Scripts\python.exe scripts\pull_data.py
.\.venv\Scripts\python.exe scripts\validate_raw.py
.\.venv\Scripts\python.exe scripts\build_alpha_panel.py
.\.venv\Scripts\python.exe -m pytest
```

Each pull creates a new UTC-stamped snapshot. Existing raw files are never
overwritten. To rebuild from a specific pull, pass its ID:

```powershell
.\.venv\Scripts\python.exe scripts\build_alpha_panel.py --snapshot-id 20260727T220000Z
```

Generated panels are written to `data/processed/`. They can always be rebuilt
from a committed raw snapshot and are therefore ignored by Git.

## Collaboration rules

Every member must configure their own Git identity and make at least one
meaningful commit on each session night. Use short-lived branches and pull
requests, keep raw-data commits separate from cleaning/modeling commits, never
force-push shared branches, and record research decisions as they are made.

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and
[docs/GITHUB_SETUP.md](docs/GITHUB_SETUP.md).

## Data-use note

Yahoo Finance data is accessed for educational research through a public,
unofficial chart endpoint and is subject to Yahoo's terms. FRED data is public,
but this no-key prototype downloads the latest revised vintage. Do not use this
repository or its outputs as investment advice.
