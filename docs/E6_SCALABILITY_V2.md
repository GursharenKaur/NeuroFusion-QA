# E6 — bounded CPU scalability evaluation

Original auditor freeze: `35cd181b01c4ba536cc9df528d69a0a7d5ea55ee`.
E6 adds only a measurement harness, tests and documentation. Formal execution
checks the original tag, current clean harness commit, imported auditor path,
and unchanged source, configuration and evaluator relative to the freeze.
No results from this harness are used to tune the frozen auditor.

## Workload and count definition

Use the existing balanced multimodal synthetic fixture constructor, seed
20270104, one namespace, consistent synthetic binding/evidence, all six
invariants, independent metric reference, and synthetic prediction membership
(not clinical predictions). The workload contains legitimate relationships;
it measures scaling on clean inputs, not worst-case corrupted graphs.

The x-axis is total candidate manifest data rows across all eleven schema
tables, excluding headers, external prediction membership, independently
loaded reference copies, and evidence/policy files. Their respective sizes
are preserved in build metadata and input byte counts. No raw clinical files
are loaded or hashed. Participant count n produces 29*n+5 candidate rows
(3-fold memberships; one dataset registry, four metric summaries). Choose
nearest feasible integer n, at least six as required by the constructor:

| Nominal target rows | Participants | Actual rows |
|---:|---:|---:|
| 100 | 6 | 179 |
| 1,000 | 34 | 991 |
| 10,000 | 345 | 10,010 |
| 100,000 | 3,448 | 99,997 |
| 1,000,000 | 34,483 | 1,000,012 |

Report actual row counts prominently; do not label the smallest as exactly
100. A complete workload of this shape cannot reach exactly 100 rows without
altering the constructor/relationship profile.

## Measurement and repetition

Formal design: five repetitions per target, 25 scheduled jobs. Development:
two repetitions at nominal 100 and 1,000 only. Build once per size in a
separate subprocess. Each repetition is a new sequential Python process
using the same byte-hashed input fixture. This is a process-cold experiment,
not a cold filesystem cache or independent dataset population. No GPU used.
The original audit functions are called in the same I1-I6 order with the same
input loaders as the CLI. The harness retains the finding objects and writes
every finding as JSONL after the core timer, rather than constructing a second
full JSON copy. Small-fixture parity with the existing CLI is tested.

Separate wall-time fields (seconds):
- constructor; structural validation; export plus constructor hashing;
  extra input hash verification (fixture building).
- candidate load; policy/evidence/reference/prediction loading including
  their internal hashing; external input hashing before and after audit.
- core audit (all six families, including accumulating findings);
  each family's wall duration; core process CPU time (seconds).
- finding serialization in JSONL (outside core); subprocess wall time.
- records per core second, computed using actual candidate rows.

OS peak resident/working-set bytes through core and for the entire audit
worker, not incremental allocations during only the audit. Windows uses native
GetProcessMemoryInfo peak working set; Linux uses /proc process VmHWM.
OS peak memory includes parsed inputs and runtime overhead. No additional
Python packages, tracemalloc or profiler added. Monitor samples available
physical memory and process peak every 100 ms; a very fast memory spike can
overshoot the polling limit. This is a safety bound, not a guaranteed hard
OS memory cap. Peak RSS and core wall time are not benchmark scores for
end-to-end CLI invocation.

Acceptance: fixture structural validity and unchanged input hashes, expected
clean valid relationship counts (I3 n, I4 3n, I5 3, I6 12), no confirmed or
unverifiable findings, all six invariants called. Unexpected status remains
an explicitly failed measurement, not omitted. Report per-size median,
min/max and inclusive quartiles among completed repetitions; always report
scheduled and completed counts. Do not calculate an asymptotic complexity
claim solely from these timings.

## Laptop limits and scheduling

Reported hardware: Windows 11 Home Single Language 64-bit build 26300,
AMD Ryzen 5 7530U, 6 cores/12 logical processors, 7.28 GiB OS-visible RAM,
1.22 GiB initially available, C drive 23.49 GiB free, Python 3.11.9.
These are user-reported preflight observations, not a guarantee of runtime
conditions. Close unrelated applications if possible, plug in power, keep
power settings/background conditions consistent and record available memory.
Do not close unsaved work.

Predeclared laptop limits: start only with at least system reserve plus
256 MiB available, default reserve 768 MiB, process peak limit 1536 MiB,
900 seconds per build or repetition, 5 GiB disk reserve checked before each
build/repetition. Default max target 100,000: all five 1,000,000 repetitions
remain scheduled but explicitly not attempted with predeclared_max_target.
Escalating later requires a new output directory and documented feasibility
decision; no claim that one million was empirically infeasible without
attempting it. A resource stop or failure prevents further larger workloads;
record every skipped repetition and reason, partial files and logs retained.
Disk reserve check is a pre-stage check, not live filesystem quota.
Status finished means scheduling concluded, not all jobs completed.

## Development verification

Linux sandbox development: two repetitions per smallest target completed,
all valid. Additional 10,010-row fixture completed cleanly in a sandbox
diagnostic. No sandbox timing is a formal laptop result. First development
attempt was blocked by the sandbox's 5 GiB disk reserve (tmpfs capacity below
5 GiB); relaxed only the sandbox development reserve to 1 GiB. Tests verify
arithmetic, memory preflight blocks before spawning, CLI parity including full
finding content, input tamper rejection and missing/blocked-job retention.
Native Windows monitoring is implemented with ctypes and needs local
development validation before formal execution.

## Artifacts

`execution_index.json`: scheduled jobs and individual outcomes, build phases,
environment and config hashes, limits, complete measurement details.
`summary.json`: target-wise aggregation. Separate inputs, build metadata,
per-repetition measurement, command/stdout/stderr logs and findings JSONL.
Keep all artifacts out of version control; commit the harness and tests
separately before formal run.

## Native Windows development verification

The full regression suite passed:
579 tests and 16 subtests.

The initial development attempt was blocked before
fixture construction by the available-memory safeguard.
No audit measurements were generated in that attempt.

The subsequent bounded development attempt completed
all four scheduled executions.

| Actual manifest rows | Repetitions | Median core seconds | Median peak process MiB |
|---:|---:|---:|---:|
| 179 | 2 | 0.00450830 | 24.25 |
| 991 | 2 | 0.01668355 | 26.92 |

These are development verification results, not formal
scalability results.

Very short process CPU times may fall below the
measurement granularity observed on Windows.
High-resolution wall-clock core audit time is the
primary performance measure.

## Revised pre-formal laptop resource limits

Following successful native Windows development
verification, the prospective formal limits are:

- Maximum target records: 100000
- System available-memory reserve: 384 MiB
- Process peak RSS limit: 256 MiB
- Minimum starting available memory: 640 MiB
- Timeout per construction or repetition: 900 seconds
- Disk reserve: 5 GiB
- Sequential execution only

These limits are specified before formal execution.
All scheduled, blocked, incomplete and unattempted
measurements will remain in the execution index.

The one-million-record condition is retained in the
schedule but is not initially attempted under these
resource constraints.

The original frozen auditor and evaluator remain
unchanged.


## Final pre-execution resource configuration

Closing unrelated applications increased available
physical memory to approximately 1.75-2+ GiB.

Before any formal E6 measurements were performed,
the resource plan was revised to permit all five
protocol-specified target sizes.

Final formal limits:

- Maximum target records: 1000000
- System available-memory reserve: 768 MiB
- Maximum process peak memory: 1024 MiB
- Recommended initial available memory: at least 1792 MiB
- Timeout per construction or repetition: 900 seconds
- Disk reserve: 5 GiB
- Five repetitions per target size
- Sequential CPU execution

All 25 measurements are scheduled. Execution of larger
workloads remains conditional on resource safeguards.

Resource-limited, incomplete and unattempted measurements
will be preserved and reported explicitly.

No formal performance measurements had been executed
before this resource-plan revision. The original frozen
auditor, evaluator and policies remain unchanged.

