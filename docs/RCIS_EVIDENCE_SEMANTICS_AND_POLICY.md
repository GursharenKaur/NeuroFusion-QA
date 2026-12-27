# RCIS revision — evidence and decision semantics (Priority 1.5–1.6)

## Scope and frozen implementation

The formal evaluation uses the original frozen auditor
`35cd181b01c4ba536cc9df528d69a0a7d5ea55ee` (annotated tag
`identityguard-v2-evaluation-freeze-20261221`). This document describes the
actual decision behavior of that implementation, not a new uniform scoring
engine. The additional optional I1 policy adapter is separate. No previously
tracked frozen source, policy, well-formedness rule, experimental truth, or
output is changed. The source guard checks all originally tracked src, config
and scripts files and permits only additive changes. Alternative canonicalization
results are a sensitivity analysis, not replacement benchmark detections.

### Records and evidence

Let a dataset scope be (namespace, version). Let p be the **original** recorded
participant label. The persistent-in-dataset record key is SHA256 of the
implementation's JSON serialization of (namespace, p), and the version record
key uses (namespace, version, p). Acquisition IDs bind (namespace, version,
source path). Neither a stable key nor a canonicalized string is a biological
identity. Raw labels, dataset version, record IDs and edge endpoints remain
immutable when a policy projection is evaluated. A provenance file-reference
record can contain stated and verified content digests; these are different
assertions. The manifest auditor checks their supplied values and is not itself
a file retriever or a physical content hashing tool.

Represent a scoped assessment as (rule, subject/edge/context, policy, candidate
claims, evidence artifacts). Distinguish:

* Candidate claims: records, raw labels, pairing candidates, candidate parents,
  proposed participant equivalence, membership and reported denominators.
  A candidate cannot approve itself. These claims can establish an observed
  structural contradiction under a configured constraint but cannot substitute
  for missing independent identity, ancestry or eligibility evidence.
* Externally supplied policy: fixed, versioned rules for record cardinality,
  pairing task/session/modality, lineage, incompatible analysis contexts and
  metric eligibility. A mutable candidate cannot relax its applicable checks.
* Source record evidence: immutable revision-bound acquisition assertions.
  The pairing loader validates exact key-to-path/participant binding and requires
  separately recorded explicit approval IDs for identity evidence to be trusted.
  File hashes bind the exact evidence/review bytes; this is not a signature,
  authentication of a reviewer, or proof of biological identity.
* Participant equivalence: separately approved edges with an authoritative
  source type (version/participant crosswalk or documented persistent identity
  mapping) and source; matching labels or content hashes do not suffice. Only
  approved equivalence edges give a transitive identity component for I5.
  Approval records bind the exact evidence bytes and a real reviewer/method.
* Provenance evidence: actual declared parent edges, resolvable file references,
  processing configuration, pipeline version and comparable digest assertions.
  Candidate parents are not evidence of executed ancestry. Verified content
  status must correspond to a valid digest. Missing upstream evidence propagates
  uncertainty. A disagreement between two supplied declarations may establish
  an internal inconsistency even when physical bytes were not verified.
* Analytical evidence: membership claims, explicitly scoped folds and
  incompatible roles, resolved ancestors and verified content where required.
  Independent eligibility reference and observed contributions are distinct
  from the candidate metric population/summary. The real EEG case study's
  legacy prediction schema adapter holds non-model QC contributions.
  A computed population inferred only from a candidate cannot prove completeness.

### Decision semantics

For a **group actually assessed** by the evidence-bearing I3/I4/I6 rules,
define V = contradicted configured constraints supported by available evidence;
U = unresolved required checks. If V is nonempty, the group is a
confirmed_violation, even if U is also nonempty. If V is empty and U nonempty,
it is unverifiable; if both are empty it is valid_relationship under the
configured checks. This is precedence of an established contradiction over
uncertainty within that particular group, not a probability or a global
conflict-resolution rule. Not_applicable is an explicit separate outcome
where a rule declares its population/scope inapplicable; it is never counted
as an applicable verification. Empty findings are not equivalent to validated
relationships. I1/I2 generally emit problem groups (not passing checks);
I5 emits specific contradiction/uncertainty groups and a context result when
the context has no prior unresolved or violated group.

Examples and rule-specific granularity:

| Invariant | Contradiction | Missing/ambiguous evidence | Passing/applicability |
|---|---|---|---|
| I1 | Duplicate record IDs, scope/key mismatch or policy-relative canonical collision | Ambiguous participant/registry or uninterpretable acquisition entities | No emitted problem is not an explicit validity certification |
| I2 | Missing endpoint in supplied manifest, duplicate edge, degree/policy contradiction | Ambiguous endpoint; unresolved links preventing minimum-degree verification | Distinct resolved neighbors determine degree; valid degrees generally emit no finding |
| I3 | Configured incompatibility or reviewed record identity contradicts pair claim | Missing/unreviewed endpoint assertions, ambiguous resolutions, unavailable policy | One pair outcome; both reviewed compatible endpoints for identity confirmation; separately emitted registry N/A for configured nonapplicable scope |
| I4 | Declared/verified hash conflict, inconsistent source/path/owner or declared graph | Missing verified content, candidate-only parent, missing configuration/version, upstream uncertainty | Per acquisition and derivative evidence-bearing outcome |
| I5 | Configured incompatible subject/source/derivative/verified-content overlap, or concrete membership error | Unresolved ancestors, candidate equivalence, insufficient same-namespace cross-version equivalence coverage | Localized overlap and membership groups, context assessment where possible; empty splits N/A |
| I6 | Population, contribution or denominator conflict (including internally demonstrable errors) | Missing independent eligibility reference, prediction/contribution ledger, unresolved eligibility | Per population and per metric groups; empty evaluation population/summary/contributions N/A |

Some absent **required manifest declarations** are confirmed structural errors
(e.g. missing record ID or foreign endpoint), while absent **external proof**
is uncertainty. An unavailable source artifact and an explicit empty
manifest population must not be treated as the same observation. Unsupported
policies, malformed required input schema, invalid review bindings, and
execution failures may cause rejection of the input/run rather than an emitted
finding. Failed runs remain in scheduled denominators and do not count as
verified assessments.

The frozen evidence schemas do not support general negative biological identity
assertions, trust ranking, adjudication of competing source authorities, or
cryptographic reviewer signatures. I3 accepts one assertion per acquisition
and rejects duplicate identifiers/bad review binding. I5 only consumes
approved positive crosswalk edges and does not infer non-equivalence from
different labels across versions. Conflicting claim/evidence on a checked rule
is reported; conflicting independent authorities requiring adjudication are
outside this model. Do not claim a general paraconsistent evidence logic or
that these constraints individually are novel.

### Reporting units and examples

For counts of emitted findings, verification coverage =
(valid_relationship + confirmed_violation) / (valid_relationship +
confirmed_violation + unverifiable). The denominator excludes N/A;
an empty denominator is undefined. This is emitted-group coverage, not
record-level sensitivity or specificity. Report record-level coverage only
when an exhaustive assessment universe is specified (e.g. the A1 reviewed
pair-row cohort). Repeated assessments across severity, seeds and masks are
occurrences, not distinct participants. A1 partial evidence is asymmetric:
a reviewed exchanged MRI endpoint can contradict an unchanged pair claim
without a reviewed EEG endpoint; a valid relationship needs the evidence
supporting both. The reviewed cohort was AI-assisted author-approved
published-record correspondence, not an independent second human review,
biological identity check, or source-log content inspection.

## Optional canonicalization policy extension

Legacy I1 hard-codes NFKC, casefold, leading BIDS prefix removal, separator
removal and integer normalization of digit-only labels. Its collision finding
is a policy-relative ambiguity, not a proof of incorrect biological identity.
For example, sub-01 and sub-001 collapse under the evaluated rule but may be
legitimate different IDs if the provider explicitly defines significant
padding. Alternative canonicalization is not automatically better.

The new module `canonical_policy_rcis_v2.py` provides four explicitly Boolean
switches, with fixed inherited outer-whitespace/prefix grammar. Scope overrides
are exact namespace/version pairs; duplicate scope entries or unspecified
switches are rejected. The legacy preset reproduces evaluated rules; the
label-preserving preset disables NFKC, casefold, internal separator removal and
numeric normalization. It is not a BIDS syntax validator or literal byte
identity: outer white-space and recognized leading prefix are still normalized.
No per-dataset policy is inferred from results, filenames, or performance.

The adapter explicitly calls the frozen I1 function, independently reconstructs
the two canonical rules and verifies exact legacy canonical findings, preserves
all other I1 findings, and returns the policy-specific canonical findings.
No global monkey-patching, edits to the original function or default CLI
routing. This extension is deliberately separate from the formal proposed
method and the existing enhanced baseline. Only an explicit invocation selects
an alternate policy.

### Impact / reevaluation

* E1 remains the distinct legacy synthetic benchmark, reproduced separately.
* All previous E2/E3/E4/E5/E6 and A1/A2/A3 and real-workflow outputs remain
  valid for their original pinned revision/policies. No re-evaluation is
  required merely for adding this isolated adapter and documentation.
* The sensitivity runner compares legacy-policy I1 exactly with saved E2,
  E3A, E3B and E5 reports and alternate-policy I1 findings on the same
  configuration artifacts. All 353 configurations remain scheduled. It
  retains execution or verification failures and checks original input/output
  SHA-256 bindings. Report canonical collision groups, affected participant
  row occurrences and changed configurations, not relabelled detection or
  false-alarm accuracy; truth was defined using the original policy.
* If adopting an alternate policy as a new evaluated default, re-establish
  policy-specific ground truth, redo E2 and the affected E3/E5 I1 experiments
  plus all affected combined/finding-status/baseline comparisons (including
  same rules in enhanced baseline), and rerun end-to-end/runtime measurements
  where the implementation changes. Review other I1-including reports such
  as workflow and E6 and preserve the previous freeze. A1, A2, A3 isolate
  I3/I4/I5/I6 and are not intrinsically changed by this projection alone; if
  identity key construction or downstream evidence semantics change, all
  affected dependent experiments require reevaluation. This extension
  preserves all original stable IDs and graph relations.

### Run (clean committed revision branch)

The proposed alternate profile is predeclared before examining sensitivity
results. It is intended as a boundary-case stress test, not a recommendation
that numeric padding is significant in either actual dataset. Run the
following with your existing formal bundles and indexes:

```powershell
python scripts/run_canonicalization_sensitivity_rcis_v2.py `
  --input E2 outputs/e2_formal_bundle_v2 outputs/e2_formal_run_v2/jobs_index.json `
  --input E3A outputs/e3_inventory_formal_bundle_v2 outputs/e3_inventory_formal_run_v2/jobs_index.json `
  --input E3B outputs/e3_analytical_formal_withheld_bundle_v2 outputs/e3_analytical_formal_withheld_run_v2/jobs_index.json `
  --input E5 outputs/e5_formal_bundle_v2_retry1 outputs/e5_formal_run_v2/jobs_index.json `
  --policy config/canonicalization_preserve_labels_rcis_v2.json `
  --output outputs/rcis_canonicalization_sensitivity_v2.json
```

Save the report, including all job bindings and alternate policy content.
The tests use invented input records and previously frozen fixture helpers.
They are not new real-dataset detection results.
