# A1 — explicit identity evidence and independent original-pair review

## Impact on existing results

The original frozen I3 auditor, original 412 candidate pair relationships,
previous corruption benchmarks and saved results are unchanged. A1 is a new
matched, evidence-withholding experiment on a reviewed subset of the **original**
PEARL-Neuro relationships. It is not retrospective approval of the prior C4
withheld-evidence benchmark. No biological identity, simultaneous acquisition,
or actual correspondence beyond independently reviewed dataset-record evidence
is asserted. A human review is a recorded external trust decision, not a
cryptographic signature or proof of biological identity. If independent
relationship-specific evidence is insufficient, abstain.

## Prepare the review packet before new corruption generation

The additive runner uses the previously saved E3B pristine manifest and
pairing-evidence artifact, verifies the formal generation/execution index
binding and immutable hashes, then re-extracts candidate assertions from the
pinned, local ds004796 Git snapshot (1.1.0,
43d5135ee242c4bb112274b9364eb4eb6e7ec69c). Re-extraction must exactly match
the previously saved assertions. The worksheet contains a fixed SHA-256
ranked sample of up to 12 original pair rows per task/MRI-direction stratum.
It does not use corruption or audit outcomes to select cases. Selection is
deterministic, not a statistically representative sample of all biomedical
datasets. There are zero approvals in the packet. Source inventory exports
include deidentified participant labels, acquisition paths and scope
metadata; no signal content or demographic columns are needed.

```powershell
python scripts/prepare_pairing_review_v2.py prepare `
  --bundle outputs/e3_analytical_formal_withheld_bundle_v2 `
  --original-index outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json `
  --dataset-repo "C:\Users\DELL\Downloads\IdentityGuard-Datasets\ds004796" `
  --output-dir outputs/rcis_pair_review_packet_v2
```

The independent reviewer (e.g. a second author who has not generated the
pairing corruptions, or qualified independent reviewer) must look at the pinned
original source records and acquisition protocol, rather than simply accept
the exported labels. Provide the packet, including REVIEW_INSTRUCTIONS.md.
The completed worksheet must retain each sample, record separate explicit
left/right/pair decisions (approve/reject/unverifiable), source references
and rationale. Shared assertions require consistent human decisions. The
reviewer must identify themself and record the actual review date and method.
The automated materialization does not perform or invent a review. Do not
sign on behalf of a reviewer; if nobody can independently perform the review,
the formal experiment remains pending.

## After the independent review

Store the reviewer-returned TSV separately, preserving the original packet.
Only then run the conversion below. Use actual reviewer-provided values.

```powershell
$reviewer = Read-Host "Actual independent reviewer name or recorded identifier"
$reviewDate = Read-Host "Actual review date (YYYY-MM-DD)"
$reviewMethod = Read-Host "Actual reviewer-described method"
python scripts/prepare_pairing_review_v2.py finalize `
  --packet-dir outputs/rcis_pair_review_packet_v2 `
  --decisions outputs/rcis_pair_review_completed.tsv `
  --output-dir outputs/rcis_pair_review_decisions_v2 `
  --reviewer $reviewer --review-date $reviewDate --review-method $reviewMethod
```

The original worksheet is re-derived before conversion. Missing/changed rows,
blank/invalid decisions, inconsistent shared endpoint approvals and pair
approval without two explicit endpoint approvals are rejected. Review
summary records all outcomes and exact hashes. No substitute pairs are
silently introduced. Insufficient approved pairs is a reported blocker, not
a reason to fabricate approvals. The existing A1 runner also requires
distinct feasible permutations; any failures remain visible.

Only when the reviewer-supported cohort is adequate and the summary is
ready, execute the already-added A1 runner from a clean committed branch:

```powershell
$freeze = git rev-parse "identityguard-v2-evaluation-freeze-20261221^{commit}"
$bundle = "outputs/e3_analytical_formal_withheld_bundle_v2"
$review = "outputs/rcis_pair_review_decisions_v2"
python scripts/run_reviewed_pairing_coverage_v2.py `
  --manifest-dir "$bundle/pristine" --schema "$bundle/config/schema.json" `
  --pairing-policy "$bundle/config/pairing_policy.json" `
  --pairing-evidence "$bundle/config/pairing_evidence.json" `
  --assertion-review "$review/assertion_review.json" `
  --pair-review "$review/pair_review.json" --frozen-commit $freeze `
  --output-root outputs/rcis_ablation_a1_v2
python scripts/summarize_reviewed_pairing_coverage_v2.py `
  --index outputs/rcis_ablation_a1_v2/execution_index.json `
  --output outputs/rcis_ablation_a1_v2_recount.json
```

Design: 20 original severity/seed configurations (four requested severities
times five seeds), nested independently reviewed assertion masks at 0, 25, 50,
75 and 100 percent, original/permuted matched graphs. The same masks are used
for a given job/level. Actual mutation severity, eligible and affected records,
actual retained assertion counts, all four statuses and correctness-specific
outcomes are reported per condition. The recount validates input/report/
mutation hashes, mask nesting/equality, target row identities, status matrix
and registry-level applicability. Failed jobs are excluded from the verified
assessment totals and retained in the scheduled denominator. Repeated pair
assessment occurrences are not independent participants. Registry N/A is
separate from the reviewed pair-row denominator. A reviewed incompatible right
owner can establish a contradiction even when EEG evidence is withheld;
the two endpoints need not both be available for confirmation.

Development tests use invented records only. They do not validate actual
PEARL-Neuro relationships or generate real approvals. Real review and results
remain pending until the independent human review and local execution.
