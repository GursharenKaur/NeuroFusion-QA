# E3 analytical corruption benchmark (C4–C6)

## Scope and reference data

This extension preserves the existing six-invariant auditor and uses the version-pinned
real inventory together with locally generated split and metric membership fixtures.
The fixtures are not clinical predictions, EEG window measurements, or proof of true
biological identities. Public raw files and original manifests are not mutated.
The authoritative analysis reference is copied separately from the candidate and is
bound to the hashes in the metric fixture metadata. Pairing evidence and review
records, where supplied, are distinct from hidden evaluation labels.

## Design

- C4 (ds004796 only): cyclic permutation of right acquisition IDs in a homogeneous
  task/direction group with distinct participants, preserving pairing size and
  one-to-many cardinality. Minimum two affected edges to permit a permutation.
  ds004504 is not applicable. Without approved external evidence, the expected
  result is unverifiable, not a confirmed mismatch. When genuine reviewed assertions
  are supplied, target only pairs with approved original endpoint identities and
  execute both evidence-present and evidence-withheld conditions on the same
  mutation. Treat these as matched conditions, not independent configurations.
- C5: copy selected test membership units into the training split of the same fold,
  retaining the original test membership. Participant, acquisition and (ds004504)
  derivative copy variants produce exposure overlap at the applicable levels.
  Candidate parents are not elevated to declared ancestry. Reuse across folds is
  permitted. No unavailable real window/spectrogram manifests are manufactured.
- C6: independently reference the intended population and prediction membership.
  Modify reported denominators, duplicate population memberships, flip inclusion,
  or duplicate prediction memberships. A development-only additional variant passes
  a generated sample-level count off as a participant-level denominator. It is not
  a count of measured EEG windows or clinical predictions. Count-offset severity is
  absolute denominator error divided by the original denominator, whereas other
  severities use affected eligible units. These definitions must not be pooled as
  one common record-level percentage.

The formal main schedule contains 100 underlying configurations: 20 each for five
applicable dataset/family combinations, using 1%, 5%, 10%, 20% and five seeds per
severity. Additional paired C4 evidence-present executions are conditional on
review availability. Record requested and achieved severity, eligible population,
original and changed rows, seeded mutation signatures and deterministic resampling
attempts. Withheld and reviewed executions share a signature deliberately. Any
infeasible or failed design is retained in the job index, not silently discarded.
Development uses 17 separate underlying cases; a formal generation requires the
completed development index so that mutation signatures can be excluded.

## Ground truth and evaluation separation

The mutation generator constructs expected invariant findings from the documented
mutation, reference relations and policy, without calling the auditors. Truth.json
contains original/changed records and expected finding units. The runner provides
only candidate manifests, policies and legitimate reference evidence to the audit
subprocess. It checks file digests before and after auditing; any failed generation
or execution is recorded. Baseline/reference audits are kept separately and confirmed
violations block the corresponding experimental condition pending investigation.
The general evaluator scores confirmed finding sets; the separate pairing evaluator
scores row-level statuses on every pair (targeted and unmodified). Expected
unverifiable findings for the entire I1–I6 system are not claimed exhaustive.
Second-author mutation review is pending; code-generated labels are not equivalent
to independent human review. In particular, an approved dataset-level acquisition
assignment is not independent biological identification of a person.

## Development workflow (PowerShell, from repository root, activated venv)

```powershell
python -m pytest tests/test_analytical_corruptions_v2.py -v
python -m pytest -q
python scripts/generate_analytical_corruptions_v2.py `
    --fixture-dir outputs/manifests_v2/metric_fixture_v2 `
    --metric-reference-dir outputs/manifests_v2/analytical_fixture_v2 `
    --pairing-evidence outputs/reference_evidence_v2/ds004796_pairing_candidates.json `
    --mode development `
    --output-root outputs/e3_analytical_development_bundle
python scripts/run_analytical_corruptions_v2.py `
    --bundle outputs/e3_analytical_development_bundle `
    --output-root outputs/e3_analytical_development_run
python scripts/evaluate_v2_benchmark.py `
    --jobs-index outputs/e3_analytical_development_run/jobs_index.json `
    --output outputs/e3_analytical_development_run/evaluation_summary.json
python scripts/evaluate_pairing_conditions_v2.py `
    --jobs-index outputs/e3_analytical_development_run/jobs_index.json `
    --output outputs/e3_analytical_development_run/pairing_status_summary.json
```

Choose new output directories for repeated executions; preserve failed attempts.
Do not execute the formal holdout until the development findings, oracle, second-author
review status and implementation freeze are recorded. Formal generation additionally
requires `--exclude-development-index` and either authentic `--pairing-review` or
explicit `--withheld-only` (a scoped limitation, not a replacement for reviewed C4).
The formal runner requires a clean, matching Git revision. Do not equate a lack of
confirmed findings on partially verifiable inputs with a clean real-data control.

## Changes and limitations

This addition changes only experimental generation, execution and evaluation code;
it does not modify the existing I1–I6 audit rules. Real derivative parent evidence,
raw content verification, independent participant equivalence and second-author
review may remain unavailable. No claims about baseline-tool coverage or full
real-world validation follow from this development stage.
