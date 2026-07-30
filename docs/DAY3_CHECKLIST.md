# Day 3 checklist

## Course deliverable

- [x] Feature set constructed from the Day 2 analysis-ready panel.
- [x] Every feature tagged internal/external and mapped to a risk-model bucket.
- [x] Feature table documented in the course's table format, generated from the
      registry rather than typed by hand.
- [x] All three risk-model buckets populated.
- [x] Paper-derived feature identified, cited, and its construction reproduced.
- [x] Deviations from the source paper stated explicitly.
- [x] Feature-search log records rejected candidates and the reason for each.
- [x] Feature-level cleaning applied and its effect measured, not assumed.
- [x] Look-ahead guards executed as tests, not asserted in prose.
- [x] Readiness flags published per feature family, not only for the full set.
- [x] Feature matrix, schema, coverage report, and lineage manifest written.
- [x] Unit tests use synthetic fixtures only; `ruff` and `pytest` pass on
      `src`, `scripts`, and `tests`.
- [ ] Feature-engineering commit created with a descriptive message.
- [ ] Multicollinearity and correlated-cluster diagnostic recorded.
- [ ] Penalized regression fitted against the feature set.
- [ ] Gradient-boosting model fitted against the same feature set.
- [ ] First IC and directional hit-rate read recorded end to end.
- [ ] Modeling commit created and GitHub Actions passing.

## Acceptance invariants

- Registry names are unique and none collides with a label column.
- Every rejected candidate carries a written reason.
- At least one kept feature is paper-derived and carries a citation, the section
  reproduced, and any deviation.
- Every rolling window requires a full window; no feature is imputed.
- Recomputing the feature set on a panel truncated at an earlier date reproduces
  every shared row.
- The feature module contains no centred window and no negative shift.
- Percentile ranks are unchanged by winsorization.
- The published model-feature interface has zero overlap with the six label
  columns.

All invariants above passed in the accepted local build.

## Accepted local build

- Composite snapshot: `20260728T231348Z`
- Analysis panel: `analysis_panel_20260728T231348Z_3e20edfcadc8.parquet`,
  SHA-256 `b5c565808ab5...c47ef3`, byte-identical to the Day 2 accepted build
- Feature matrix: `feature_matrix_20260728T231348Z_3e20edfcadc8.parquet`,
  55,834 rows and 120 columns, SHA-256 `c4eff4a9e17d...59f0debe`
- Producing commit: `3e20edfcadc806f0ca786dbd5981ddf95512cf6d`, with
  `git_worktree_clean_at_build: false`
- Derived manifest:
  `data/derived/manifests/20260728T231348Z_3e20edfcadc8_features.json`
- Features: 20 kept, 2 rejected
- Trainable rows: 52,625 from 2005-02-01 for the price-only family; 10,439 from
  2019-08-13 with the macro families included

See `docs/DAY3_FEATURE_QUALITY.md` for coverage, measured cleaning effects, and
limitations.

## Rebuild

```powershell
.\.venv\Scripts\python.exe scripts\build_alpha_panel.py `
  --snapshot-id 20260728T231348Z
.\.venv\Scripts\python.exe scripts\build_features.py `
  --snapshot-id 20260728T231348Z
.\.venv\Scripts\python.exe -m ruff check src scripts tests
.\.venv\Scripts\python.exe -m pytest
```

The build must be re-run from a clean worktree before its hashes are quoted as
final.

## Handoff to Day 4

- Use the per-family readiness flags, not `training_ready_all_features` alone.
  The price-only rungs have five times the sample of the macro-aware rungs.
- Report the feature-family ablation on the common window; report the longer
  price-only window separately rather than comparing across windows.
- The label overlaps for 21 sessions, so any train/validation split needs a
  purge and an embargo of at least 21 sessions. This is the single largest
  leakage risk left in the pipeline.
- Rank IC on nine to eleven members is noisy per date. Report the IC series with
  a t-statistic and by sub-period, alongside directional hit rate and the
  top-three minus bottom-three spread. Deciles are not available at this
  cross-section size.
- Decide and record whether the macro-beta drivers move from one-day to 21-day
  changes before the ablation is interpreted.
- Resolve the three inherited issues listed in the Day 3 memo: the unpinned
  `end_date`, the environment drift from the lock, and the failing lint on the
  Day 2 notebook.
