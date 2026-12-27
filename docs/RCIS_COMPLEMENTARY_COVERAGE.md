# Priority 1.7 — Complementary coverage on shared workflow inputs

## Design and scope

This additive report reconciles the **existing** E4 real-file baseline
reference and fault runs with the **existing** real-artifact EEG QC workflow
on the exact same E4 ds004504 raw subset. It does not launch a new validation
run, retrain a model, download files, create copies of datasets, or change
any of the original results. The original frozen audit code and E4 runner
remain unchanged. In particular the original failed reference attempt is
retained in the report with all scheduled statuses. The explicitly selected
complete retry is the reference for fault comparisons; the retry does not
erase the interrupted attempt.

- ds004504 1.0.9, Git 63b2ec152bc3cd4487d131124f10f767ebe543bc,
  two existing size-selected raw EEG subjects (also the cohort used in the
  real EEG QC case). The workflow additionally used two actual published
  derivatives and new QC results outside the original BIDS root.
- ds004796 1.1.0, Git 43d5135ee242c4bb112274b9364eb4eb6e7ec69c,
  two existing size-selected raw subjects. The MRI metadata grouping control
  uses this separate E4 cohort. **Do not** imply that the A1 72-pair reviewed
  cohort is this two-subject subset, or that E4 validated the entire dataset.
- BIDS Validator 3.0.2; CuBIDS 1.3.0; Deno 2.9.9; exact original executable,
  runner and CuBIDS schema digests are retained in the execution environment.
  The report also retains the BIDS schema version if saved by the validator.
- `cubids validate` wraps BIDS Validator. It is reported separately to show
  workflow integration, **not** as an independent third detection algorithm.
  `cubids group` identifies acquisition-parameter variation, which need not
  imply a BIDS violation.

## Scenario and applicability protocol

| Scenario | BIDS Validator | CuBIDS validate | CuBIDS group | IdentityGuard-BIDS |
| --- | --- | --- | --- | --- |
| Raw reference (two cohorts) | Reference issues | Reference issues | MRI only | N/A for the file-metadata target |
| Required field missing (two datasets) | New localized issue | New localized issue | N/A | N/A |
| Invalid numeric type (two datasets) | New localized issue | New localized issue | N/A | N/A |
| MRI EchoTime variation | Review new errors separately | Review new errors separately | Group separation | N/A |
| Observed real EEG QC workflow | N/A for analytical target | N/A for analytical target | N/A | Status counts |
| Derived hash claim conflict | N/A | N/A | N/A | I4 localized finding |
| Split membership copy | N/A | N/A | N/A | I5 localized finding |
| Coordinated population omission | N/A | N/A | N/A | I6 localized finding |
| Same omission, independent reference withheld | N/A | N/A | N/A | I6 abstention |

The raw reference is *not* a global clean-control assertion. Existing issues
must be retained, including errors on the reference. Metadata-target outcomes
compare matched raw issue multisets (severity, code, subCode, location, rule)
and look for the predeclared new localized error, rather than relying on
process exit codes. EchoTime heterogeneity is an allowed numeric variation:
report actual new errors, if any, and group separation separately. Group
separation is not fault detection.

The analytical controls are manifest/ledger/evidence changes, not BIDS
file edits. All their raw acquisition and file-reference records are checked
against the observed workflow, and the actual shared raw file bytes are
checked against the preexisting E4 materialization. No external tool was
given the analytical manifest or independent reference; its target coverage
is N/A (not a false negative). Reusing the raw projection does not count as
five new validator executions, nor as five independently validated workflows.
The frozen IdentityGuard-BIDS auditor does not implement general metadata
schema checks or MRI parameter grouping, so its metadata targets are N/A,
not false negatives. Applicability is about the specific evaluated commands,
inputs and rules, not a claim about all capabilities of the software.

## Reproduction and verification

Run the new `scripts/report_complementary_coverage_rcis_v2.py` on the local
revision branch after committing the additive files. Supply the verified E4
materialization, original case plan, interrupted reference run, completed
reference retry, completed fault run, saved real EEG plan and workflow root.
Use a new output JSON path outside all input roots.

The reporter:

1. Requires a clean committed revision descending from the original freeze.
2. Regenerates the E4 plan independently of tool outputs and checks the
   materialized byte inventory, versions and plan hash.
3. Checks the full 7 x 3 E4 schedule (plus interrupted attempt), applicability
   and environment, reparses original JSON/TSV reports, and matches original
   parsed records and reference-relative comparisons.
4. Binds the workflow to the same E4 EEG cohort and exact raw file hashes,
   verifies published inputs, QC report, configurations, independent reference,
   observed artifacts and per-case artifact hashes. Regenerates the five
   analytical manifest/ledger controls from the observed records in memory;
   checks the original candidates, evidence bindings, audit hash, raw status
   counts and targeted outcomes.
5. Saves a layered scenario matrix and recount-only artifact digests. No
   combined cross-tool detection rate is meaningful because the tools have
   different target applicability. E4 grouping controls and audit finding
   groups are different units.

The old E4 runner saved execution artifacts and a plan/base hash, but did not
record contemporaneous SHA-256 receipts for every tool report. The new
digest inventory is calculated at recount and raw outputs are verified by
consistency with saved parsed outputs and recorded comparisons; this is not
an independently timestamped guarantee that the old files never changed.
The workflow has contemporaneously saved hashes and these are checked.
Any mismatch or missing required artifact fails the reconciliation rather
than silently dropping a row or selecting a more favorable reference.

## Impact on prior results

No original experiment requires reevaluation merely because this read-only
reporting step is added. Existing E4 execution failures remain part of the
record; the successful complete retry is used for the specified paired E4
comparison. A changed tool/schema version, altered datasets, different
applicable targets, or a new analytical projection would require a new
separately versioned evaluation. This comparison is bounded by two-subject
size-selected raw subsets, one real EEG QC workflow and controlled edits.
Cross-modal pairing evidence availability is evaluated separately in A1.
Historical preprocessing parent claims and prediction records remain
unverified/not supplied as documented in the real EEG case study.

## Source context for the capability distinctions

- BIDS Validator documentation: https://bids-validator.readthedocs.io/
- CuBIDS CLI documentation: https://cubids.readthedocs.io/en/latest/cli.html
- CuBIDS usage guidelines: https://cubids.readthedocs.io/en/latest/usage.html

The pinned execution evidence, rather than current online documentation,
determines the actual outcomes of the evaluated versions.
