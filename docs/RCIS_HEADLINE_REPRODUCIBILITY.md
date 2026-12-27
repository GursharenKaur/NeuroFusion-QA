# RCIS final numerical evidence ledger (Priority 1.11)

## Scope and preservation

The 21 December 2026 frozen implementation remains the reference. This
reporting-only addition neither modifies nor replaces any original artifact
or evaluated detector. It requires an unchanged frozen source/config/script
inventory, a clean committed revision, and a new Git-ignored output
directory. No new model training, datasets, corruption-generation campaign,
external validator invocation or E6 benchmark timing run is performed.

The verifier reconstructs headline quantities from the saved artifacts in
a new directory. It fails closed on disagreements instead of forcing a
previously reported result to match. Each stage has its own verification
status; a failed stage and any available replay/log remain visible.

## Verification stages

- Original and same-canonicalization relational comparators: matched
  hash-bound truth and audits; compare the per-configuration frozen proposed
  results across both comparators, then reconstruct changes by corruption
  family. Compare the enhanced replay to its saved report.
- Status reporter: replay the 353 saved audit reports; compare the original
  status recount and the separate stratified reporter at job and invariant
  level. Use emitted finding groups, excluding not-applicable groups in
  the fraction denominator, not number of people or all possible checks.
- Stratified reporter: replay actual direct, inserted and removed record
  occurrences against the pristine fixture; recompute the frozen evaluator
  scores and compare saved results. Re-run the original evaluator for each
  benchmark for its native overall, grouped, localization and uncertainty
  metrics. A1 and A3 raw-arm verification is also performed by the
  stratified reporter. A1's original independently supplied assertions,
  evidence masks, controlled relationship correctness, and registry
  applicability remain separate. A3's reference-withheld scores use
  the complete-reference oracle without claiming the reference is known
  to the withheld auditor.
- A2: independently reconstruct the derivative-edge census from all 353
  original candidates with bound input hashes. Replay the 24 saved
  synthetic probes' scoped outcomes from raw full/one-hop findings and
  their predeclared truth. Verify the pinned intervention source and compare
  the summary. The original configurations lack declared derivative
  chains, so they do not estimate the effect of transitive traversal.
- Policy sensitivity: reproduce frozen I1 findings and compare the
  separately configured label-preserving projection. Policy-dependent
  differences do not establish biological identity or accuracy.
- E4/real EEG workflow: reparse and cross-check the saved external tool
  outputs and the actual workflow artifacts; unsupported scenarios remain
  not applicable. Re-read the four version-bound embedded EEG arrays to
  verify the recorded sample counts without a new model. The runtime report
  rechecks recorded timing scopes, including the stopped million-row
  target. Do not present the new recount duration as an experimental runtime.
- Historical V1: replay the original and reproduction 600-configuration
  archives again using the dedicated legacy reconciliation and compare
  against the saved report. Do not pool V1 denominators with V2.

## Execute after committing (PowerShell)

```powershell
python -m unittest discover -s tests -p test_headline_results_rcis_v2.py -v
python -m pytest -q

python scripts/verify_headline_results_rcis_v2.py `
    --outputs-root outputs `
    --output-root outputs/rcis_final_evidence_v2
```

The default paths match the previously executed formal reports. Do not
rename or move these linked original output trees merely to make this
command work. The separate legacy stage alone previously took about two
minutes on the study machine. The verifier also rereads E6 input/outputs
and EEG signals, and repeats the existing formal recounters, so allow
several minutes. It writes checkpoint-style `ledger.json` after each stage.
A failure produces `requires_review` with the failed stage and reason;
do not overwrite the partial evidence directory. Fix an actual problem
or explain a discrepancy, never an observation. Rerun into a new sibling
directory after any repair.

Only explicitly identified reporting metadata (new recount elapsed
duration and reporting Git revision) is excluded from report equality.
Original measurement values, scores, input digests, group counts, and
artifact evidence are not excluded. The runtime recount reads the original
stratified/complementary reports after the current verifier has replayed
them, preserving their historical SHA-256 bindings.

The `previous_headline_checks` section compares previously reported numbers
with reconstructed values; they are assertions to check, not values
used to calculate the raw results. A mismatch sets `requires_review` and
preserves both numbers. The `claims` and `frozen_evaluations` sections
provide source-qualified figures and more detailed statistics for writing.
Use the accompanying per-stage reports and raw-artifact bindings for
tables and reproducibility. The completed ledger is not a claim that every
sentence in the manuscript has been checked: the exact final LaTeX source,
references, table entries, page count and submission rules require a separate
Priority 2 review.

Do not call the 600 reproduced V1 configurations new independent tests,
do not treat repeated A1 pair occurrences as unique pairs, and do not
compare relational alert coverage with confirmed biological mismatch.
The review is author-led AI-assisted dataset-record correspondence, not
independently verified biological identity. The EEG case is real-artifact
QC, not a previously trained model or historical prediction workflow.
