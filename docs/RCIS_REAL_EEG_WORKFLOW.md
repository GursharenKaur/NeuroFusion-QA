# RCIS revision: real EEG artifact audit (E7 case study)

## Design, source and claims

This is an additive exploratory case study, not a new estimate of benchmark
accuracy, a replacement of E1–E6, a reconstruction of historical predictions or
a clinical/model-performance experiment. No frozen auditor or policy is edited.
The planned sources are OpenNeuro ds004504 1.0.9,
`63b2ec152bc3cd4487d131124f10f767ebe543bc`, the exact two participants already
selected by E4, and its verified raw EEG files. The old E3A reference supplies
the original manifest and candidate-only lineage. The two published processed
EEGLAB files are the only additional remote payloads; the pinned Git-annex
SHA-256 and size, not the remote URL or filename, establish exact content.
The aggregate download cap is 512 MiB. The runner never checks out, edits or
updates the dataset repository. Existing input and report directories are
read-only to this experiment.

Matching participant/task filenames and verified bytes do **not** establish
historical transformation ancestry. Published derivative parent declarations
remain empty. We did not locate historical split or prediction membership logs
in the known project outputs; this is an actual new lightweight QC execution
using existing published derivatives, not an audit of a recovered historical
training run. If those historical records become available, audit them in a
separate study. No model or deep learning training is performed.

The design is fixed before reading samples: sorted E4 cohort, one participant
in each role per fold, reverse roles in the second fold. No train/test model
performance interpretation is warranted. The independent reference membership
is written from this predeclared design, not inferred from the candidate
membership or contributions. Each raw and processed EEG file must contain an
embedded numeric MATLAB EEGLAB sample array, with consistent dimensions and a
positive sampling frequency. External payloads, unsupported MATLAB encodings,
malformed structures, hash mismatches or unavailable data fail closed. No
simulated signal replaces a missing input.

The QC execution reads all four payloads, records channels, points, trials,
sampling frequency, duration and finite numeric sample fraction, and creates
four actual JSON result derivatives with explicit source record and content hash.
The fold-role events are generated from the saved QC outputs, with their hashes.
The metric is the macro mean of the two evaluation-role published processed
recording finite-sample fractions. This is a deliberately simple numerical QC
metric, not a clinical signal-quality or model-accuracy claim. The two eligible
evaluation recordings each contribute once. The frozen I6 API calls the ledger
`prediction_membership.tsv`; it contains observed **non-model QC metric
contributions** only, not model predictions. The new scope and custom policies
are saved alongside the reports.

## Cases and reporting

- Observed: audit the actual scoped inventory, observed QC outputs, fold
  assignments and contributions against the independent selection.
- Hash-claim conflict: change the declared content hash of one new raw QC
  derivative in a copied manifest; keep physical bytes and reference untouched.
- Split copy: add a contradictory role assignment for the first fold's raw
  evaluation acquisition; do not alter the actual execution log.
- Coordinated omission: omit one of the two actual metric contribution records,
  the corresponding population row and adjust the claimed denominator to one.
- Same omission with independent reference withheld: abstention is expected
  when the internally consistent candidate cannot prove completeness.

The four injected cases are synthetic **manifest** perturbations of an observed
workflow, not naturally occurring dataset errors. Keep the original actual QC
values unchanged. Report observed faults and abstentions as emitted even when
unexpected. The script records all four statuses by invariant, the expected
target status/localization check, all case artifacts and SHA-256 values, and
failures. Missing published ancestry may limit I4 and I5 verification even when
the newly observed execution edges are supported. I3 is not applicable to
this single-modality case. Counts are emitted finding groups, not a count of
all independently assessed records. Do not equate absence of an alert with
verified validity.

CLI wall time and core I1–I6 runtime are separate. Core timings repeat the
same loaded inputs and must reproduce CLI findings (excluding order of the
two known unordered digest-list fields). End-to-end includes input verification,
retrieval, QC, manifest/ledger construction, audit and reporting, plus timing
repeat; the all-cases total includes final re-verification. No time during
manual review or data discovery is hidden in the core figure. Timing is
exploratory (single case, not a scalability evaluation).

## Run from a clean committed revision branch

Confirm numpy and scipy import in the existing environment. Do not silently
change the frozen dependency environment; if unavailable, document the separate
analysis dependency environment. Repeatable plan command, Windows paths shown:

```powershell
python scripts/run_real_eeg_workflow_v2.py plan --bundle outputs/e3_inventory_formal_bundle_v2 --original-index outputs/e3_inventory_formal_run_v2/jobs_index.json --dataset-repo "C:\Users\DELL\Downloads\IdentityGuard-Datasets\ds004504" --e4-root outputs/e4_real_subsets_v2 --output outputs/rcis_real_eeg_workflow_plan_v2.json
```

The plan involves no remote transfer, validates the original E3A reference
and configuration hash bindings, E4 report and pinned files, and prints exact
additional bytes. Inspect the plan first. If acceptable, explicitly confirm:

```powershell
python scripts/run_real_eeg_workflow_v2.py run --plan outputs/rcis_real_eeg_workflow_plan_v2.json --output-root outputs/rcis_real_eeg_workflow_v2 --confirm-download
```

Use a new output root for a retry; never overwrite partial or completed
results. The plan must match the same clean revision and original artifacts.
Archive the plan and summary, verified-files manifest, config, independent
reference, observed fold/results/ledger artifacts and all audit reports;
preserve failed cases. The development tests use invented embedded numeric
arrays and are engineering checks only, not dataset results.
