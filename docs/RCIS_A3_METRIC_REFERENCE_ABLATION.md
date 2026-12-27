# RCIS revision — A3 independent metric-population reference

## Scope and impact on the original evaluation

The original auditor, configuration, generators, evaluator, and saved experiments
are not modified. This is a paired, I6-only evidence-withholding intervention
against the original auditor freeze
`35cd181b01c4ba536cc9df528d69a0a7d5ea55ee`. The original E5 execution was
performed using its separately committed harness
`610d404245c9cbabcf2cee1ecd79d5ba593e1760`. Do not pool these reanalyses as
independent new corruption configurations or replace original benchmark results.

Formal cohort (173 configurations): all 100 E2 clean controls, all 40 C6
configurations from the original 100-job E3B withheld-evidence benchmark, and
all 33 E5 cases (five each from six combined-fault strata and three clean).
E3B C4/C5 are consciously outside the targeted I6 intervention. E5 includes the
I6-negative nonmetric fault strata as well as C5+C6 and coordinated omission.
The last stratum is particularly important: simultaneous omission from candidate
population, prediction membership and reported denominator may leave them
internally consistent. The independent reference is not the fault oracle.

Two arms per configuration use the **same** frozen I6 function, candidate
manifest, prediction membership and metric policy. Only the independent
reference argument changes, from its original loaded tables to None.
The full-reference arm must reproduce every original I6 finding exactly
(including evidence and localization) and match the saved policy, reference and
prediction digests before a pair is scored. Both arms are executed without
loading the original injected truth into the auditing function. Afterwards the
original truth is projected to I6; the positive oracle is identical across arms.
The ablated arm's complete-unverifiable truth flag is false because the original
oracle does not enumerate the new abstentions.

An internally contradictory denominator can remain a confirmed violation even
without independent evidence. A coherent but incomplete population may become
unverifiable. Loss of confirmed detection **relative to the full-reference
positive oracle** does not imply that abstention is an incorrect decision.
"Valid relationship" means the configured evidence checks were satisfied, not
that an analysis or its scientific conclusions are valid. NA is not counted as
applicable. Counts are emitted I6 rule/context groups, not unique patients.
Missing-sample locations are preserved separately from observed row locations;
their loss counts are rule/context-localization events, not unique samples.
Record-localization TP/FP/FN use the original evaluator's identity rules. Counts
are summed across configurations. A rule can retain confirmed status while
losing some localization. Status transitions and both localization levels are
therefore reported separately.

The E3B dataset labels refer to the injection scope, not record-level dataset
attribution. E2/E5 are synthetic analytical fixtures, and E3B uses generated
analytical memberships on real inventories. This is not a demonstration of a
real model's predictions or independent clinical validation.

## Execution

Run from the repository root with the environment activated after committing
the additive runner, test and documentation. Formal mode requires a clean
revision descended from the freeze and byte-identical original tracked source,
config and scripts. It binds the exact generation and execution indexes, job
identity, original audit and truth hashes, and immutable/case input hashes.
The original E2/E3B executions must be at the freeze and E5 at its original
harness. The declared selection is validated before creating output. Never
overwrite or delete original outputs, and choose a fresh A3 output directory if
a previous run already exists.

```powershell
python -m unittest discover -s tests -p test_metric_reference_ablation_v2.py -v
python -m pytest -q
$freeze = git rev-parse "identityguard-v2-evaluation-freeze-20261221^{commit}"
python scripts/run_metric_reference_ablation_v2.py --mode formal --frozen-commit $freeze `
  --input E2 outputs/e2_formal_bundle_v2 outputs/e2_formal_run_v2/jobs_index.json `
  --input E3B outputs/e3_analytical_formal_withheld_bundle_v2 outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json `
  --input E5 outputs/e5_formal_bundle_v2_retry1 outputs/e5_formal_run_v2/jobs_index.json `
  --output-root outputs/rcis_ablation_a3_v2
```

Files in the new output root:
- jobs_index.json: all planned pairs, successful/failed status, original source
  and input index digests, per-job result, and output hashes.
- audits/BENCHMARK/EXPERIMENT_ID/{full_reference,reference_withheld,comparison}.json:
  exact emitted I6 findings, input digests, truth-relative scores, missing sample
  IDs and transitions, core I6 times and mutation metadata.
- summary.json: scheduled/verified/failed counts, full and withheld outcomes,
  applicable groups, decided fraction, findings by rule, localization scores,
  status transitions and lost missing-sample rule/context locations; breakdowns
  by benchmark, family, configuration dataset and E3B variant/requested severity.

Each pair's elapsed time includes I/O, loading, hash verification, auditing and
scoring; per-arm timing measures the I6 audit call only. It is not end-to-end
dataset processing time. Original artifacts are read-only; unresolved failures
remain in the denominator of scheduled pairs and prevent a successful exit.
Only verified pairs contribute to score summaries. A run with failures must
not be presented as complete. Formal results require all 173 pairs verified,
and cannot be inferred from development checks.

Development mode exists solely for test/smoke bundles and does not require the
formal Git provenance. Eight focused regression tests cover abstention,
retained inconsistent counts, coordinated omission, exact finding reproduction,
unchanged truth, context matching, failed-pair accounting, and index binding.
