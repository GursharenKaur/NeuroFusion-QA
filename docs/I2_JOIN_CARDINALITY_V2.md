# V2 I2 — configurable join cardinality

Implementation convention (draft, to be frozen before V2 benchmark generation):
the external policy, not a potentially corrupted manifest row, specifies expected
cardinality and minimum participation. A degree counts distinct opposite endpoints
that resolve to exactly one manifest row. All input rows are retained and duplicate
edges are reported separately. A one-to-many graph has no maximum degree on its
left and a maximum of one on its right; many-to-one reverses these limits.

The default policy for the two pinned datasets is:

| Relationship | Left to right | Minimum left | Minimum right | Rationale |
|---|---|---:|---:|---|
| Participant → acquisition | 1:N | 0 | 1 | Metadata-only subjects and missing modalities are legitimate. |
| Acquisition → file reference | N:M | 0 | 0 | Shared companion files can be legitimate; references still require resolution. |
| Acquisition → anchor file reference | 1:1 | 1 | 0 | Logical acquisition adapter materializes one anchor reference per acquisition; derivative/companion references need not be anchors. |
| EEG → MRI pairing | 1:N | 0 | 0 | Within the chosen candidate pairing policy, EEG may pair with AP and PA MRI; each MRI has at most one EEG partner. Missing modalities/pairs are allowed. |
| Participant → derivative | 1:N | 0 | 1 | Optional derivative populations; multiple derivatives from a single participant are legitimate. |

The anchor filter uses the adapter's `file_role=anchor` convention. This rule
validates the representation, not the existence or content of the downloaded file.
The pairing rule is for the single current candidate-pairing policy. Its optional
minima do not require every eligible recording to be paired. A different scientific
pairing policy (e.g. many EEG runs to one MRI) requires an explicitly revised external
policy, not a changed row declaration. I3 handles independent identity and
session/task eligibility; I2 cannot distinguish a well-shaped incorrect permutation.
I4 handles parent lineage, distinct processing configurations and duplicate content.

Findings include the rule, relationship name, table, record identifiers, zero-based
data-row indices, status and evidence. The relationship name is part of the finding
identity in evaluation. One mutation may violate multiple independently configured
rules (e.g. duplicate anchor edges and duplicate acquisition-file edges).
A confirmed violation is emitted for missing/dangling references, duplicates,
policy conflicts, excess degree or missing required participation. Ambiguous
references and lower bounds affected by unresolved references are unverifiable.
A result with no I2 findings means no violations or unverifiable cases were
reported under the configured checks, not that every possible join is valid.
There are no success findings for each valid edge; future evaluation should use
explicit populations to compute valid/unverifiable denominators.

The generic engine supports one-to-one, one-to-many, many-to-one and many-to-many,
endpoint minima, edge filters and external declaration checks. Each rule covers
one graph per invocation. It does not infer arbitrary analysis-specific join
contexts; different contexts must be separated or given explicit policies.
Header-only table contracts are validated by the manifest loader; I2 explicitly
rejects missing tables and policy columns absent from nonempty tables.
Generic primary-key and foreign-key validation remains a conventional baseline;
I2 partly overlaps it and should not be claimed as entirely novel.
The CLI records the SHA-256 of the exact policy bytes used.
