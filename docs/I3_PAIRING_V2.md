# I3: cross-modal pairing and independent identity evidence

The external pairing policy fixes namespace/version applicability, left/right
modalities, task compatibility and session compatibility. Pairing rows cannot
select a more permissive policy. PEARL-Neuro 1.1.0 permits EEG-to-MRI pairing
with equal tasks and separate acquisition sessions; ds004504 1.0.9 is
not applicable to cross-modal pairing. I2 tests degree independently.

The evidence extractor reads committed BIDS anchors and participant IDs from
the pinned Git revision and checks the exact tag and dataset DOI. It does not
read the potentially corrupted audit manifests, benchmark fault labels, or raw
EEG/MRI content. Each assertion binds a version-specific acquisition ID and
source path to a dataset-scoped *record* identity, modality and BIDS entities.
This is evidence independent of the derived analytical pairing manifest, not
proof of biological identity, nor an independent validation of possible errors
already present in the upstream dataset metadata. The current extractor handles
BrainVision EEG anchors and fMRI BOLD NIfTI anchors; new acquisition formats
require an adapter. Cross-dataset or cross-version person equivalence is not
inferred. Such a claim would require separately documented authoritative mappings.

## Status semantics

One I3.cross_modal_pairing result per pairing row, even if several constraints
are violated. A confirmed violation means an explicit external compatibility
constraint is contradicted, or reviewed source identity evidence contradicts
the relationship. Reported reason codes distinguish those cases.
Manifest owner strings by themselves do not prove or disprove identity.
Without trusted evidence, otherwise compatible pairings are unverifiable
(including when the manifest's participant labels disagree). Missing/ambiguous
endpoints may also make the relationship unverifiable; I2 reports reference
integrity separately. A valid relationship requires both endpoints' independent
evidence to have been reviewed, bindings to match, and all configured constraints
to pass. A dataset-level not_applicable result records the EEG-only scope;
it is not a pair-level test outcome. A declared pairing in that scope is a
policy violation.

## Evidence review protocol

Generate candidate evidence once, retain the exact file and its hash, and
provide it to the reviewer with the pinned source metadata, publication, and
policy. The candidate is never trusted merely because the audit manifest
asserts approval. Reviewers should assess the cited source and path/participant
bindings, record the method and actual scope of review, and approve only the
assertions they have sufficient basis to endorse. Keep unresolved assertions
unapproved. The review may approve a representative subset; this does not
automatically approve the unreviewed remainder. Use only real approvals.
The approval record is a local trust decision, not a digital signature.

The optional review JSON must contain the exact candidate artifact SHA-256,
reviewer identifier, actual date, method and a list of approved assertion IDs.
Illustrative shape ONLY (not an approval):

```json
{
  "review_version": "1.0",
  "evidence_sha256": "REPLACE_WITH_EXACT_CANDIDATE_FILE_SHA256",
  "reviewer": "ACTUAL_REVIEWER_IDENTIFIER",
  "review_date": "YYYY-MM-DD",
  "review_method": "ACTUAL_REVIEW_METHOD_AND_SCOPE",
  "approved_assertion_ids": []
}
```

An empty list approves nothing. Do not populate it automatically. Provide
review only when genuine review occurred. The CLI rejects mismatched hashes and
unknown/duplicate approval IDs; it records policy, evidence and review digests.
A file of synthetic fixture evidence can be used in controlled experiments if
explicitly labeled as such and independently generated from pre-corruption source
membership. Hidden expected findings must never be passed to I3.

When running the same corrupted manifest with evidence removed, omit both
--pairing-evidence and --pairing-review; keep the pairing policy fixed.
In evaluating a permutation, use independently supported ownership assertions
from before mutation (where reviewed), not a list of expected incorrect pairs.
Record confirmed violations separately from unverifiable or valid outcomes.
The CLI finding_count includes all statuses; confirmed_violation_count alone
counts confirmed findings. I3 rates use the declared pair population as the
denominator, excluding the dataset-level N/A row. No unpaired-record obligation
is implied by I3. The clinical source content and raw hashes remain unverified.
