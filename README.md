# NeuroFusion-QA / IdentityGuard-BIDS

IdentityGuard-BIDS is a research implementation for auditing subject identity, acquisition relationships, derivative provenance, analysis splits, and metric-denominator consistency in BIDS-oriented multimodal biomedical imaging workflows. It reports audit findings; it does not repair or silently modify source data.

## Repository contents

- `src/neurofusion_qa/` — identity, manifest, lineage, split, benchmark, baseline, reporting, and CLI implementation.
- `scripts/` — BIDS manifest and derivative-inventory builders, repository-coverage reporting, and benchmark runner/summarizer.
- `config/identityguard_protocol.yaml` — current protocol and benchmark configuration.
- `docs/` — method conventions and data dictionary.
- `tests/` — automated tests and fixtures.
- `templates/` — project decision log.

## Requirements and setup

Python 3.11 is required.

```bash
git clone -b feature/identityguard-bids https://github.com/GursharenKaur/NeuroFusion-QA.git
cd NeuroFusion-QA
python -m venv .venv
```

Activate the environment, then install the package and test dependencies:

```bash
# Windows PowerShell
.\.venv\Scripts\Activate.ps1

# macOS/Linux
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[test]"
```

Run the test suite:

```bash
pytest -q
```

## Basic use

Build a manifest from a local BIDS dataset:

```bash
python scripts/build_bids_manifest.py --dataset-root PATH_TO_BIDS_DATASET --namespace DATASET_NAMESPACE --version DATASET_VERSION --manifest outputs/manifest.tsv --metadata outputs/manifest_metadata.json
```

Run an audit on a manifest:

```bash
identityguard audit outputs/manifest.tsv --config config/identityguard_protocol.yaml --json outputs/audit_report.json --tsv outputs/audit_report.tsv --markdown outputs/audit_report.md
```

The CLI returns a non-zero status when audit errors are present. See each script's `--help` for its complete arguments.

## Benchmark and evidence

The benchmark runner supports `--dry-run`, `--smoke`, and `--full-grid`. A full-grid run is intentionally blocked unless the protocol is formally marked `approved` and includes a named approver and approval date. Do not bypass this approval gate.

```bash
python scripts/run_collision_benchmark.py --dry-run
python scripts/run_collision_benchmark.py --smoke
python scripts/summarize_collision_benchmark.py --input-root PATH_TO_BENCHMARK_OUTPUT
```

The canonical benchmark evidence is associated with `canonical_benchmark_20261021`. Preserve its summary JSON, summary CSV, provenance manifest, and original archive together. Historical smoke runs and dataset-intake artifacts are supporting evidence, not substitutes for the canonical benchmark. Generated outputs are ignored by Git; see the project evidence directory or release/archive accompanying the paper for retained results.

## Research and reproducibility notes

- The six implemented corruption families are C1 namespace stripping, C2 canonicalization collision, C3 duplicate propagation, C4 cross-modal permutation, C5 subject-split leakage, and C6 denominator mismatch.
- Implementation conventions that resolve underspecified protocol details are documented in `docs/IDENTITYGUARD_METHOD.md` and `templates/DECISION_LOG.md`. They should not be described as externally approved protocol requirements unless approval is recorded.
- The protocol currently carries an approval gate. Check `config/identityguard_protocol.yaml` before running a full benchmark.
- Dataset manifests and inventories contain metadata and file references, not a replacement for the source datasets. Follow dataset terms and privacy requirements when sharing generated artifacts.

## Current scope

The benchmark evaluates specified synthetic corruption cases. It does not, by itself, establish performance on all real-world datasets, clinical validity, or superiority over existing tools. Consult the paper and `docs/` for the exact evaluation scope and limitations.
