# E2 clean controls: synthetic development and formal design

The generator constructs a person-centric scenario with explicit ownership,
acquisition definitions, legitimate derivative selectors and per-fold membership.
It imports no invariant detector or evaluation oracle. All manifests use the
uploaded/current V2 schema and exact TSV columns. The candidate bundle and
reference selection are physically separate. The auditor receives the candidate,
policy, identity assertions, unmodified reference selection and prediction
membership artifact; it never receives the expected-finding labels.

## Development versus formal configurations

Development mode uses five small configurations (8–12 participants, seeds
41/43/45/47/49), one per profile. These are integration tests, not paper
benchmark results. Formal mode takes the 100 configurations from the draft
protocol (5 sizes × 5 profiles × 4 distinct seeds). The generator rejects
duplicate structural fingerprints before starting. Fingerprints summarize
person-level acquisition/derivative structures per namespace, disregard
arbitrary record IDs, row ordering, namespace names, folds and seeds, and
sort namespace groups. They are a conservative structural-diversity check
for these constructed graphs, not a general graph-isomorphism algorithm.
Task labels and acquisition/derivative counts can vary across seeds; different
fold assignments alone are insufficient. Formal scenarios are not yet audited.

Profiles:
- balanced multimodal: EEG and MRI with compatible task, separate sessions;
- optional modalities: expected EEG-only participants and metadata-only rows;
- repeated acquisitions: runs, AP/PA and distinct echoes, one EEG paired to
  multiple legitimate MRI acquisitions;
- multiple derivatives: multiple sample-interval outputs in one container,
  plus distinct file-level outputs from different processing configurations;
- independent namespaces: same local subject labels refer to independently
  constructed people, including combined subject-independent evaluation.

Each acquired person participates in three rotating train/validation/test
folds with all acquisitions/derivatives assigned to the same role as the
person in each fold. Their memberships are reused legitimately across folds.
Independent metric populations are enumerated from the scenario rather than
the auditor's reconstruction or mutable metric rows: participant, acquisition,
derivative and three synthetic window slots per EEG source. They include no
model outputs or clinical prediction values. Metadata-only participants are
not included in the analytical population.

## Synthetic evidence boundary

The file-reference SHA-256 values are actually calculated from deterministic
synthetic in-memory payload strings. They are verified within the simulated
fixture only. There are no materialized EDF/NIfTI/derivative payload files, no
raw biomedical file checks and no claim that these paths form complete BIDS
datasets. The pairing assertions are constructed from known scenario owner
bindings, not from candidate pair equality. The review artifact conveys the
constructed synthetic authority, explicitly identifies itself as NOT human
review, and uses a fixed placeholder date (2000-01-01) for reproducibility.
It must never be reused for real evidence or counted as second-author approval.
The independent review of scenario construction and expected findings is
still pending. Synthetic truth expects zero confirmed or unverifiable
findings with complete simulated evidence and no injected faults.

The two real snapshot controls are a separate E2 scope. Their evidence must
remain pending or unverifiable unless actually reviewed. They are not
generated or automatically pronounced clean by this implementation.

## Commands (PowerShell from repository root)

Apply the patch, run the new test file and the full regression suite.

```powershell
python -m pytest tests/test_clean_controls_v2.py -v
python -m pytest -q

python scripts/generate_clean_controls_v2.py `
    --mode development `
    --output-root outputs/e2_development_bundle

python scripts/run_clean_controls_v2.py `
    --bundle outputs/e2_development_bundle `
    --output-root outputs/e2_development_run

python scripts/evaluate_v2_benchmark.py `
    --jobs-index outputs/e2_development_run/jobs_index.json `
    --output outputs/e2_development_run/evaluation_summary.json
```

Do not reuse an existing output directory or delete failures; use new paths
for repeat runs. Generation and execution indexes include every scheduled job,
with generation errors or non-completed executions retained. The runner
verifies input artifact hashes before and after each audit, preserves the
command, logs, duration, return code and output digest, and atomically updates
its job index. These times include subprocess startup and artifact I/O and
are not E6 core runtime measurements. The evaluator treats a failed generation,
execution or invalid audit as a failed evaluation, even if an old output exists.
An interrupted generation may leave scheduled entries; retain that index.

The formal command has deliberate safeguards: the runner only allows formal
execution with an explicitly supplied frozen Git commit matching HEAD and a
clean Git working tree. That safeguard is not evidence of scientific approval.
First finish the pre-freeze review, authorize the protocol, record reference
review status, and complete the corruption and combined-fault generator/test
work. Then generate `--mode formal` into a fresh output root and execute
against the frozen version. Do not run the formal E2 benchmark yet. Neither
the development success rate nor the number of planned fingerprints is a
measured formal false-alarm rate.

## Current limitations

The E2 generator uses a deliberately bounded family of synthetic single-version
scenarios. Cross-version authoritative-equivalence cases remain covered by
existing unit tests, not a claim of E2 empirical coverage. No real raw file
content, actual EEG segmentation, actual predictions, or review sign-off is
generated. The manifest/relationship design is not evidence of external
clinical validity. The formal E2 real-snapshot controls and E3–E6 work still
need completion. No existing audit detector, schema or evaluation score has
been changed by this patch.
