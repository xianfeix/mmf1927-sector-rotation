# Day 2 checklist

## Course deliverable

- [x] Raw Day 1 files remain immutable.
- [x] ALFRED initial-release source and composite-manifest support implemented.
- [ ] Real ALFRED composite snapshot pulled, validated, and committed.
- [x] Point-in-time security master drives universe membership.
- [x] Raw price, adjustment factor, adjusted price, splits, and dividends remain separate.
- [x] Missingness rules are causal and have maximum carry lengths.
- [x] Per-date outlier treatment preserves original values.
- [x] Minimum-history and model-readiness rules are explicit.
- [x] Primary target uses next-session execution.
- [x] Parquet schema, quality report, and lineage manifest are generated.
- [ ] Final full-data build passes every acceptance invariant.
- [ ] Data-quality memo and derived manifest record the final snapshot and code commit.
- [ ] Day 2 commits pushed and GitHub Actions passing.

## Acceptance invariants

- Exactly one row per `(date, instrument_id)`.
- No row appears before its official listing date.
- No macro value is used before its conservative availability date.
- No stale macro value or invalid price is marked feature-ready.
- Raw OHLC is never overwritten by adjusted data.
- The two known Yahoo placeholder rows remain missing and un-imputed.
- Cross-sectional membership progresses from 9 to 10 to 11 funds.
- Label columns are enumerated as forbidden model inputs.
