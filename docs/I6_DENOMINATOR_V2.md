# I6: denominator traceability

The metric policy is an external configuration specifying evaluation populations,
selected analysis, split, role, folds, unit kind, eligibility, fold aggregation
and metric definitions. The auditor reconstructs the expected population from an
independent unmodified reference directory containing participants.tsv,
acquisitions.tsv, derivatives.tsv and splits.tsv. It does not read metric
population records, reported denominators, prediction memberships, or hidden
expected violation labels from that reference directory. The CLI prevents
using the audited directory itself as the independent reference. Each of the
four input SHA-256 digests is recorded and, if the I5 fixture metadata is
present, compared with the preserved split and source inventory hashes.

The reference represents the declared evaluation selection, not proof of
biological identity or clinical correctness. Its provenance and reviewer
acceptance must be documented. In these generated fixtures the independent
reference is the pre-metric, deterministic I5 split fixture. Formal corruption
experiments preserve this reference and mutate only copied audit inputs.

## Unit and population conventions

- participant counts selected version-specific participant record keys.
- acquisition counts selected acquisition IDs, with optional modality eligibility.
- derivative counts selected derivative IDs; I4 and I5 independently assess
  missing parent lineage and split independence.
- synthetic_window creates explicitly fictional logical window-slot membership
  IDs from selected eligible source acquisition IDs and a configured number
  of slots. These are not EEG samples, real windows, derivatives, spectrograms,
  predictions, labels, or clinical measures.

unique_unit pools across configured folds with a stable unit identity;
fold_unit counts a separate occurrence per selected fold. The latter is not
a count of independent participants. Participant-record counts must not be
reported as counts of independent biological persons across datasets or
versions without the requisite equivalence and independence evidence.
Different population definitions can yield different valid denominators.
The draft population table has no population_id column, so each
(analysis_id, aggregation_level) pair identifies exactly one external
population definition; multiple metrics may share that population. If two
metrics at the same aggregation level require different selection policies,
they need distinct analysis IDs or a future schema extension.

The population manifest records all candidate units selected by the policy
with included/excluded status; explicit participant exclusions and
acquisition-modality filters are independent of claimed inclusion flags.
For synthetic-window populations, noneligible modality records produce no
slots. The prediction membership is a separately validated TSV sidecar with
prediction_id, metric_id, population_id, analysis_id, participant_record_key,
sample_id, evaluation_folds (JSON array), and evidence_origin. It is not a
twelfth table in the original structural schema. The fixture builder only
records membership; it does not train models or generate clinical predictions.

The fixture builder uses an inventory-oriented selection path, rather than
calling the auditor's expected-population reconstruction. Stable sample
identity conventions and the external policy are shared. Independent
validation of the generated reference and representative cases remains
necessary before publication.

## Outcomes and localization

I6 produces a population_traceability outcome per configured population,
prediction_traceability per metric, and denominator_traceability per metric.
It detects duplicate/missing/unexpected units, incorrect owner/fold mappings,
inclusion conflicts, duplicate prediction memberships, invalid reported
denominators, and discrepancies with the configured aggregation policy. Both
observed unique counts and the independently expected included count are
reported; equality of counts does not establish equality of membership sets.
An outcome with missing observed rows lists their expected sample IDs as
missing_sample_ids in evidence, since those rows have no observed indices.
Affected existing rows are localized by their original record IDs and
zero-based row indices. Multiple violations may follow one injected fault;
the evaluation protocol must account for that intentionally.

Missing independent reference or prediction artifact produces unverifiable
outcomes unless another observable contradiction is independently confirmed.
An explicitly supplied empty prediction artifact is distinct from a missing
artifact. A pair of completely empty metric manifests with no prediction
population is not applicable. An unknown policy is unverifiable; malformed
or inconsistent independent selection references fail explicitly rather than
being silently deduplicated. The audit does not calculate clinical metrics.

## Default fixture populations

Both analysis scopes use pooled unique test units across the five existing
folds. PEARL uses participant, acquisition and synthetic window populations;
Alzheimer EEG additionally uses its existing derivative inventory. Each EEG
source is assigned three synthetic window slots solely for controlled
denominator testing. No window samples are fabricated or attributed to the
source dataset. The generated metric fixture copies the unmodified I5
manifest TSVs, writes the previously empty metric tables, and adds the
prediction membership sidecar in a new directory. It does not modify either
raw dataset or the I5 reference.
