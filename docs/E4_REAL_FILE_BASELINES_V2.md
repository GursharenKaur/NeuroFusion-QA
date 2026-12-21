# E4 real-data file-level baseline feasibility evaluation

## Fixed scope

Use the two SHA-256-verified subsets of OpenNeuro ds004796 v1.1.0 and ds004504
v1.0.9. These are complete raw directories for two size-selected participants
per dataset, not representative random samples and not the complete datasets.
The full metadata inventories remain the inputs of the manifest-level work.

The materialization report identifies 63 and 11 selected files, respectively.
No additional recording downloads are needed for this phase.

## Independent case plan (frozen before external reference execution)

Generate a deterministic plan using the verified base files only. Treat
unmodified materialized subsets as reference inputs, NOT proven clean
controls. The references may include pre-existing BIDS errors and warnings
or subset-construction limitations.

| Case | ds004796 | ds004504 | Expected purpose |
|---|---|---|---|
| reference | yes | yes | Record actual baseline findings |
| missing_task_name | BOLD | EEG | Remove required TaskName from an exact sidecar with no inherited fallback |
| invalid_numeric_type | EchoTime | SamplingFrequency | Replace a positive finite numeric field with a deliberately invalid string |
| echo_time_heterogeneity | BOLD | N/A | Simulate an allowed numeric metadata variation and assess grouping |

Select the lexicographically first eligible anchor/sidecar. For missing
TaskName, exclude any candidate having a compatible ancestor sidecar with
TaskName (or an unparseable applicable sidecar). For the heterogeneity case,
select the first matched scan pair from separate participants with identical
non-subject filename entities and equal positive usable EchoTime. Increase
one sidecar's EchoTime by 0.035 s under the fixed numeric bounds. This is
a synthetic metadata perturbation of real scans, not a newly acquired MRI
scan or proof of actual acquisition settings. Grouping differences may be
legitimate, not integrity violations.

If a condition cannot be constructed according to these rules, retain its
not_eligible status. Do not select based on external validator results.

Store the case plan locally with original/modified values, file hashes,
exact replacement sidecar bytes and expected error codes/localization.
It is hidden evaluation evidence: external commands see only a disposable
BIDS root. This plan is not a raw-data sharing artifact.

## Execution and result interpretation

* BIDS Validator 3.0.2 and CuBIDS 1.3.0 run in the previously verified,
  isolated Ubuntu WSL environment with the documented schema-URI adapter.
  Deno 2.9.9 and all package versions are recorded. The CuBIDS packaged
  schema, adapter executable and runner digests are captured. Preserve raw
  output; direct BIDS validation and CuBIDS validation may use different
  schema/reporting configurations.
* Run BIDS Validator and CuBIDS Validate on each applicable case.
  CuBIDS Validate calls the validator; do not treat those two methods as
  independent algorithms. Evaluate CuBIDS Group for MRI reference and
  heterogeneity cases; record EEG-only grouping as not applicable.
* Before each tool execution, verify a fresh physical copy of the base
  dataset. Apply at most one planned metadata change, and verify its hash.
  No hard links to source data. No simultaneous large copies. Check at
  least 10 GiB remaining after the proposed copy. Each tool executes on a
  separate copy. The dataset roots are rehashed after the stage.
* Preserve all scheduled jobs, stdout/stderr, structured reports, commands,
  return codes, parse errors and failed jobs. After capturing artifacts,
  delete only the disposable raw working copy, regardless of result;
  no result or source artifact is deleted. On timeout, interruption or
  cleanup failure, retain the working copy and stop before another copy.
  Do not overwrite existing output roots.
* A valid structured validator report with exit 16 represents BIDS errors,
  not necessarily execution failure. CuBIDS Validate may produce a TSV
  containing errors with exit 0. Grouping must account for every NIfTI file
  exactly once. A successful exit code without a valid artifact is failed.
* Compare each fault to its **same-method** reference with a multiset of
  issue severity, code, subcode, location and rule. Pre-existing findings
  are retained, not scored as injected errors. The expected targeted
  errors are SIDECAR_KEY_REQUIRED/TaskName and
  JSON_SCHEMA_VALIDATION_ERROR/the mutated numeric field. If the expected
  code was not observed or other new issues are present, keep the record for
  review; do not change the expected labels to match output retrospectively.
  A pre-existing identical target issue is unscorable.
* For MRI grouping, report observed EchoTime, complete file coverage and
  whether a previously shared group separates. If groups were already
  separate, do not claim a newly detected split. Numeric metadata
  heterogeneity is not itself a confirmed integrity violation.
* This is a small targeted file-level feasibility complement to the
  manifest-level E2/E3/E4 evaluations. Do not pool the two-subject file
  checks with the six-invariant corruption benchmark or infer population
  generalization. The six-invariant auditor is not claimed to validate
  BIDS JSON types in lieu of BIDS Validator.

Sources for rule semantics:
https://bids-validator.readthedocs.io/en/latest/user_guide/issues.html
https://bids-validator.readthedocs.io/en/stable/changelog.html
https://bids-specification.readthedocs.io/
https://cubids.readthedocs.io/en/latest/glossary.html

## Commands

In Windows research venv (or isolated WSL environment), generate plan:

    python scripts/run_external_real_bids_v2.py --stage plan --materialized-root outputs/e4_real_subsets_v2 --output-root outputs/e4_real_file_plan_v2

In Ubuntu WSL, activate the existing isolated external-tools environment
and cd to the Windows-mounted research repository. Run the frozen reference:

    python scripts/run_external_real_bids_v2.py --stage reference --materialized-root outputs/e4_real_subsets_v2 --plan outputs/e4_real_file_plan_v2/case_plan.json --output-root outputs/e4_real_reference_run_v2 --validator "$VIRTUAL_ENV/bin/bids-validator" --cubids "$VIRTUAL_ENV/bin/cubids"

Review reference results and applicability before executing the fault stage.
Do not alter frozen cases in response to reference findings.

    python scripts/run_external_real_bids_v2.py --stage faults --materialized-root outputs/e4_real_subsets_v2 --plan outputs/e4_real_file_plan_v2/case_plan.json --reference-root outputs/e4_real_reference_run_v2 --output-root outputs/e4_real_fault_run_v2 --validator "$VIRTUAL_ENV/bin/bids-validator" --cubids "$VIRTUAL_ENV/bin/cubids"

All outputs stay local. The supplied tests exercise synthetic temporary files
and mocked tool executions; the actual real-subset run must be done locally
with the pinned external environment.
