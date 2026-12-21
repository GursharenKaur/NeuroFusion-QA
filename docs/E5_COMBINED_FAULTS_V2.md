# E5 — combined-fault robustness (draft evaluation extension)

Original auditor/score freeze: `35cd181b01c4ba536cc9df528d69a0a7d5ea55ee`
(tag `identityguard-v2-evaluation-freeze-20261221`). The E5 harness is committed
separately; no source auditor, evaluator, or frozen configuration is edited.
Formal runner checks the original tag, clean harness commit, protected-path
diff, imported auditor location, and copied configuration bytes.

## Design fixed before formal audit

Six strata, five structurally distinct synthetic configurations each (30
combined-positive configurations), plus three legitimate clean controls:

| Stratum | Independent edits / expectation | Profile |
|---|---|---|
| C1+C3 | Missing participant namespace and duplicate acquisition-anchor edge | Optional modalities |
| C2+C3 | Canonical participant-label collision (stale keys retained) and duplicate anchor edge | Optional modalities |
| C3+C4 | Degree-preserving cross-person endpoint swap plus separate third reassignment creating right-endpoint degree excess | Balanced multimodal |
| C5+C6 | Participant membership repeated into incompatible split and incorrect reported count | Multiple derivatives |
| C5+C6 coordinated omission | Split overlap plus aligned removal from population and prediction artifacts and decrement of count | Repeated acquisitions |
| C3+C5+withheld source evidence | Duplicate anchor, participant overlap and removal of independent MRI content verification | Independent namespaces |

C1/C2 edits deliberately target metadata-only rows to isolate identity
violations from cascading owner mismatches. C3 can denote duplication or
cardinality violation; the pairing stratum uses distinct degree, not just a
duplicate edge. C5 uses participant-level membership overlap, not exhaustive
source/derivative leakage variants. C6 coordinated omission retains the
independent original reference. Not-retrieved MRI evidence should produce an
unverifiable source outcome, not a confirmed content mismatch. Synthetic
pairing authority is constructed, not a human review or real evidence.

Formal seeds 12001–12033, counts 22-53 excluding 32, plus 63 and 65, stratum order as listed; development
seeds 11001–11009, counts 54–62. Semantic fingerprint disjointness is checked
across development/formal designs in tests and within each generated bundle.
E2 participant counts differ from E5, so base graphs cannot be identical.
E3 targets real-inventory scopes; E5 uses synthetic fixture scopes.
Signatures bind the actual mutations and base structural fingerprint, not
merely seed labels. Counts and profiles are not a factorial severity study;
no common fractional severity is assigned to heterogeneous edits.

Each case starts from the E2 synthetic constructor and retains immutable
independent reference files. The generator specifies expected finding
identities from intended edits and row occurrences; never calls the auditor.
The existing runner passes only manifests, policies and permitted evidence,
not hidden truth, to the subprocess. Expected sets cover confirmed and
unverifiable outcomes. Failures remain in the generation/execution index.
All six families execute. Evaluate with the unchanged V2 evaluator. Report
per-stratum results, false alarms in the three clean controls, confirmed
and unknown exact-set matches separately, and configuration-level intervals.
No claim about biological identity or model performance; no real EEG/MRI
signals or clinical predictions used. Independent second-author review pending.

## Development history

Initial sandbox development execution (nine cases) exposed an oracle
specification omission: coordinated-omission denominator evidence also
identifies the missing sample. Corrected the expected localization, not the
auditor. Also extended the evidence-withheld stratum with an independent
split fault to ensure every positive configuration combines at least two
confirmed invariant families. Subsequent sandbox development run: nine
completed, six positive, three clean, 20 confirmed expected findings, one
unverifiable expected finding, no unexpected confirmed/unverifiable findings;
nine exact combined-set matches. These are development-only observations,
not formal results. No formal audit was run in the sandbox.


## Pre-execution formal generation correction

The first formal generation attempt was blocked by the
E2 participant-count overlap safeguard.

The count of 32 was replaced with 63 to avoid E2 overlap.
The count of 54 was replaced with 65 to avoid overlap
with E5 development participant-count parameters.

No formal audits had been executed before this correction.
The corruption families, seeds, configuration counts,
auditor implementation, frozen policies and evaluator
remain unchanged.

The unsuccessful generation attempt and its execution
log are retained for reproducibility.
