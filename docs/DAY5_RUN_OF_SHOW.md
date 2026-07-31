# Day 5 four-member run of show

## Twelve-minute presentation

| Time | Speaker | Slides | Required narrative |
| ---: | --- | --- | --- |
| 0:00-3:00 | Member 1 | 1-3 | Research question and team; point-in-time sources and universe; target convention, cleaning, and usable sample |
| 3:00-6:00 | Member 2 | 4-5 | Feature thesis and risk buckets; paper-derived 12-minus-1 momentum; causal macro interactions and screening |
| 6:00-9:00 | Member 3 | 6-7 | Model ladder; nested purged walk-forward validation; OOS IC comparison and model interpretation |
| 9:00-12:00 | Member 4 | 8-10 | Portfolio and costs; holdout performance and robustness; direct answer, limitations, and next test |

## Transition lines

- Member 1 to Member 2: "With a causal analysis panel established, the next
  question is what information can plausibly rank sectors."
- Member 2 to Member 3: "Those features define the information set; the next
  step is testing whether any model extracts stable out-of-sample value."
- Member 3 to Member 4: "Prediction quality matters only if it survives
  portfolio construction, turnover, and costs."

## Speaker anchors

### Member 1

- Opening: "We test whether observable macro regimes improve one-month sector
  rotation beyond price information alone."
- Main claim: All features are known by the signal close and entry occurs at the
  next open.
- Limitation: The fair macro comparison begins in March 2019, leaving limited
  independent regimes.

### Member 2

- Opening: "Our feature design separates internal price characteristics from
  external macro conditions."
- Main claim: Macro variables can change sector rankings only through
  sector-specific interactions.
- Limitation: Public macro releases are conservative initial-vintage snapshots,
  not a full real-time vintage replay.

### Member 3

- Opening: "We selected models only inside expanding training windows and kept
  the 2025-2026 holdout untouched."
- Main claim: Macro's small average development IC advantage is not stable
  across folds.
- Limitation: Confidence intervals remain wide because the independent unit is
  time, not the 11 overlapping cross-sectional rows.

### Member 4

- Opening: "The economic test is a non-overlapping, market-neutral top-three
  versus bottom-three portfolio after trading costs."
- Main claim: Price-only Elastic Net beats macro Elastic Net on both holdout IC
  and net Sharpe, so the macro hypothesis is rejected.
- Limitation: Residual structure remains and needs a newly preregistered test,
  not a post-hoc strategy.

## Three-minute Q&A

Member 4 moderates. The domain owner answers first in no more than 30 seconds;
one backup may add a missing technical point.

| Topic | Owner | Backup |
| --- | --- | --- |
| Data and cleaning | Member 1 | Member 3 for leakage implications |
| Features | Member 2 | Member 3 for model interaction |
| Modeling and CV | Member 3 | Member 2 for feature rationale |
| Portfolio and results | Member 4 | Member 3 for prediction-to-portfolio linkage |

Every member prepares a concise answer to:

1. Why this design over the main alternative?
2. How was leakage prevented?
3. What does the headline result mean economically?
4. Which robustness test mattered most?
5. What breaks if a key assumption is wrong?
6. What would change with one additional week?

## Rehearsal and submission controls

- Rehearsal 1 targets 13:00 and identifies specific cuts.
- Final rehearsal must finish between 11:30 and 12:00 without rushing.
- Each member memorizes the opening sentence, transition, main claim, and one
  limitation.
- Member 4 controls the laptop; Member 1 holds the backup PDF and result tables.
- Use the static PDF and saved figures; do not depend on a live demo.
- Replace all four placeholders with course-registration names on every
  deliverable.
- Submit the presentation, repository URL, written report, and author list.
- Peer critique ownership: Member 1 data rigor, Member 2 features, Member 3
  validation, and Member 4 results/presentation.
