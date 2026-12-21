# E4: conventional relational baseline, development stage

## Comparison question and scope

This is the independent, conventional relational baseline required by RQ3.
It uses ordinary Python grouping, indexing, equality joins and count consistency.
It deliberately uses the same schemas and genuine relationship/analysis policies
as the proposed method. Its implementation does not import the I1–I6 detectors.
It accepts candidate manifests, not hidden labels, independently reviewed pairing
assertions, raw signal bytes, or a separate pristine population reference.
The benchmark evaluator is a distinct post-audit process.

| Supported check | Implementation |
|---|---|
| Mandatory values | Schema primary/nonnullable FK values and explicitly required identity/relationship columns |
| Uniqueness | Primary keys, exact duplicate rows, alternate scoped participant/file/acquisition keys |
| Foreign keys | Missing and ambiguous references; registry, owner and file-path equijoins |
| Cardinality | Distinct neighbor bounds; required edges, optional rows, repeated edges, policy declaration |
| Pairing | Candidate owner, modality, task and permitted separate/same-session equijoins |
| Lineage | Existence of explicitly declared direct parents (not candidate parents) |
| Splits | Participant, direct acquisition and direct derivative intersections within allowed analysis/fold context |
| Metrics | Count unique included candidate samples, compare reported counts and prediction membership joins/duplicates |

Multiple legal derivatives may share a physical file; this alone is not a violation.
Optional modalities and metadata-only participants are allowed. Reuse across different
folds is allowed when the policy specifies a per-fold evaluation context.

Not implemented by this candidate-only baseline: canonicalisation/persistent
identity resolution, externally authenticated identity equivalence, actual file hash
verification, recursive provenance and processing-selector interpretation, independently
reconstructed expected evaluation populations, or BIDS file-content validation.
The baseline's pairing-alert semantics are intentionally **relational inconsistency,
not a definitive identity mismatch**. It can flag a cardinality-preserving permutation
when candidate owner claims disagree even without independently reviewed evidence.
Report this as baseline capability; do not label it a false positive against an I3
unverifiable outcome. Conversely, a lack of relational alerts cannot establish
independent identity, complete provenance, or a correct external evaluation population.

## Development workflow

Run with the same activated Python 3.11 environment. These are existing bundles;
do not regenerate, edit, or expose formal cases to the development phase.

```powershell
python -m pytest tests/test_relational_baseline_v2.py -v
python -m pytest -q

python scripts/run_relational_baseline_v2.py `
    --bundle outputs/e2_development_bundle `
    --output-root outputs/e4_relational_e2_development

python scripts/run_relational_baseline_v2.py `
    --bundle outputs/e3_inventory_development_bundle `
    --output-root outputs/e4_relational_inventory_development

python scripts/run_relational_baseline_v2.py `
    --bundle outputs/e3_analytical_development_bundle `
    --output-root outputs/e4_relational_analytical_development

python scripts/evaluate_relational_comparison_v2.py `
    --pair outputs/e4_relational_e2_development/jobs_index.json outputs/e2_development_run/jobs_index.json `
    --pair outputs/e4_relational_inventory_development/jobs_index.json outputs/e3_inventory_development_run/jobs_index.json `
    --pair outputs/e4_relational_analytical_development/jobs_index.json outputs/e3_analytical_development_run/jobs_index.json `
    --output outputs/e4_relational_development_comparison.json
```

The runner checks the input digests before and after execution, preserves
the unmodified-reference constraint report where relevant, records commands,
logs, return codes, failures and the Git revision. No baseline subprocess receives
a truth file or a pristine population. Choose new output paths for reruns.
Formal mode requires a clean worktree and matching frozen revision; formal result
comparison additionally requires the same commit for both methods. The evaluator
rejects mismatched job IDs, generation index hashes and mixed formal/development
populations, retains failed comparisons and reports reference context.

## Evaluation interpretation

Report matched valid jobs and failures for both methods. Evaluate the baseline's
clean-configuration false-alarm rate on the known synthetic E2 controls. The real
unmodified manifests are contextual references, not independently certified clean controls.
For injected faults, compare the number of configurations with an alert on a changed
or inserted row and the proportion of modified rows with an alert. Report C4
withheld-evidence conditions separately: a baseline consistency alert is not
comparable to a confirmed independent identity assessment. Do not use these
overlap measures as full localisation precision or recall: the independent truth
also includes affected unmodified records, and additional relational alerts can be
valid consequences of the mutation. Do not force the baseline to emit IdentityGuard
invariant rule IDs or score unsupported evidence-dependent checks as missed detections.

The tests include an invented coordinated omission of an evaluation sample from
the candidate population and predictions while decrementing the reported count.
Ordinary candidate-only counts remain consistent, whereas I6 can use the independent
population to detect the omission. This is a development unit test, not an empirical
formal benchmark result. Additional independently reviewed challenges can evaluate
this complementary capability at benchmark level.

## Remaining E4 work

BIDS Validator and CuBIDS must be evaluated on supported, isolated BIDS inputs.
A Git inventory of annex pointers is not the raw biomedical dataset. Do not pass the
manifest TSVs as BIDS images, count missing raw data as corruption detection,
or call unsupported analytical checks false negatives. The external-tool phase
requires separately pinned tool versions, applicable isolated data and a budgeted
execution plan for the Windows laptop. The comparison must ultimately document
where each method is complementary and where it overlaps with others, even if the
conventional baseline detects every fault in one of the controlled families.
