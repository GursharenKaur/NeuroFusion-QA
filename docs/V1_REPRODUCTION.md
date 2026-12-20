# IdentityGuard-BIDS V1 Benchmark Reproduction

## Reproduction date

20 December 2026

## Implementation provenance

- Original inspected commit: a835959
- Reproduction commit: 1fb1e55570b5a877f48ff63444ce4512a2971b79
- Archival branch: archive/identityguard-v1-a835959
- V2 development branch: feature/identityguard-bids-v2
- Configuration SHA-256: 2784bf0d6976bee6412205577a83445c468d8909687a02c96c90032458115b01

## Execution environment

- Operating system: Windows
- Processor: AMD Ryzen 5 7530U
- Physical cores: 6
- Logical processors: 12
- Python: 3.11.9
- pip: 24.0
- Existing test suite: 294 tests passed

## Experimental design

- Participant counts: 16, 64, 256, 1024, 4096
- Modalities: 2
- Sessions: 1
- Runs per modality: 1
- Corruption families: C1-C6
- Severities: 0.01, 0.05, 0.10, 0.25
- Seeds: 7, 17, 27, 57, 67
- Total unique configurations: 600

## Reproduction results

| Family | Jobs | Expected rule violations | Detected rule violations | TP | FP | FN |
|---|---:|---:|---:|---:|---:|---:|
| C1 | 100 | 100 | 100 | 11220 | 0 | 0 |
| C2 | 100 | 200 | 200 | 11220 | 0 | 0 |
| C3 | 100 | 300 | 300 | 11220 | 0 | 0 |
| C4 | 100 | 100 | 100 | 11220 | 0 | 0 |
| C5 | 100 | 100 | 100 | 11220 | 0 | 0 |
| C6 | 100 | 100 | 100 | 11220 | 0 | 0 |
| Total | 600 | 900 | 900 | 67320 | 0 | 0 |

## Verification

- Completed jobs: 600
- Failed jobs: 0
- Valid jobs: 600
- Invalid jobs: 0
- Duplicate experiment identifiers: 0
- Missing original configurations: 0
- Unexpected configurations: 0
- Recalculation discrepancies: 0
- Original versus reproduced metric differences: 0
- Total execution time: 2250.31936 seconds

All reproduced jobs used a single implementation commit.

## Reproduction command

python scripts/run_collision_benchmark.py --config config/identityguard_protocol.yaml --output-root outputs/v1_reproduction_20261220 --stratified-core --seeds 7 17 27 57 67 --compress-manifests

## Evidence locations

- outputs/v1_reproduction_20261220/
- outputs/v1_reproduction_logs_20261220/
- outputs/v1_reproduction_20261220/summary/benchmark_summary.csv
- outputs/v1_reproduction_20261220/summary/benchmark_summary.json
- outputs/v1_reproduction_20261220/summary/recalculated_results.json
- outputs/v1_reproduction_20261220/summary/original_vs_reproduced.json

## Clean-control clarification

The original canonical benchmark comprises C1-C6 only.
A separate V1 clean-control configuration was preserved
under outputs/clean_control_audit_20261021/.
Its saved audit report contained zero findings.

This single configuration does not establish a general
clean-configuration false-alarm rate.

## Scientific limitations

The results reproduce the original V1 scoring methodology
under controlled synthetic corruption conditions.

They do not demonstrate perfect real-world detection,
cross-dataset generalisation, exact finding-set agreement,
or superiority over other validation tools.

The V1 corruption-specific localisation scoring requires
further evaluation and improvement in V2.

Historical execution attempts and unsuccessful runs must
be retained separately from the canonical results.

## Remaining documentation tasks

- Complete RAM and operating system version documentation.
- Reconcile historical execution attempts.
- Preserve reusable recalculation and comparison scripts.
