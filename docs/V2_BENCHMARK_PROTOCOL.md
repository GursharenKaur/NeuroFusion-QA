# IdentityGuard-BIDS V2: evaluation protocol (draft)

This is a proposed protocol, not a record of completed experiments. Preserve the
V1 reproduction separately. Finalize this protocol after source/schema review
and before the formal V2 runs. Record the frozen code commit, policy/schema
digests, generator and evaluator digests, dataset snapshot commits, environment,
and any approved changes. Development fixtures and unit tests are not held-out
benchmark configurations.

## Separation of duties

1. Generate valid reference manifests, independent audit inputs and policies
   from documented sources or explicitly synthetic construction. Retain
   immutable reference hashes and the review disposition.
2. Generate mutations on separate copies. Derive expectations directly from
   the reference relationships, mutation semantics and declared policies:
   **never run the auditor to produce expected findings**, and never discard
   a case because the auditor fails. Label all affected rows/relationships,
   including secondary invariant violations. Independently review a
   representative subset before evaluation. Retain disagreements and changes.
3. Execute the auditor with only the candidate manifests, policy and legitimate
   audit evidence; do not pass truth or expected findings to the auditor.
   For evidence-withheld conditions, remove only the specified audit evidence
   and retain hidden mutation truth. Record actual execution status, artifact
   digests, exceptions, logs and times for every scheduled job. Keep original
   data and reference manifests unchanged.
4. Score full saved audit artifacts against the independent hidden truth with
   the evaluator; no truth-conditioned filtering of predicted findings.
   Keep failures in the denominator of completion. Report performance among
   valid jobs alongside failure counts, not as successful failed executions.
   Retain negative outcomes. If a code defect leads to a change after freeze,
   log the change and version results separately; obtain a fresh held-out set
   where needed. Do not silently replace unfavorable results.

## Draft experiment design

See `config/benchmark_protocol_v2.json`. Parameters below are proposed and
must be validated against the actual manifest contracts.

- **E1:** Reproduce the exact 600 original jobs and retain raw V1 results.
  The legacy score is controlled verification of predefined faults; do not
  silently equate the legacy localization evaluator to this stricter V2
  evaluator. Document the C3 correction, clean-control exclusion and any
  limitations of legacy evaluation.
- **E2:** 5 sizes (8, 16, 32, 64, 128) × 5 profiles × 4 seeds = 100 planned
  synthetic configurations. Profiles together must cover optional modalities,
  repeated acquisitions (including direction/echo/run), separate namespaces
  with identical local labels, legitimate one-to-many relationships,
  processing configurations, windows, independent CV folds, and different
  correct aggregation populations. Verify semantic uniqueness: changing
  seeds or record labels alone is not a substantive graph/policy difference.
  Use independently reviewed reference manifests from both real datasets as
  additional controls. An unmodified snapshot is not proof of cleanliness.
  Record each evidence limitation separately; flag a configuration as an
  established clean control only with appropriate independent reference.
- **E3:** Four target severities (1%, 5%, 10%, 20%) × five seeds for each
  applicable family and dataset, for a planned 220 distinct main conditions
  (120 PEARL-Neuro, 100 Alzheimer EEG). C1 uses combined reference inventories
  and a dataset-specific eligible mutation population. C4 is not applicable
  to the EEG-only dataset. For C4, separately evaluate the corresponding
  evidence-withheld condition; no assumption of confirmed mismatch without
  justified independent evidence. Report actual record/relationship counts
  and fractions after rounding, duplicates/infeasible cases and all failures.
  C3 also considers duplicate content and valid derivative controls where
  evidence supports the distinction. C5 includes shared source and derivative
  overlap; C6 distinguishes population, membership and denominator faults.
  Formatting changes that do not create collisions are controls, not faults.
  No claim of measured raw-file integrity from Git-annex declarations.
- **E4:** Compare official BIDS Validator, CuBIDS, conventional relational
  integrity and V2 on their supported inputs. Distinguish inapplicable or
  unexecuted capabilities from supported misses. Record executable versions
  and actual commands. Snapshot-only file inventories are not complete
  materialized datasets. Do not report full raw-data validator coverage based
  solely on such inventories, and do not equate manifest-only conditions with
  file-level corruptions.
- **E5:** At least 30 distinct previously unused combined-fault configurations
  plus valid/evidence-limited cases. Expect sets of possibly overlapping
  invariant findings, not a single assigned corruption label.
- **E6:** At least five repeat core-audit timings at each practical scale
  (100, 1k, 10k, 100k, optionally 1m records), using CPU, same environment.
  Count actual rows and relationships, log elapsed time and peak process
  memory; separate data construction and file hashing. Retain resource failures.

## Ground-truth contract (version 1.0)

Example below is illustrative only, not a measured audit. It uses a fictional
rule, and must be replaced with actual registered rule IDs and independently
derived locations.

```json
{
  "truth_version": "1.0",
  "experiment_id": "example-only",
  "experiment_group": "E3",
  "dataset": "ds-example",
  "dataset_version": "synthetic",
  "corruption_family": "C1",
  "seed": 503,
  "requested_severity": 0.05,
  "actual_affected_count": 1,
  "eligible_count": 20,
  "actual_severity": 0.05,
  "clean_control": false,
  "families_required": ["I1", "I2", "I3", "I4", "I5", "I6"],
  "unverifiable_expected_complete": true,
  "mutations": [
    {"table": "participants", "record_id": "example-key", "row_index": 3,
     "before": {"dataset_namespace": "example"},
     "after": {"dataset_namespace": ""}}
  ],
  "expected_findings": [
    {"invariant": "I1", "rule_id": "I1.example_rule",
     "table": "participants", "status": "confirmed_violation",
     "record_ids": ["example-key"], "row_indices": [3], "evidence": {}}
  ]
}
```

The generator must also retain source/reference digests, mutation signatures,
dataset version, complete original and modified records/relationships,
review disposition and eligibility definition. For clean controls set
`clean_control: true` only when independently justified and no confirmed
violations are expected. Evidence-withheld faults may have zero *confirmable*
violations without being clean controls. The evaluator treats the metadata
above as descriptive; the generator/review must establish its correctness.

Row indices are zero-based positions in the **candidate table**, in the order
read by the auditor. Preserve duplicates and align each index with its
corresponding record ID. Missing rows use the corresponding missing-unit IDs or
context identifier, not invented row positions. Declare the complete expected
confirmed-finding set, including secondary violations and reviewed pre-existing
confirmed violations if applicable. An empty set is a valid expectation only
within the explicitly reviewed scope. If unverifiable outcomes cannot be
enumerated fully, set `unverifiable_expected_complete: false`; full unknown
set accuracy is then not computed. Truth may include known expected unknowns
even under this incomplete condition.

For groups where the same row can be involved in several distinct failures,
include identity-bearing evidence fields in the expectations:

- I2: relationship, side, endpoint/endpoint_value, left/right when applicable.
- I5: analysis, fold/context, protected identity/equivalence, dataset and
  split pair fields when emitted for that rule.
- I6: population/metric IDs and missing_sample_ids where applicable.
- Other rule-specific grouping is currently represented by rule, status, table
  and aligned location set. Verify this contract against actual rule outputs
  in development cases before freezing. Evidence messages and numerical details
  are not compared by the exact-finding metric.

Optional `negative_units` is a list of independently established negative
localization units, each with exactly `invariant`, `table`, `location_kind`,
`record_id`, and `row_index` (integer for observed rows, otherwise null).
It must not overlap positive or known unverifiable locations. Omit if no
defensible negative universe exists. This is not the set of absent alerts
computed from audit results.

## Job index and invocation

The execution runner must retain a scheduled job index and populate paths and
execution statuses without dropping failures. Paths are relative to the index
(parent directory) unless absolute. Example:

```json
{
  "index_version": "1.0",
  "jobs": [
    {"experiment_id": "example-only",
     "experiment_group": "E3", "dataset": "ds-example",
     "corruption_family": "C1", "execution_status": "completed",
     "truth_path": "truth/example-only.json",
     "audit_path": "audits/example-only.json"}
  ]
}
```

The formal runner should populate `truth_sha256` and `audit_sha256` from the
saved artifact bytes (checked by evaluator when provided), and record
`failure_reason` for failed jobs. The index and truth are evaluation-side
artifacts; never auditor inputs. A non-completed status or missing/unreadable/
inconsistent output is a failed evaluation, even if a stale audit file exists.
Duplicate experiment IDs invalidate the index.

```powershell
python scripts/evaluate_v2_benchmark.py `
    --jobs-index outputs/v2_benchmark/jobs_index.json `
    --output outputs/v2_benchmark/evaluation_summary.json
```

The evaluator requires a full stored JSON audit report, not console summary.
It rejects duplicate finding identities and mismatched status counts or family
scope, preserves explicit failures, and exits nonzero when jobs are failed.
Existing summary output is not overwritten. This patch does not create
benchmark jobs or generate ground truth.

## Metrics and interpretation

- Configuration-level detection: any confirmed alert versus any expected
  confirmable violation; type classification separately compares invariant
  and rule sets. Report explicit clean-control false alarms independently of
  evidence-withheld negative-confirmation conditions.
- Record localization: set of (invariant, table, location kind, ID, row
  occurrence), with duplicate physical rows counted distinctly. This is not
  interchangeable with number of biological participants or total finding
  groups. Rule-localization adds rule and stable group context. Exact finding
  set comparison uses full groups, including status, context and location sets.
- False positives are not filtered by anticipated affected rows. Unverifiable
  and valid/N/A findings do not count as confirmed detection. Compare
  unverifiable finding sets only when complete independent expectations are
  declared; a confirmed assertion on a known unknown may be a false positive.
- FPR only over explicit negative localization populations, and report
  confirmed false positives outside them separately. Undefined metrics are
  null, not zero or one. Macro means over configurations with defined metrics,
  with denominator counts. Micro scores pool configuration confusion counts.
  Per-dataset, per-family and per-invariant results retain separate scope.
- Report uncertainty at the configuration level: Wilson 95% intervals for
  rates and deterministic 1,000-replicate configuration bootstrap for pooled
  record-localization scores. These are descriptive for the designed
  configuration population; shared references, strata and matched
  evidence-withheld runs can induce further dependence. Do not claim random
  sampling of biomedical populations or precise real-world performance.
  An all-success bootstrap can be degenerate; disclose that limitation.
- Unverifiable proportion over reported non-N/A outcomes is descriptive, not
  a relationship-population rate if a rule emits only exceptional findings
  or different rules use different units. Report rates per applicable
  independently defined assessment universe in final analyses.
- Preserve scheduled, successful and failed jobs. The detection lower-bound
  field treats known failed positive jobs as undetected; unknown-truth failures
  prevent an unconditional overall lower-bound claim. Report those separately.

## Freeze gate

Complete schema/loader and policy compatibility inspection, review potential
false alarms and unsupported evidence, define mutation-specific expected
finding semantics from the policies, finalize generator plans and independent
review process, and run development-only integration tests first. Record the
code/config freeze and separate formal runs from any subsequent changes.
