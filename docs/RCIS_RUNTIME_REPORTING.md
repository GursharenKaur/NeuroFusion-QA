# Priority 1.9 — Separate core auditing and end-to-end runtime

This is a read-only verification and reporting step. It does not launch an
audit, dataset retrieval, model, external tool or E6 measurement. It uses
recorded timing boundaries, not the elapsed time of the recount. The
original frozen implementation at
35cd181b01c4ba536cc9df528d69a0a7d5ea55ee and existing evaluation remain
unchanged.

## E6 synthetic CPU scalability

Use the completed formal scheduling index, the original aggregation,
per-size build reports, hash-bound inputs and per-repetition measurements/
JSONL findings. Verify the original E6 harness is unchanged, applicable
configuration files match recorded hashes, the entire 25-job schedule is
retained, actual loaded manifest row counts match the construction report,
and every completed run's stored findings/hash/status counts agree with the
clean workload. Recalculate medians, inclusive quartiles and min/max among
completed verified measurements; keep all original blocked, stopped, failed
and not-attempted states and reasons. No missing measurement becomes zero.
A planned row count is not a measured workload.

Report three timing scopes separately:

1. **Core auditing wall seconds (I1–I6)**: already-loaded tables and
   evidence, all six rules/families, including in-memory accumulation of
   findings. It excludes construction, load, input hashing and JSONL output.
2. **Audit worker wall seconds**: enclosing measured subprocess duration,
   including overhead, candidate load, policy/evidence/reference/contribution
   loading and internal hashing, pre/post input hash verification, core
   auditing and finding serialization. The observed monitor/poll/startup
   overhead is not assigned to individual measured phases. Per-family core
   timings, CPU time, throughput and process-peak RSS remain separately
   reported. RSS is not incremental allocation within the core timer.
3. **Fixture construction/setup**: one separate build process per size
   (constructor, structural checks, export and input hash verification).
   The sum of one build wall interval and one audit-worker wall interval is
   reported explicitly as a *sum* of measurements, not a separately timed
   end-to-end fresh construction for every repetition. The build plus sum
   of completed worker durations similarly excludes gaps and unsuccessful
   workers and is not total session elapsed wall time. No additional raw
   clinical file retrieval is represented by this synthetic workload.

The E6 protocol schedule is 100/1,000/10,000/100,000/1,000,000 nominal
candidate rows, five repetitions each. Actual feasible counts from the
constructor are 179/991/10,010/99,997/1,000,012; only sizes with completed
builds are reported as materialized. The schedule may finish with unattempted
jobs due to resource/scope bounds; no inference that an unattempted larger
workload failed. The formal laptop records, not sandbox-development timings,
support the paper. Scaling evidence pertains to this clean balanced
synthetic graph workload; avoid a general worst-case complexity claim.

## Existing original E2/E3/E5 measurements

The original jobs_index files record enclosing job wall time, including
input verification, CLI invocation and output. These do not separately
instrument the individual frozen auditor core; label them as job elapsed
time, not core timings. Bind job populations to the verified stratified
report and original index hashes. Keep their different workload scopes
separate. No timing from the revision's artifact recount is substituted.

## Real EEG workflow

The verified actual EEG QC workflow contains retrieval and input verification,
actual embedded-signal QC and construction of new analytical artifacts,
auditor subprocesses and separate direct core timing repeats. Report the
observed workflow's elapsed wall time through its core timing repeat and
the complete experiment wall time for all five cases. The observed total
includes the two published derivative downloads and re-verification, whereas
already-materialized raw source inputs are reused. Each case also reports
CLI wall and separately repeated I1–I6 core timing verified against CLI
findings. The core timing repeat is **not** a nested timer inside CLI wall:
do not subtract it to claim exact CLI I/O overhead. Do not present
the all-five-case total as the observed workflow's single execution time.

## E4 external tools

Report original external-tool invocation durations and enclosing E4 elapsed
durations separately. The latter includes verified disposable copy creation,
mutation and parsing but is recorded before final copy cleanup. Match the
time values to the original execution indexes through the already-verified
complementary report. Do not rank E4 external-tool invocation times against
IdentityGuard core time: raw BIDS file validation/grouping and analytical
manifest auditing have different work, input, and output scope.

## Execution and limitations

Run scripts/report_runtime_rcis_v2.py with the E6 formal output root,
verified stratified results JSON, verified complementary coverage JSON, and
real EEG workflow root. Use a new output JSON outside original run roots.
All times remain seconds; report medians and IQR/replicate counts, actual
candidate rows, and memory separately. The existing runner retained
measurement files/index/summary and hashes for input/finding bytes; the
report verifies consistency and calculates report digests now. It cannot
retrospectively prove elapsed time independently of the original recorded
instrumentation, nor establish a common wall-clock start/end across separate
processes. No existing experimental result requires reevaluation due to this
reporting-only addition. A new workload, timing definition, hardware or
revised default audit implementation would require separately versioned
measurements.
