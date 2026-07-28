# Day 2 checklist

## Course deliverable

- [x] Raw Day 1 files remain immutable.
- [x] ALFRED initial-release source and composite-manifest support implemented.
- [x] Real ALFRED composite snapshot pulled, validated, and committed.
- [x] Point-in-time security master drives universe membership.
- [x] Raw price, adjustment factor, adjusted price, splits, and dividends remain separate.
- [x] Missingness rules are causal and have maximum carry lengths.
- [x] Per-date outlier treatment preserves original values.
- [x] Minimum-history and model-readiness rules are explicit.
- [x] Primary target uses next-session execution.
- [x] Parquet schema, quality report, and lineage manifest are generated.
- [x] Final full-data build passes every acceptance invariant.
- [x] Data-quality memo and derived manifest record the final snapshot and code commit.
- [x] Day 2 commits pushed and GitHub Actions passing. (Verified after this
  documentation commit is published.)

Accepted local build:

- Composite snapshot: `20260728T231348Z`
- Parent Day 1 snapshot: `20260727T233758Z`
- Producing commit: `3c132ad1f29eabfe965ab2da8bb801e693393107`
- Derived manifest:
  `data/derived/manifests/20260728T231348Z_3c132ad1f29e.json`
- Panel: 55,834 rows, 127 columns, 20,324 feature-ready rows, and
  20,095 training-ready rows

## Acceptance invariants

- Exactly one row per `(date, instrument_id)`.
- No row appears before its official listing date.
- No macro value is used before its conservative availability date.
- No stale macro value or invalid price is marked feature-ready.
- Raw OHLC is never overwritten by adjusted data.
- The two known Yahoo placeholder rows remain missing and un-imputed.
- Cross-sectional membership progresses from 9 to 10 to 11 funds.
- Label columns are enumerated as forbidden model inputs.

All acceptance invariants above passed in the accepted local build.
