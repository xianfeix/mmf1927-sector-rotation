# Course requirements translated into repository checks

Source material reviewed:

- `MMF1927H - Workshop in Mathematical Finance.pdf`
- `Day1_Data_Sourcing.pdf`
- `Day5_Group_Presentations.pdf`

The PDFs stay local and are excluded from Git. This document is a working
summary, not a replacement for the official material.

## Whole-team requirements

- Form a group of up to four students.
- Build the complete pipeline: source, clean, feature/model, and
  predict/portfolio/evaluate.
- Use free, public data unless an optional institutional source is available.
- Submit a reproducible repository, written summary, presentation, and complete
  author list.
- Maintain regular Git commits across all five sessions.
- Have every member commit their own contribution, with at least one meaningful
  commit per member per session night.
- Keep raw-layer commits separate from cleaning and feature commits.
- Do not rewrite the incremental history with force pushes.
- Present for 12 minutes plus 3 minutes of Q&A and defend the decisions behind
  the results.

## Individual requirements

- Participate in class and in group work.
- Make attributable Git contributions under a personal name and email.
- Be able to explain the part of the pipeline contributed.
- On Day 5, provide one specific strength and one substantive question for each
  other group's peer critique.
- Help defend assumptions, leakage controls, robustness, and limitations in
  Q&A.

## Grading map

| Component | Weight | Evidence to preserve |
| --- | ---: | --- |
| Participation | 15% | In-class work and Day 5 peer critiques |
| Technical rigor and completeness | 25% | End-to-end code, raw provenance, tests, reproducibility |
| Modeling decisions and justification | 20% | Decision log, baselines, CV design, ablations |
| Results and interpretation | 15% | OOS metrics, uncertainty, limitations |
| Presentation and defense | 15% | Clear 12-minute narrative plus Q&A |
| Creativity | 10% | Defensible extension beyond the base option |

## Day 1 definition of done

- A real raw dataset for the chosen project, not synthetic placeholders.
- Raw vendor responses stored immutably.
- Source, endpoint/query, pull timestamp, and vendor as-of information logged.
- Point-in-time, revision, look-ahead, survivorship, calendar, and licensing
  gaps identified even when they cannot yet be fixed.
- A pinned environment.
- A first substantive raw-data commit.

## Implications for Option 2

- The 11-sector cross-section is small, so per-date IC is noisy.
- Do not force large-\(N\) techniques such as sector neutralization onto an
  11-instrument universe.
- Supplement cross-sectional ranks with time-series hit rate and portfolio
  performance.
- XLC and XLRE have shorter histories than the original sector funds; use a
  transparent dynamic universe or shorten the sample rather than silently
  filling pre-inception data.
- Latest FRED values can include historical revisions. A no-key Day 1 pull must
  disclose that limitation; ALFRED vintages are a later enhancement.
