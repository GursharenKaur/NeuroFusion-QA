# I5: evaluation-context split independence

The externally configured analysis IDs, allowed folds and split roles define the
evaluation contexts. per_fold treats each (analysis_id, fold) independently;
whole_analysis explicitly compares all allowed folds in an analysis. A listed
incompatible pair (e.g. train/test) is symmetric. Participant reuse across
different contexts is not automatically leakage. The split manifest alone
cannot declare a more permissive policy. Empty split populations are not
applicable, not evidence of independence; missing policy or missing configured
comparison populations are unverifiable.

The auditor groups record memberships by protected identity, then compares only
incompatible split labels inside each context. It reports the participating
membership IDs and zero-based row indices. Multiple membership rows for one
participant within one split are legitimate; duplicate membership IDs or
inconsistent explicit owner/source/derivative bindings are reported separately.
Different protected identity checks can localize overlapping sets of rows;
the evaluator must include the rule, analysis context and protected identity
when constructing the expected finding set.

## Participant identity and versioning

A version-specific participant record key is a declared record identity, not a
biological identifier. Identical local labels in different datasets do not
create identity equivalence. A same-dataset version change does not establish
independence either: incompatible splits mixing versions remain unverifiable
where equivalence coverage is incomplete, even for different labels. No
comprehensive version-crosswalk disjointness certificate is implemented.
Explicitly reviewed authoritative equivalence assertions are joined
transitively into identity components (persistent identity across approved
records). The optional external artifact and review must be separate from
corruption/expected-finding labels. The manifest participant_equivalence
table or an unreviewed external assertion can suggest a potential overlap,
but its self-declared review_status never authorizes equivalence.

An evidence artifact has the following illustrative structure, not actual evidence:

```json
{
  "evidence_version": "1.0",
  "origin": "ACTUAL_INDEPENDENT_MAPPING_SOURCE",
  "assertions": [
    {
      "equivalence_id": "EXAMPLE_ASSERTION_ID",
      "left_participant_record_key": "RECORD_A",
      "right_participant_record_key": "RECORD_B",
      "evidence_source": "AUTHORITATIVE_MAPPING_REFERENCE",
      "evidence_type": "authoritative_version_crosswalk"
    }
  ]
}
```

A separate approval record requires review_version 1.0, evidence_sha256 (the
exact file digest), reviewer, actual review_date (ISO date), review_method,
and explicitly enumerated approved_equivalence_ids. Supported approved
evidence types are authoritative_version_crosswalk,
authoritative_participant_crosswalk and documented_persistent_identity_mapping.
The type label and review metadata are not themselves proof of authenticity;
the reviewer must genuinely inspect the source. Hash or label similarity
alone cannot be approved as an equivalence type. Do not fabricate reviews.

## Source and derivative overlap

When configured, the auditor checks acquisition IDs, participant-specific signal
file-reference IDs, derivative IDs and scoped physical output path plus logical
selector. It follows only unambiguous declared derivative parent relationships
to source acquisitions and ancestor derivatives. Candidate parent links are
not promoted. Missing, ambiguous or cyclic ancestor information prevents a
claim of complete source independence. A repeated declared source or derivative
is an overlap of manifest relationships, not proof that actual pipeline bytes
came from that source. I4 checks the provenance declarations independently.

Distinct windows in a shared derivative container are not identical logical
outputs. They may still share a participant or root source and therefore violate
a subject/source-independent split. Shared EEG header/marker or arbitrary
metadata file references are not treated as participant signal overlap.
For an explicitly configured verified_content_independence constraint, verified
signal-source and whole-derivative digests can identify byte reuse across
incompatible splits without inferring person identity. A declared annex digest
or container hash for an individual logical window is insufficient.
Missing content verification is then reported as unverifiable.

The default fixture policies enable subject, source and derivative record-level
independence, but not byte-level independence, because the source inventory
contains no retrieved content. Any claim about actual content independence
must use the appropriate policy and evidence. I4 separately reports the missing
content verification. Per-derivative ancestry traversal is cached for reused
memberships; deeply nested graphs may require substantial closure storage.
Runtime and memory should be measured rather than inferred.

## Reproducible analytical fixture

build_split_fixtures_v2.py creates a new manifest directory by copying the
source TSVs, preserving source hashes in fixture_metadata.json and replacing
only the originally header-only splits.tsv in the copy. The independent
analysis policy fixes two analysis IDs, dataset scopes and five fold labels.
The builder selects participants with acquisitions, seeded shuffles the stable
record keys, assigns one test fold and one validation fold per person, and
uses remaining folds for training. All acquisition and available derivative
records are assigned to their participant's split, with one participant-level
membership as well. Metadata-only participants remain in the source manifest
but are excluded from the analytical fixture. The generated role of the
validation split is model_selection. No model or prediction is involved.

The source data remain unmodified; every added split row has
evidence_origin=generated_analytical_fixture. The fixture does not establish
independent real-data truth. The Alzheimer derivative candidates have no
declared lineage, so their derivative memberships are expected to remain
unverifiable with respect to source ancestry. This makes the fixture an
explicitly unresolved-evidence case, not a fully verified clean control.
The formal C5 benchmark will inject faults into separately copied fixtures
and evaluate against independent hidden expected findings.
