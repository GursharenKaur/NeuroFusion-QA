# E3 inventory-derived corruption benchmark (C1–C3, draft)

This stage operates on the version-pinned combined inventory (ds004796 1.1.0,
ds004504 1.0.9), not the analytical fixture. All source TSVs are read-only and
copied to a new bundle. This is manifest corruption, not modification of raw
biomedical files. Both datasets remain in the candidate bundle; the mutation
population is restricted to the named dataset. No cross-dataset biological
identity is inferred.

## Mutation contracts

The generator imports no audit detector. Expected confirmed finding groups are
constructed from the original rows, known edit semantics, and the documented
invariant/policy contracts. A separate truth artifact retains the full original
and altered rows, row occurrence indexes, target IDs, hashes, family, seed,
effective seed, variant, severity and expected findings. The runner never
passes the truth file to the audited process.

| Family and variant | Eligible target units | Mutation | Expected confirmed findings |
|---|---|---|---|
| C1 strip namespace | all participant records in target dataset | blank namespace, preserve keys and relationships | I1 namespace completeness and acquisition-owner inconsistency for each linked acquisition |
| C1 replace namespace | same | other dataset namespace, preserve the version and original registry/keys | I1 registry inconsistency, key consistency and linked acquisition-owner inconsistency |
| C2 numeric alias collision | all numeric participant records in target dataset | replace victim label with a distinct raw alias of an unmodified anchor's numeric label; retain original keys | I1 participant key consistency, canonicalization collision localizing **both** distinct records, linked acquisition-owner inconsistency |
| C3 duplicate acquisition | all logical acquisition rows in target dataset | append an exact duplicate row, leaving both occurrences | I1 record ID and logical acquisition key uniqueness; I2 duplicate participant-acquisition relationship |
| C3 duplicate anchor edge | target acquisitions with exclusive anchor edges | append duplicate relationship row | I2 duplicate relationship under both acquisition-file and acquisition-anchor policies |
| C3 misassigned anchor | target acquisition records; disjoint same-modality donor with different owner required | assign donor anchor reference and edge while preserving victim path and original declared hash | I2 excess right-endpoint degree (both donor and victim relationships); I4 source-reference/path inconsistency |
| C3 duplicate derivative | existing derivative records in target dataset | append duplicate derivative row and file reference | I2 duplicate participant-derivative relationship; I4 lineage violation for both derivative rows |

The last C3 variant uses duplicate anchor edges for datasets with no
derivatives; never fabricate a real dataset derivative. The misassigned-anchor
condition is a reference/ownership corruption, **not** verified duplication
of actual signal-file content. No claims of physical content duplication can
be made on Git-annex declarations alone. A separate verified-content or
missing-evidence condition is still required when defensible evidence exists.
Valid repeated windows and acquisition relationships are tested in E2.
Legitimate label formatting controls, full cross-modal permutations (C4),
split and denominator mutations (C5/C6) and combined-fault scenarios remain
separate work, not covered by this patch.

The base inventory must have unique primary/foreign key records, numeric
original labels without canonical collisions in each scope and one exclusive
anchor per acquisition. This is a narrow prerequisite, not a declaration that
the public data are clean. If the actual reference violates a prerequisite,
retain the failure and inspect the conditions; do not silently discard rows.

## Design

Development: 14 cases (seven mutation variants per dataset), requested
severity 3%, seeds derived deterministically and distinct from the formal set.
Formal: 120 main C1–C3 jobs (2 datasets × 3 families × 4 severities × 5 seeds).
Use ceil(eligible × requested severity), minimum one; record actual affected
counts and percentages. For a collision or reused reference, one victim is
the targeted unit; the donor/anchor is not a mutated participant merely because
it is localized as part of the violation group. A duplicate row counts as
one original target; both physical row occurrences can be localized. Severity
denominators count target participants, acquisitions or derivatives as stated
in the table, not number of reported findings. The target population differs
by C3 variant, so stratify variant results in addition to aggregate family.

Mutation signatures ignore experiment IDs and seeds and include actual changes.
A deterministic retry schedule (seed + trial × 1000003, up to 100 attempts)
is used only for duplicate signature exclusion, **before** any auditing.
Record all attempts. Formal generation requires the development index to
exclude its signatures. Infeasible generation is preserved as failed, not
substituted with an easier mutation.

The unmodified reference is audited once in each development run as a contextual
preflight, separate from the evaluator's job population. Its confirmed and
unverifiable outcomes are recorded. If it has confirmed violations, stop
attribution for this benchmark and preserve the failure. The baseline report
does not create expected labels and no baseline prediction is subtracted from
candidate findings. Real identity evidence is passed without approval; the
pairings remain unreviewed. All six invariants execute, but I5/I6 are not
applicable in these inventory-only cases. C1–C3 ground truth states expected
confirmed groups; it explicitly does not claim the entire unverifiable set
is known. Unknowns are reported separately, not positives. Any unexpected
confirmed finding is scored as an FP against the recorded truth pending
independent adjudication; preserve and review mismatches.

## Development workflow (PowerShell)

Run only after applying the patch; activate the Python 3.11 virtual environment.
Use a new output root for repeated runs.

```powershell
python -m pytest tests/test_real_corruptions_v2.py -v

python scripts/generate_real_corruptions_v2.py `
    --reference-dir outputs/manifests_v2/combined `
    --pairing-evidence outputs/reference_evidence_v2/ds004796_pairing_candidates.json `
    --mode development `
    --output-root outputs/e3_inventory_development_bundle

python scripts/run_real_corruptions_v2.py `
    --bundle outputs/e3_inventory_development_bundle `
    --output-root outputs/e3_inventory_development_run

python scripts/evaluate_v2_benchmark.py `
    --jobs-index outputs/e3_inventory_development_run/jobs_index.json `
    --output outputs/e3_inventory_development_run/evaluation_summary.json
```

Generated bundles contain source inventory rows, so keep them local outside
Git. The tests use invented labels and do not require local real data.
Run the real development configurations only after the tests. The runner
verifies immutable config, reference, candidate and truth digests before and
after each execution and saves all job statuses, logs and report digests.
The separate reference audit is not a benchmark job. Timings include
subprocess startup and I/O; they are not E6 measurements.

## Freeze gate and limitations

Formal execution requires an exact frozen Git commit and clean worktree
(including no untracked files), and formal generation requires the development
index. These technical gates do not constitute independent author approval.
Complete real manifest/reference review, C4–C6, E5, negative control plans and
independent truth review before any formal runs. The positive expectations
are a draft independent rule contract to verify in development; do not fit
expected labels to actual auditor reports. If a mismatch occurs, preserve
the report and truth and investigate the policy/implementation distinction.
No real-data run, actual file integrity result, human review or scientific
performance result is implied by the included invented unit tests.
