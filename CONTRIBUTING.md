# Contributing

The Git history is part of the course evidence. It should show an incremental
pipeline built by the whole group, not a final-day upload.

## One-time setup

Configure your own identity. Never share one Git account or reuse another group
member's name.

```bash
git config user.name "Your Name"
git config user.email "your-address@example.com"
git config commit.template .gitmessage
```

Create the pinned environment using the commands in `README.md`, then verify:

```bash
python -m pytest
python scripts/validate_raw.py
```

## Branches and pull requests

Use short-lived branches named for the pipeline stage and owner:

- `data/<name>-<task>`
- `clean/<name>-<task>`
- `model/<name>-<task>`
- `eval/<name>-<task>`
- `docs/<name>-<task>`

Open a pull request into `main`. A teammate should review it whenever timing
allows. Do not force-push `main` or rewrite shared history.

## Commit cadence

Each member makes at least one substantive commit per session night. More
commits are welcome when they represent separate ideas.

| Session | Expected evidence |
| --- | --- |
| Day 1 - Source | Raw pull, provenance, validation |
| Day 2 - Clean | Point-in-time alignment and data-quality decisions |
| Day 3 - Feature/Model | Feature or model experiment with rationale |
| Day 4 - Evaluate | Backtest, costs, metrics, or robustness check |
| Day 5 - Present | Report, slides, documentation, or final QA |

Good messages explain what and why:

```text
data: cache Day 1 ETF and FRED responses
clean: lag macro observations to prevent same-day leakage
model: add momentum-only baseline for regime comparison
eval: include turnover-adjusted long-short results
```

Avoid messages such as `update`, `fixes`, or `final`.

## Data rules

1. Never edit or overwrite a file in `data/raw/`.
2. Re-pulls create a new timestamped snapshot.
3. Commit the pull manifest with the raw response.
4. Keep source pulls separate from cleaning or feature commits.
5. Do not commit credentials, API keys, licensed data, or personal data.
6. Generated files in `data/processed/` are reproducible and stay untracked.

## Code rules

- Put reusable logic in `src/sector_rotation/`, not notebooks.
- Add or update tests for parsing, alignment, and leakage-sensitive changes.
- Run `python -m pytest` and `python -m ruff check .` before requesting review.
- Record material research choices in `docs/DECISIONS.md`.
