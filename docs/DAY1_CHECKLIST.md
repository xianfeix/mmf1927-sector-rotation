# Day 1 checklist

## Course deliverable

- [x] Concrete project and universe chosen.
- [x] Sample period and regimes justified.
- [x] Free/public sources selected.
- [x] Raw-layer immutability designed.
- [x] Provenance schema implemented.
- [x] Point-in-time and survivorship gaps documented.
- [x] Python dependencies pinned.
- [x] Real ETF and macro responses pulled.
- [x] Raw responses validated.
- [x] Raw-data commit created with descriptive message.
- [x] Private remote created; teammates can be invited when selected.

## Pull verification

After the pull, record:

- snapshot ID;
- file and byte counts;
- per-ticker first/last dates and row counts;
- per-series first/last non-null dates;
- SHA-256 verification result;
- failed or retried requests;
- known missing histories (especially XLRE and XLC).

## Handoff to Day 2

- Preserve raw exactly.
- Parse to a long ETF-date table.
- Keep raw and adjusted close separately.
- Align to the SPY trading calendar.
- Lag macro data to an explicit availability convention.
- Do not fill pre-inception ETF history.
- Add ALFRED vintages or keep the revision limitation prominent.
- Decide whether the main analysis uses the dynamic universe or post-2018 common
  sample; run the other as a robustness check.
