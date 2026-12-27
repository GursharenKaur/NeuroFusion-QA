# RCIS pre-submission revision: initial additive implementation

## Preservation gate

Original frozen auditor/evaluator commit: `35cd181b01c4ba536cc9df528d69a0a7d5ea55ee`.
Original source archive SHA-256:
`c1906bfddb05449669892f95975ab009df126e8a55d3760a26573acf8126ce50`.
Keep the original freeze tag, E5/E6 harness commits, all original generation bundles,
raw audits, truth, evaluation summaries and failed run logs. New files in this patch
do not edit any existing frozen file. Formal revised comparators verify that all
original tracked source/config/script files remain unchanged.

No new formal scientific result is provided in this patch. The formal corpora,
pinned local dataset snapshots, actual workflow artifacts, and reviewed identities
are not included in the available frozen source archive.

## 1. Enhanced conventional comparator and matched reporting

In PowerShell, from the current evaluated repository with a clean worktree, create
a separate revision branch and apply this additive patch. Do not reset the existing
branch to the earlier freeze; E5/E6 harness commits must stay available.

```powershell
git status --short
git branch --show-current
git rev-parse HEAD
git branch --list
git tag --list identityguard-v2-evaluation-freeze-20261221
git merge-base --is-ancestor 35cd181b01c4ba536cc9df528d69a0a7d5ea55ee HEAD
git switch -c feature/identityguard-bids-v2-rcis-revision
git apply --check <path-to-patch>
git apply <path-to-patch>
python -m unittest discover -s tests -p test_rcis_revision_initial.py -v
python -m pytest -q
git status --short
```

Review changes, then commit the new files before formal execution. Keep results in
new output paths. The comparator calls the exact frozen canonicalization function
and independently imposes a conventional grouped uniqueness constraint on distinct
raw labels in a versioned scope. It neither calls I1 nor uses truth or identity
evidence. All other conventional checks remain the original comparator's checks.

Run all three original formal bundles in the activated Python 3.11.9 environment:

```powershell
$freeze = "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee"
python scripts/run_enhanced_relational_baseline_v2.py --bundle outputs/e2_formal_bundle_v2 --output-root outputs/rcis_enhanced_e2 --frozen-commit $freeze
python scripts/run_enhanced_relational_baseline_v2.py --bundle outputs/e3_inventory_formal_bundle_v2 --output-root outputs/rcis_enhanced_e3a --frozen-commit $freeze
python scripts/run_enhanced_relational_baseline_v2.py --bundle outputs/e3_analytical_formal_withheld_bundle_v2 --output-root outputs/rcis_enhanced_e3b --frozen-commit $freeze
python scripts/evaluate_enhanced_relational_comparison_v2.py --pair outputs/rcis_enhanced_e2/jobs_index.json outputs/e2_formal_run_v2/jobs_index.json --pair outputs/rcis_enhanced_e3a/jobs_index.json outputs/e3_inventory_formal_run_v2/jobs_index.json --pair outputs/rcis_enhanced_e3b/jobs_index.json outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json --output outputs/rcis_enhanced_comparison.json
```

Report the original and enhanced baselines separately. Preserve counts of failed,
not applicable and withheld-evidence jobs, and distinguish changed/inserted target
rows from downstream localizations. Never infer biological identity from a candidate
equi-join. Do not predict that the comparator actually matches until it runs.

## 2. Raw finding recount (E2, E3A, E3B, E5)

```powershell
python scripts/report_assessment_status_v2.py --index E2 outputs/e2_formal_run_v2/jobs_index.json --index E3A outputs/e3_inventory_formal_run_v2/jobs_index.json --index E3B outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json --index E5 outputs/e5_formal_run_v2/jobs_index.json --output outputs/rcis_status_recount.json
```

The report rechecks each job's truth/audit hashes and counts raw finding objects,
verifies their embedded summaries, and groups by invariant, benchmark, dataset,
family and requested severity. It records actual severity, eligible and affected
counts where supplied, actual directly mutated row count, and non-completions.
It intentionally does not interpret non-emitted valid checks as assessed records.
The old rates are arithmetically consistent with consolidated counts:
151837/159349 and 167733/172526. This is not raw-output verification yet.

For the unmodified per-corpus inventories, collect both original audit reports and
verified source hashes separately. Combined-corpus N/A findings and observations
can be dataset-specific; a job's injected dataset does not prove every finding
belongs to that dataset. A separate record-resolved per-dataset audit/recount is
required for attribution of individual findings in combined manifests.

## 3. Independently reviewed pairing cohort

Before mutation generation, ask a reviewer to examine selected original EEG/MRI
relationships from the pinned PEARL-Neuro revision. Review against the original
acquisition paths, source metadata, published protocol and participant records,
not the generated corrupted candidate. Record task and MRI direction; select across
strata before observing audit outcomes, recording omissions/rejections and reasons.
This can establish dataset-record correspondence, not verified biological identity.

The existing assertion review must be an actual human-supplied decision tied to
the exact pairing-evidence bytes. In addition, maintain a separate pair-level review
with the following fields: review_version="1.0", reviewer, review_date (ISO date),
review_method, evidence_sha256, assertion_review_sha256, pairing_manifest_sha256
(the original pairings.tsv), approved_pair_ids (explicit independently verified
original pair IDs). Never copy all candidate IDs into the approved list automatically.
An empty or insufficient sample must be reported; it must not be presented as a
completed experiment.

Run `python scripts/run_reviewed_pairing_coverage_v2.py --help` and provide the
original combined inventory manifest directory, schema/policy, exact evidence
artifact and both independently produced reviews, a NEW output directory and
`--frozen-commit $freeze`. The manifest must comprise the original 412 candidate
pairs; do not provide a corrupted version.

The design uses distinct cardinality-preserving MRI endpoint permutations at the
original requested severities and seeds (subject to reviewed-cohort feasibility).
For each candidate, use the same deterministic nested subset of approved endpoint
assertions at 0, 25, 50, 75 and 100 percent on both original and permuted graphs.
The scoring unit is a reviewed original pair row per condition, not every
participant, and repeated conditions are not independent samples. Preserve failures
if the approved cohort cannot support distinct permutations. Report actual retained
assertion counts and actual affected pair counts, not idealized percentages.

Expected outcomes for the restricted mutation contract:
- Unchanged pair, both approved assertions available: valid.
- Mutated pair, incompatible reviewed MRI owner available: violation, even if the
  EEG endpoint is withheld.
- Unchanged pair with one/both assertions withheld: unverifiable.
- Mutated pair with MRI assertion withheld and no other contradiction: unverifiable.
- Non-applicable EEG-only dataset: report registry-level N/A separately from pair rows.
The frozen I3 auditor can independently confirm policy contradictions even when
identity evidence is missing; abstention does not override established violations.

## 4. Next experiments gated by original data and implementation review

- Explicit identity-evidence ablation: the matched approved-versus-withheld C4
  experiment above is one controlled ablation, not a comparison with a weaker
  canonicalization algorithm.
- Traversal ablation: keep direct parent checks, direct source memberships and
  all other checks intact; compare direct-only versus recursive source ancestry on
  targeted indirect-sharing and multi-hop lineage cases, including clean controls.
  Score rule/localization and abstention even if configuration-level alerts remain.
  Develop an independently versioned traversal variant; never edit the historical
  auditor or simply turn I4/I5 off and call that a traversal ablation.
- Population reconstruction ablation: run I6 with and without the independently
  reconstructed reference input, retaining candidate internal counts and joins.
  Include E5 coordinated omissions and matched controls. Score missing membership
  and denominator rule outcomes separately.
- Real workflow: inspect actual available EEG preprocessing artifacts, source
  manifests, split logs and prediction membership records. Published ds004504
  derivatives are actual processing artifacts, but E3 split and prediction-membership
  fixtures are generated, not observed analytical predictions. If real split or
  prediction membership logs are unavailable, label those checks unverifiable/not
  applicable as appropriate. Do not train a classifier or present generated windows
  as actual pipeline outputs.
- Evidence model: distinguish independent trusted evidence, candidate declarations,
  missing/unapproved assertions, conflicting authoritative inputs, and structural
  contradictions. The frozen parser rejects duplicate evidence identities and
  invalid binding; do not relabel rejected artifacts as clean. A future policy that
  accepts contradictory authoritative assertions must define explicit conflict
  semantics, and rerun affected I3/I5 tests and benchmarks if auditor logic changes.
- Configurable normalization/equivalence/version tests: add alternate policies as
  an explicit prospective variant, document exact configurations and rerun I1/I3/I5
  if rules or key semantics change.
- External comparison: same version-pinned workflow scenarios and as-applicable
  capability matrix, not forced common accuracy score. CuBIDS uses BIDS Validator
  for validation. Unsupported semantic/analytical checks are N/A, not missed faults.
- End-to-end time: measure per-run wall time including explicit named stages and
  report construction separately if outside the run. Do not sum separately reported
  medians or extrapolate the stopped million-row attempt.
- E1: retain 600 legacy V1 reproduction configurations and legacy score definitions
  separately; not pooled with V2. Later headline tables must be generated from
  verified artifacts with frozen commit and exact denominator traceability.
- Manuscript only after experiments: finalize independent review methods and
  limitations, paper title/abstract, architecture/evidence example, related work,
  artifact availability, page budget, and official submission/anonymization rules.
  No claims about results or reviewers before evidence.

## Development checks performed on recovered frozen archive

Python 3.12 scratch environment (not the official Python 3.11.9 environment):
nine new standard-library unittest tests passed, including a synthetic frozen-I3
partial evidence exercise. Five synthetic development clean profiles were generated,
audited, evaluated by the enhanced comparator, matched, and raw findings recounted
successfully. These are smoke/development checks, not formal E2/E3/E5 results.
Full original regression suite and the formal revised experiments remain to be run
on the original environment. The frozen archive and original code were not changed.
