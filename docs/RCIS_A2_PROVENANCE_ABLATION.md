# RCIS revision — A2 provenance traversal

## Scientific scope and protection of the original implementation

A2 distinguishes traversal of declared derivative ancestry from ordinary local
integrity and split checks. The frozen full I4 and I5 functions are executed
without modification. The separate experiment generates one-hop variants by
substituting exactly two bounded function-source blocks from the pinned
functions. Both normalized function source SHA-256 digests must match the
original freeze. The transformed sources and their hashes are saved in the
new experiment output. The substitution operates on trusted repository source
only, not on dataset text. No original source file, policy, truth or output is
rewritten, and the main audit entry point never uses these variants.

I4 one-hop: preserve source and derivative file/hash checks, immediate parent
resolution and owner checks, direct provenance constraints and whole-graph cycle
detection. Snapshot direct bad states, propagate them only to immediate children,
and explicitly abstain on deeper upstream traversal. This preserves direct
confirmed violations; an unresolved ancestor does not automatically confirm a
violation in its descendants. Full I4 identifies upstream-unverified reason
events beyond the immediate child; one-hop I4 may still abstain with a
traversal-limited reason, rather than falsely asserting full lineage validity.

I5 one-hop: protect the explicitly named derivative, immediate declared derivative
parents, and directly declared acquisition parents. Do not recursively expand
a derivative parent's acquisition roots, deeper ancestors, or their owners.
Mark transitive traversal not performed as unverifiable wherever an immediate
derivative parent exists. Keep participant overlap (when enabled), approved
equivalence, candidate handling, direct owner and reference checks, cycle
detection, split roles, contexts, content/output policies, and applicable
overlap grouping unchanged. No new evidence is invented. The contrast is
one-hop vs recursive declared ancestry, **not** "all graph operations off."

## Targeted diagnostic design

The existing benchmarks may have zero explicit derivative-to-derivative
edges. Therefore they cannot alone establish the incremental contribution of
recursive traversal. The additional deterministic topology probes comprise the
cross product of depths 1--4 (counting the edges from terminal derivative to raw
acquisition, inclusive) and six scenarios, 24 probes total:

- independent source: train acquisition a1, candidate derivative from a2;
- shared source: train a1, candidate derivative from a1;
- shared ancestor: train derivative d1, test terminal derivative;
- withheld independent: underlying root a2, root's explicit declaration withheld;
- withheld shared: underlying root a1, root's explicit declaration withheld;
- upstream hash conflict: wrong declared parent hash at root derivative, actual
  source relationship independent.

The two sources belong to one synthetic participant. A source/derivative
independence policy deliberately disables subject independence and verified
content independence so the provenance-specific contribution is not masked by
an already sufficient subject-level constraint. Both arms receive exactly this
same policy. A separate regression test confirms subject overlap is still
enforced when it is enabled. This is a focused synthetic diagnostic, not a
representative dataset or real signal-processing experiment. Synthetic hashes
are test values, not actual biomedical file hashes.

Each case's candidate, policy, expected full outcomes, hidden underlying source,
and edits are written and hashed before running either arm. Auditing does not
read the expected statuses. After executing both arms, a full-reference truth
gate checks every derivative status, source controls, expected I5 rule groups,
and both affected membership IDs/physical row indices. Detailed reports
preserve all emitted statuses and reasons, including mixtures of confirmation
and abstention. The per-probe I5 summary uses precedence confirmed > unverifiable
> valid > not applicable; it is not a count of all emitted findings. Counts of
confirmed overlap groups and upstream reason events are not unique people,
files, or independent configurations. Development observations from these same
deterministic probes cannot be treated as a separate validation set.

## Original evaluated cohort census and impact

Census all 353 original E2/E3A/E3B/E5 configurations using the saved generation
and execution indexes and verified input, truth and original audit digests.
Count only uniquely resolved declared edges; candidate-only parent suggestions
are counted separately, never treated as established lineage. I4 still inspects
declared edges when aliases conflict; I5 does not accept conflicting lists.
The census records both edge counts and affected derivative membership counts.
Totals sum occurrences across configurations, not unique dataset records.

If any configuration has a resolved derivative-to-derivative edge, execute
both arms on that configuration with unchanged original policy and evidence;
verify the entire full I4/I5 findings against the saved original first.
Only two set-derived digest list fields are normalized for order; no other
evidence is removed or ignored by this reproduction gate. Reuse original
positive truth projected to I4/I5, and retain any confirmed losses relative
to that oracle. For no-edge configurations the bounded source intervention
has no opportunity to change outcomes; these are censused, not described as
new matched executions. Any failures are preserved and invalidate a complete
formal result. If all original configurations have zero edges, the original
headline detection cannot be attributed to recursive provenance traversal and
the new synthetic probes are the separate evidence for that capability.

## Execution

Requires the committed A3 harness and initial RCIS revision, a clean Git
worktree descended from the original freeze, and the existing formal bundles.
Never overwrite the frozen results. A fresh output directory is required.

```powershell
python -m unittest discover -s tests -p test_provenance_ablation_v2.py -v
python -m pytest -q
$freeze = git rev-parse "identityguard-v2-evaluation-freeze-20261221^{commit}"
python scripts/run_provenance_ablation_v2.py --mode formal --frozen-commit $freeze `
  --input E2 outputs/e2_formal_bundle_v2 outputs/e2_formal_run_v2/jobs_index.json `
  --input E3A outputs/e3_inventory_formal_bundle_v2 outputs/e3_inventory_formal_run_v2/jobs_index.json `
  --input E3B outputs/e3_analytical_formal_withheld_bundle_v2 outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json `
  --input E5 outputs/e5_formal_bundle_v2_retry1 outputs/e5_formal_run_v2/jobs_index.json `
  --output-root outputs/rcis_ablation_a2_v2
```

Expect original scheduled = 353 and synthetic scheduled = 24; results must be
verified with zero failures before manuscript use. The output includes
jobs_index.json, summary.json, generated one-hop source functions,
synthetic/<experiment_id>/{candidate,split_policy,truth,full,one_hop}.json,
and matched/<benchmark>/<experiment_id>/{full,one_hop}.json for applicable prior
cases. The summary reports original census per benchmark, synthetic probe-level
counts, and detailed status/overlap/reason results per probe. If any matched
prior case is required, its scores and output hashes are saved in the jobs index.
No new model training or access to signal bytes is involved.
