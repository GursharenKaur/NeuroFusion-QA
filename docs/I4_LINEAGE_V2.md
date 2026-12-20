# I4: source integrity and derivative lineage

The audit produces one I4.source_integrity outcome per acquisition row and
one I4.derivative_lineage outcome per derivative row. The latter verifies
explicit parent declarations, references, processing provenance, physical
output identity, and acyclic ancestry. Parent IDs may identify acquisitions
or earlier derivative records. Candidate parents never become declared parents
automatically. For the current manifest representation, declared_parent_ids
and parent_source_ids are treated as alternative explicit parent ID lists;
when both are populated they must agree. A parent is not a participant ID
or a file reference ID. All input manifests are preserved.

The default policy covers participant-scoped derivatives. A parent belonging
to another participant or version-specific record scope conflicts with that
contract. Group-level cross-participant outputs require a separately stated
workflow and policy. The current implementation does not independently validate
arbitrary scientific processing recipes, execute pipelines, or prove that an
artifact was actually produced by the declared workflow.

## Processing provenance convention

The existing processing_configuration column is a JSON object, with a
nonempty pipeline identity and a parameters object. The pipeline_version
column separately records the version. To avoid breaking the draft manifest
schema, the configuration object also carries parent hash declarations and
an optional logical output selector. Example (fictional structure, replace
all identifiers/digests with real evidence or explicitly labeled fixture data):

```json
{
  "pipeline": "example-pipeline",
  "parameters": {"window_samples": 256},
  "output_selector": {"kind": "sample_interval", "start": 0, "stop": 256},
  "parent_hashes": {
    "PARENT_ACQUISITION_ID": [
      {"file_ref_id": "PARENT_FILE_REFERENCE_ID", "sha256": "ACTUAL_SHA256"}
    ]
  }
}
```

The supported selectors are whole_file (default for file-level inventory
rows), sample_interval (zero-based inclusive start, exclusive stop, nonnegative
integer bounds), and item (nonempty logical key). Distinct selectors into one
physical file, overlapping windows, multiple parent-linked derivatives, and
processing runs with separately identified outputs are legitimate. Reusing
the same dataset/version/path and selector as two derivative output units is
prohibited under the current manifest identity contract. This does not imply
that a whole recording and its separately selected windows are independent
evaluation observations; I5 and I6 must check that.

Parent hashes bind exact source file-reference IDs to SHA-256 values. A
BrainVision acquisition may require its anchor and companion files; to verify
the declared lineage against the supplied hash evidence, every linked parent
file must be covered. Missing, unavailable, or unverified evidence is recorded
as unverifiable. A digest disagreement can confirm inconsistent declarations
even when neither declaration proves the actual bytes. The acquisition
source_hash claim refers to its anchor file and derivative_hash to its output
file; the auditor never compares an EEG header digest to a signal-file digest.
This manifest-level audit does not hash any medical files. A file digest is
considered content-verified only when supported by the configured verified
status and a usable SHA-256; future raw retrieval must actually compute and
record hashes. Synthetic verified statuses are only for explicitly labeled
fixtures with known generated content. The default verified status vocabulary
is a V2 implementation convention, not a claimed OpenNeuro standard.

## Repeated content and identity

Identical signal digests across distinct participant records require review by
default, whether the digest was declared or verified. EEG header or event
metadata are not treated as participant signal content. For controlled workflows
with a predeclared prohibition on identical verified participant-specific
signal content within a dataset version, the external policy may select
prohibit_verified_within_version. A confirmed result then means that the
content-reuse rule is violated, not that a biological identity or wrong
participant assignment is proven by a hash. Declared-only digests cannot
confirm that content-reuse rule. The same content across versions or datasets
does not establish equivalence or independence. Equal whole-derivative
digests across participant records require review; equal bytes from legitimate
distinct processing outputs for one participant are not automatically errors.
Hashes of shared containers are not hashes of individual logical windows.

Cycle detection is iterative and identifies only members of a cycle as
confirmed cycle violations. Descendants of unverified or contradicted
derivative lineage are marked unverifiable, rather than misidentified as cycle
members. Unverified parent source integrity similarly prevents claiming
verified descendant lineage.

For the pinned metadata-only dataset inventory, no retrieved content hashes
were supplied. Therefore the expected source outcome is unverifiable, not
corrupt; ds004504 candidate links and non-declared processing provenance
also remain unverifiable until sufficient evidence is available. Do not fill
these fields from guesses or copy an annex digest into a verified field.
Report separate source-integrity and derivative-lineage populations to avoid
misinterpreting one as the other. The raw-data content retrieval experiment
and independent provenance evidence review are distinct from this audit.
