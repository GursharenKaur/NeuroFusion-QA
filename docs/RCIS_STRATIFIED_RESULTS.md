# Priority 1.8 — Stratified experimental reporting

## Scope and provenance

This reporting-only addition reads the four completed formal benchmark
bundles and original execution indexes (E2 100, E3A 120, E3B 100, E5 33), plus
the matched enhanced conventional baseline indexes for E2/E3A/E3B. It
also re-reports the review-based A1 experiment by requested severity and
evidence availability, and binds each of the existing 173 A3 I6 paired-arm
comparisons to the original configuration and its actual edits. These
different experiments have different units; do not combine them into one
sample size or headline accuracy. The A2 synthetic traversal probes use
topology depth and scenario rather than a percentage corruption severity.
E4 real-file and real EEG workflow controls are case-based, have no
randomized severity grid, and retain their separate verified complementary
coverage report. E6 and the reproduced V1 600-configuration benchmark remain
separate experiments.

No previously evaluated source/policy/truth/output is changed. Formal
recount requires a clean committed revision descending from the frozen
implementation at 35cd181b01c4ba536cc9df528d69a0a7d5ea55ee.
The existing frozen evaluator is reused; no new oracle or relabeling.
Every scheduled configuration appears, with failures recorded. A failed
global input/index binding aborts instead of silently narrowing the cohort.

## Distinct measurement units

1. **Configuration**: one scheduled job, not one participant or acquisition.
2. **Generator-target unit**: the original unit selected for mutation.
   C1/C2 target participant records; C3 targets an acquisition or derivative
   (even if it changes more than one physical table row); C4 targets pairing
   rows; C5 held-out membership rows; C6 selected population or contribution
   membership rows. The saved actual count is checked against target IDs and
   the actual fraction against the eligible denominator. For C6 numeric
   denominator offset/window-count controls the generator count is the
   *absolute numerical denominator error*, verified against before/after
   metric-summary values, **not** a record count. Special nominal severity
   null does not become zero. E5 fixed combinations have no common severity
   denominator; clean controls have no affected target records.
3. **Directly affected record occurrence**: net modified original row,
   surviving inserted row, or deleted original row across all involved
   tables including the contribution ledger. Replay exact saved mutations in
   order from pristine artifacts (E3A/E3B) or frozen synthetic construction
   (E2/E5), check retained independent reference selection for synthetic cases,
   and require exact equality with all saved candidate table rows. Duplicate
   rows retain distinct physical occurrences; repeated field edits to a
   single occurrence count once. A deleted row is never attributed to a
   shifted final row index. Also report distinct touched rows and mutation
   operations separately. The same participant/row may recur in multiple
   configurations; summed occurrences are not unique people.
4. **Candidate changed/inserted row localization**: intersection of surviving
   direct edit coordinates and observed finding localization coordinates.
   Absent/deleted rows are excluded from this denominator and are assessed
   via the original evaluator's missing-sample/record/rule localization.
   An observed candidate row may receive both confirmed and unverifiable
   findings from different rules. Their counts are not mutually exclusive.
   The enhanced conventional baseline's candidate-row alerts are *alerts*,
   not independently established biological identity violations. Other
   baseline alerts are not automatically false positives.
5. **Oracle localization and emitted finding groups**: original evaluator
   micro TP/FP/FN for record, rule and confirmed finding-set identities;
   dependent/unchanged rows may be legitimate localized violations. Count
   the four statuses directly from reported finding objects, not from the
   number of mutations. Applicable denominator excludes not_applicable.
   Non-emitted passing checks are not enumerated by this report.

For each verified job the report retains the original truth and audit SHA-256
bindings, actual direct edits by table, target-unit semantics, all emitted
status counts, and original localization scores. Enhanced baseline indexes
are checked against the exact frozen original formal generation/execution
population. C4 withheld-evidence alert results are separate from known
confirmed-positive faults; they are not interpreted as missed confirmations.
E5 has no matched enhanced comparator evaluated in the prior experiments.
The JSON preserves that as no evaluated comparator, not zero alerts.

## Groups for manuscript tables

- `benchmark_totals`: benchmark-level status, original oracle scores,
  net direct record occurrences, and native severity units broken out.
- `by_dataset_family`: benchmark, configuration dataset label, corruption
  family and evidence condition, without pooling unlike target units.
- `by_severity`: also variant, requested severity, severity kind and native
  target unit. Report the actual count minimum/maximum/sum where defined and
  eligible unit counts, plus actual severity minimum/maximum. Use the
  typed per-job fields for exact per-configuration quantities.
- `A1_reviewed_pairing.by_severity_and_evidence`: grouped by requested
  severity, original/permuted condition and evidence mask. Recounts original
  A1 raw reports using its existing verification code; actual pair-row
  occurrences and correct and incorrect status counts remain separate.
  Levels are repeated assessments over the reviewed cohort, not distinct
  identities. Dataset-level applicability is separately retained.
- `A3_metric_reference.by_severity`: matched full vs withheld I6 scores on
  the same original configurations and direct edits. The saved paired arm
  raw reports are re-evaluated against the original projected oracle, and
  scored comparison/hash/transition consistency is checked. Degraded
  localization relative to full evidence is not evidence that abstention was
  wrong. Do not count these paired arms as extra original benchmark jobs.

Dataset labels group configurations by injection/fixture scope, not every
individual finding's dataset attribution. In particular the E3 combined
inventory can emit contextual findings from either dataset. Report failure
counts, denominators and severity kinds alongside rates.

## Reuse and impact

Run `scripts/report_stratified_results_rcis_v2.py` with each formal bundle
and corresponding jobs_index.json, each enhanced baseline jobs_index.json,
the reviewed pairing execution_index.json, and A3 jobs_index.json. Select a
new output JSON path outside all original artifact roots. The reporter reads
and verifies saved artifacts, constructs synthetic clean tables in memory and
replays saved edits; it executes no mutation or audit against original
artifacts, performs no training, and writes no datasets. No new experiments
or re-evaluation of frozen findings are required for this reporting change.
Numerical changes relative to prior summaries must be investigated, not
silently substituted. A1/A3 are separate evidence interventions, not a larger
denominator for the original experiments.
