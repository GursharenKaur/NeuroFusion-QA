"""I5: evaluation-context independence and independently reviewed equivalence."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .findings_v2 import AuditFindingV2, FindingStatus as S
from .lineage_v2 import (
    _present, _list_ids, _id_index, _scope, _file_hashes, _cyclic_components,
)


@dataclass(frozen=True)
class SplitPolicy:
    analysis_id: str
    allowed_scopes: frozenset[tuple[str, str]]
    folds: frozenset[str]
    context_rule: str
    roles: dict[str, frozenset[str]]
    incompatible: frozenset[tuple[str, str]]
    subject_independence: bool
    source_independence: bool
    derivative_independence: bool
    verified_content_independence: bool


def parse_split_policy(obj):
    if not isinstance(obj, dict) or obj.get("policy_version") != "1.0":
        raise ValueError("Unsupported I5 split policy")
    entries = obj.get("analyses")
    if not isinstance(entries, list) or not entries:
        raise ValueError("I5 requires explicit analysis contexts")
    result = {}
    booleans = {"subject_independence", "source_independence",
                "derivative_independence", "verified_content_independence"}
    required = {"analysis_id", "allowed_scopes", "allowed_folds", "context_rule",
                "split_roles", "incompatible_splits"} | booleans
    for raw in entries:
        if not isinstance(raw, dict) or set(raw) != required:
            raise ValueError("Malformed I5 analysis policy")
        name = raw["analysis_id"]
        if not _present(name) or name in result:
            raise ValueError("Invalid or duplicate analysis ID")
        scopes = raw["allowed_scopes"]
        if not isinstance(scopes, list) or not all(
            isinstance(v, list) and len(v) == 2 and all(_present(x) for x in v)
            for v in scopes
        ):
            raise ValueError("Invalid allowed dataset scopes")
        folds = raw["allowed_folds"]
        if not isinstance(folds, list) or not folds or not all(_present(v) for v in folds):
            raise ValueError("Explicit allowed folds required")
        if raw["context_rule"] not in ("per_fold", "whole_analysis"):
            raise ValueError("Unknown fold context rule")
        roles = raw["split_roles"]
        if not isinstance(roles, dict) or not roles or not all(
            _present(k) and isinstance(v, list) and v and all(_present(x) for x in v)
            for k, v in roles.items()
        ):
            raise ValueError("Invalid split role policy")
        pairs = raw["incompatible_splits"]
        if not isinstance(pairs, list) or not pairs or not all(
            isinstance(v, list) and len(v) == 2 and v[0] != v[1]
            and all(isinstance(x, str) and x in roles for x in v) for v in pairs
        ):
            raise ValueError("Explicit incompatible splits required")
        if not all(type(raw[k]) is bool for k in booleans):
            raise ValueError("Independence constraints must be explicit booleans")
        result[name] = SplitPolicy(
            name, frozenset(tuple(v) for v in scopes), frozenset(folds),
            raw["context_rule"], {k: frozenset(v) for k, v in roles.items()},
            frozenset(tuple(sorted(v)) for v in pairs),
            **{k: raw[k] for k in booleans},
        )
    return result


def _read(path):
    payload = Path(path).read_bytes()
    return json.loads(payload), hashlib.sha256(payload).hexdigest()


def load_split_policy(path):
    obj, digest = _read(path)
    return parse_split_policy(obj), digest


@dataclass(frozen=True)
class EquivalenceEvidence:
    approved: tuple[tuple[str, str, str], ...]
    candidates: tuple[tuple[str, str, str], ...]
    evidence_sha256: str | None
    review_sha256: str | None


def parse_equivalence_evidence(obj, digest, review=None, review_digest=None):
    if not isinstance(obj, dict) or obj.get("evidence_version") != "1.0":
        raise ValueError("Unsupported participant equivalence evidence")
    if not _present(obj.get("origin")) or not _present(digest):
        raise ValueError("Equivalence evidence origin and digest required")
    assertions = obj.get("assertions")
    if not isinstance(assertions, list):
        raise ValueError("Equivalence assertions must be a list")
    by_id, evidence_types = {}, {}
    required = {"equivalence_id", "left_participant_record_key",
                "right_participant_record_key", "evidence_source", "evidence_type"}
    for row in assertions:
        if not isinstance(row, dict) or set(row) != required or not all(
            _present(row[k]) for k in required
        ):
            raise ValueError("Malformed equivalence assertion")
        eid = row["equivalence_id"]
        a, b = row["left_participant_record_key"], row["right_participant_record_key"]
        if eid in by_id or a == b:
            raise ValueError("Duplicate or reflexive equivalence assertion")
        by_id[eid] = (eid, a, b)
        evidence_types[eid] = row["evidence_type"]
    accepted = set()
    if review is not None:
        if not isinstance(review, dict) or review.get("review_version") != "1.0":
            raise ValueError("Unsupported equivalence review")
        if review.get("evidence_sha256") != digest or not _present(review_digest):
            raise ValueError("Equivalence review is not bound to exact evidence artifact")
        if not all(_present(review.get(k)) for k in ("reviewer", "review_date", "review_method")):
            raise ValueError("Equivalence review metadata required")
        date.fromisoformat(review["review_date"])
        ids = review.get("approved_equivalence_ids")
        if not isinstance(ids, list) or not all(_present(v) for v in ids):
            raise ValueError("Explicit equivalence approvals required")
        accepted = set(ids)
        if len(ids) != len(accepted) or not accepted <= by_id.keys():
            raise ValueError("Duplicate or unknown equivalence approval IDs")
        authoritative_types = {
            "authoritative_version_crosswalk", "authoritative_participant_crosswalk",
            "documented_persistent_identity_mapping",
        }
        if any(evidence_types[eid] not in authoritative_types for eid in accepted):
            raise ValueError("Label or hash similarity alone cannot approve equivalence")
    return EquivalenceEvidence(
        tuple(row for eid, row in by_id.items() if eid in accepted),
        tuple(row for eid, row in by_id.items() if eid not in accepted),
        digest, review_digest,
    )


def load_equivalence_evidence(path=None, review_path=None):
    if path is None:
        if review_path is not None:
            raise ValueError("Equivalence review requires evidence")
        return EquivalenceEvidence((), (), None, None)
    obj, digest = _read(path)
    review, review_digest = _read(review_path) if review_path else (None, None)
    return parse_equivalence_evidence(obj, digest, review, review_digest)


class IdentityComponents:
    """Only externally approved assertions join version-specific record IDs."""

    def __init__(self, edges):
        self.parent = {}
        for _, a, b in edges:
            x, y = self.find(a), self.find(b)
            if x != y:
                # Deterministic representative independent of insertion order.
                self.parent[max(x, y)] = min(x, y)

    def find(self, x):
        # Iterative path compression.
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != x:
            parent = self.parent[x]
            self.parent[x] = root
            x = parent
        return root


def _output_selector(row):
    try:
        config = json.loads(row["processing_configuration"]) if _present(
            row.get("processing_configuration")
        ) else {}
        if not isinstance(config, dict):
            return None
        selector = config.get("output_selector", {"kind": "whole_file"})
        valid = isinstance(selector, dict) and (
            selector == {"kind": "whole_file"}
            or (set(selector) == {"kind", "start", "stop"}
                and selector.get("kind") == "sample_interval"
                and type(selector["start"]) is int and type(selector["stop"]) is int
                and 0 <= selector["start"] < selector["stop"])
            or (set(selector) == {"kind", "key"} and selector.get("kind") == "item"
                and _present(selector.get("key")))
        )
        return selector if valid else None
    except (ValueError, TypeError):
        return None


def audit_split_v2(tables, policies, equivalence, lineage_policy):
    """Compare incompatible memberships within explicitly configured contexts.

    Evidence refers to declared record identities, not biological identity
    inferred from strings. Findings localize all participating membership rows.
    """
    for name in ("splits", "participants", "participant_equivalence", "acquisitions",
                 "derivatives", "acquisition_files", "file_references"):
        if name not in tables:
            raise ValueError(f"I5 requires manifest {name}")
    rows = tables["splits"]
    if not rows:
        return [AuditFindingV2(
            "I5", "I5.analysis_applicability", S.NOT_APPLICABLE, "splits", (), (),
            "No analytical split membership population supplied",
            {"reason": "split_manifest_empty"},
        )]
    required = ("membership_id", "participant_record_key", "acquisition_id",
                "derivative_id", "analysis_id", "fold", "split", "analysis_role")
    if any(any(k not in row for k in required) for row in rows):
        raise ValueError("Missing I5 split membership column")

    participants, acquisitions, derivatives, files = (
        tables[name] for name in ("participants", "acquisitions", "derivatives", "file_references")
    )
    pi, ai, di, fi = (_id_index(seq, key) for seq, key in (
        (participants, "version_record_key"), (acquisitions, "acquisition_id"),
        (derivatives, "derivative_id"), (files, "file_ref_id"),
    ))
    components = IdentityComponents(equivalence.approved)
    findings = []
    contexts = defaultdict(list)
    token_groups = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    members = {}
    edges = defaultdict(list)
    for row in tables["acquisition_files"]:
        edges[row["acquisition_id"]].append(row["file_ref_id"])

    # Resolve only explicit parent claims; a conflicting or missing list is not
    # a license to promote candidate parents.
    graph = {did: [] for did, hit in di.items() if len(hit) == 1}
    raw_parents, unresolved_parents = defaultdict(set), defaultdict(set)
    for did in graph:
        row = derivatives[di[did][0]]
        try:
            left = _list_ids(row.get("declared_parent_ids", ""))
            right = _list_ids(row.get("parent_source_ids", ""))
            if left and right and set(left) != set(right):
                raise ValueError("Conflicting parent declarations")
            parents = set(left or right)
        except (ValueError, TypeError):
            unresolved_parents[did].add("ambiguous_declared_lineage")
            continue
        if not parents:
            unresolved_parents[did].add("declared_derivative_parent_unavailable")
        for parent in sorted(parents):
            aa, dd = ai.get(parent, []), di.get(parent, [])
            if len(aa) + len(dd) != 1:
                unresolved_parents[did].add("declared_parent_missing_or_ambiguous")
            elif aa:
                raw_parents[did].add(parent)
            else:
                graph[did].append(parent)
    cycles = {node for component in _cyclic_components(graph) for node in component}
    closure_cache = {}

    def closure(did):
        if did not in closure_cache:
            reached, roots, reasons = set(), set(), set()
            stack = [did]
            while stack:
                node = stack.pop()
                if node in reached:
                    continue
                reached.add(node)
                roots.update(raw_parents[node])
                reasons.update(unresolved_parents[node])
                if node in cycles:
                    reasons.add("derivative_lineage_cycle")
                stack.extend(graph[node])
            closure_cache[did] = (frozenset(reached), frozenset(roots), frozenset(reasons))
        return closure_cache[did]

    # Compute source asset references once, avoiding rewalking files each fold.
    signal_cache = {}
    def signal_assets(aid):
        if aid not in signal_cache:
            source = acquisitions[ai[aid][0]]
            extensions = lineage_policy.signal_extensions.get(source.get("modality"), ())
            refs, digests, ref_complete, hash_complete = set(), set(), True, True
            for ref in set(edges[aid]):
                if len(fi.get(ref, [])) != 1:
                    ref_complete = False
                    hash_complete = False
                    continue
                fr = files[fi[ref][0]]
                if not extensions or not fr.get("file_path", "").lower().endswith(extensions):
                    continue
                refs.add(ref)
                _, verified = _file_hashes(fr, lineage_policy)
                if verified:
                    digests.add(verified)
                else:
                    hash_complete = False
            signal_cache[aid] = (frozenset(refs), frozenset(digests),
                                 ref_complete and bool(refs),
                                 ref_complete and hash_complete and bool(refs))
        return signal_cache[aid]

    def emit(rule, status, indices, evidence, message):
        indices = tuple(sorted(set(indices)))
        findings.append(AuditFindingV2(
            "I5", "I5." + rule, status, "splits",
            tuple(rows[i]["membership_id"] for i in indices), indices,
            message, evidence,
        ))

    bad_context = set()
    membership_ids = _id_index(rows, "membership_id")
    for i, row in enumerate(rows):
        violations, unknown = set(), set()
        policy = policies.get(row["analysis_id"])
        context = None
        if policy is None:
            unknown.add("analysis_policy_unavailable")
        elif row["fold"] not in policy.folds:
            violations.add("fold_not_permitted_by_policy")
        else:
            context = (row["analysis_id"], row["fold"] if policy.context_rule == "per_fold" else "*")
            contexts[context].append(i)
        if policy is not None:
            if row["split"] not in policy.roles:
                violations.add("split_not_permitted_by_policy")
            elif row["analysis_role"] not in policy.roles[row["split"]]:
                violations.add("analysis_role_conflicts_with_split_policy")
        if not _present(row["membership_id"]) or len(membership_ids[row["membership_id"]]) != 1:
            violations.add("membership_id_missing_or_duplicated")

        claims, source_ids, derivative_ids = set(), set(), set()
        declared_person = row["participant_record_key"]
        def add_owner(key, *, reference=False):
            hit = pi.get(key, [])
            if not _present(key) or not hit:
                violations.add("referenced_participant_does_not_exist")
            elif len(hit) != 1:
                unknown.add("referenced_participant_ambiguous")
            else:
                claims.add(key)
                person = participants[hit[0]]
                if policy and policy.allowed_scopes and _scope(person) not in policy.allowed_scopes:
                    violations.add("participant_outside_analysis_scope")
                if reference and _present(declared_person) and key != declared_person:
                    # Different reviewed-equivalent version records may still
                    # violate a declared membership/owner record binding.
                    violations.add("membership_participant_reference_conflict")
        add_owner(declared_person)

        explicit_aid, explicit_did = row["acquisition_id"], row["derivative_id"]
        if _present(explicit_aid):
            hits = ai.get(explicit_aid, [])
            if not hits:
                violations.add("membership_acquisition_does_not_exist")
            elif len(hits) != 1:
                unknown.add("membership_acquisition_ambiguous")
            else:
                source_ids.add(explicit_aid)
                add_owner(acquisitions[hits[0]].get("participant_record_key", ""), reference=True)
        if _present(explicit_did):
            hits = di.get(explicit_did, [])
            if not hits:
                violations.add("membership_derivative_does_not_exist")
            elif len(hits) != 1:
                unknown.add("membership_derivative_ambiguous")
            else:
                reached, roots, reasons = closure(explicit_did)
                derivative_ids.update(reached)
                source_ids.update(roots)
                unknown.update(reasons)
                if _present(explicit_aid) and explicit_aid not in roots:
                    if reasons:
                        unknown.add("membership_source_binding_unverifiable")
                    else:
                        violations.add("membership_acquisition_not_in_declared_lineage")
                for did in reached:
                    add_owner(derivatives[di[did][0]].get("participant_record_key", ""), reference=True)
                for aid in roots:
                    add_owner(acquisitions[ai[aid][0]].get("participant_record_key", ""), reference=True)

        if violations or unknown:
            if context is not None:
                bad_context.add(context)
            emit("membership_integrity", S.CONFIRMED_VIOLATION if violations else S.UNVERIFIABLE,
                 [i], {"analysis_id": row["analysis_id"], "fold": row["fold"],
                       "violations": sorted(violations), "unverifiable_reasons": sorted(unknown)},
                 "Split membership is inconsistent or cannot be fully resolved")
        if policy is None or context is None or row["split"] not in policy.roles:
            continue
        split = row["split"]
        members[i] = (claims, source_ids, derivative_ids)
        groups = token_groups[context]

        def add(kind, tokens):
            for token in tokens:
                groups[(kind, token)][split].add(i)

        if policy.subject_independence:
            add("participant_overlap", {components.find(key) for key in claims})
        if policy.source_independence:
            add("source_overlap", source_ids)
            for aid in source_ids:
                refs, digests, refs_complete, hashes_complete = signal_assets(aid)
                add("source_signal_reference_overlap", refs)
                if not refs_complete:
                    unknown.add("source_signal_reference_coverage_unverified")
                if policy.verified_content_independence:
                    add("verified_source_content_overlap", digests)
                    if not hashes_complete:
                        unknown.add("source_content_coverage_unverified")
        if policy.derivative_independence:
            add("derivative_overlap", derivative_ids)
            for did in derivative_ids:
                drow = derivatives[di[did][0]]
                selector = _output_selector(drow)
                if selector is None or not _present(drow.get("derivative_path")):
                    unknown.add("logical_derivative_output_unverifiable")
                    continue
                output = (*_scope(drow), drow["derivative_path"],
                          json.dumps(selector, sort_keys=True, separators=(",", ":")))
                add("logical_derivative_output_overlap", (output,))
                if policy.verified_content_independence:
                    ref = drow.get("file_ref_id")
                    if selector["kind"] == "whole_file" and len(fi.get(ref, [])) == 1:
                        _, verified = _file_hashes(files[fi[ref][0]], lineage_policy)
                    else:
                        verified = None
                    if verified:
                        add("verified_derivative_content_overlap", (verified,))
                    else:
                        unknown.add("derivative_content_coverage_unverified")
        content_unknown = unknown & {"source_content_coverage_unverified",
                                     "derivative_content_coverage_unverified",
                                     "logical_derivative_output_unverifiable",
                                     "source_signal_reference_coverage_unverified"}
        if content_unknown:
            bad_context.add(context)
            emit("content_or_output_coverage", S.UNVERIFIABLE, [i],
                 {"analysis_id": context[0], "context": context[1],
                  "unverifiable_reasons": sorted(content_unknown)},
                 "Requested output/content independence checks lack evidence")

    def incompatible_hits(policy, by_split):
        involved, pairs = set(), []
        for left, right in sorted(policy.incompatible):
            if by_split.get(left) and by_split.get(right):
                involved.update(by_split[left])
                involved.update(by_split[right])
                pairs.append([left, right])
        return involved, pairs

    # Sparse overlap comparison: group by protected identity and compare split
    # labels only, not all pairs of membership records.
    for context, group in token_groups.items():
        policy = policies[context[0]]
        for (rule, token), by_split in group.items():
            affected, pairs = incompatible_hits(policy, by_split)
            if affected:
                bad_context.add(context)
                emit(rule, S.CONFIRMED_VIOLATION, affected,
                     {"analysis_id": context[0], "context": context[1],
                      "protected_identity": token, "incompatible_split_pairs": pairs},
                     "Protected record/content identity occurs in incompatible splits")

    # Candidate equivalence claims never union identity components. Only report
    # potentially overlapping claims when both endpoints occur across splits.
    candidate_edges = set(equivalence.candidates)
    approved_pairs = {tuple(sorted((a, b))) for _, a, b in equivalence.approved}
    for row in tables["participant_equivalence"]:
        a, b = row.get("left_participant_record_key"), row.get("right_participant_record_key")
        if _present(a) and _present(b) and a != b:
            candidate_edges.add((row.get("equivalence_id", ""), a, b))
    for context, indices in contexts.items():
        policy = policies[context[0]]
        if not policy.subject_independence:
            continue
        person_groups = defaultdict(lambda: defaultdict(set))
        version_groups = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
        for i in indices:
            split = rows[i]["split"]
            if i not in members or split not in policy.roles:
                continue
            for key in members[i][0]:
                person_groups[key][split].add(i)
                p = participants[pi[key][0]]
                ns, ver = _scope(p)
                if _present(ns) and _present(ver):
                    version_groups[ns][split][ver].add(key)

        issued = set()
        for eid, a, b in sorted(candidate_edges):
            pair = tuple(sorted((a, b)))
            if pair in issued or pair in approved_pairs or components.find(a) == components.find(b):
                continue
            if a not in person_groups or b not in person_groups:
                continue
            affected, labels = set(), []
            for l, r in sorted(policy.incompatible):
                for x, y in ((a, b), (b, a)):
                    if person_groups[x].get(l) and person_groups[y].get(r):
                        affected.update(person_groups[x][l])
                        affected.update(person_groups[y][r])
                        labels.append([l, r])
            if affected:
                issued.add(pair)
                bad_context.add(context)
                emit("candidate_equivalence_overlap", S.UNVERIFIABLE, affected,
                     {"analysis_id": context[0], "context": context[1],
                      "candidate_equivalence_id": eid, "participant_record_keys": pair,
                      "unverifiable_reasons": ["equivalence_not_independently_approved"]},
                     "Possible participant equivalence across incompatible splits requires review")

        # Matching labels are not authoritative equivalence; different labels
        # are not proof of independence across versions of the same dataset.
        for ns, by_split in version_groups.items():
            for left, right in sorted(policy.incompatible):
                lv, rv = by_split.get(left, {}), by_split.get(right, {})
                affected = set()
                for a_ver, a_keys in lv.items():
                    for b_ver, b_keys in rv.items():
                        if a_ver == b_ver:
                            continue
                        a_groups = {components.find(k) for k in a_keys}
                        b_groups = {components.find(k) for k in b_keys}
                        if len(a_groups | b_groups) == 1:
                            # Every compared record belongs to one approved
                            # identity component and is already reported above.
                            continue
                        for key in a_keys:
                            affected.update(person_groups[key][left])
                        for key in b_keys:
                            affected.update(person_groups[key][right])
                if affected:
                    bad_context.add(context)
                    emit("cross_version_independence", S.UNVERIFIABLE, affected,
                         {"analysis_id": context[0], "context": context[1],
                          "dataset_namespace": ns, "split_pair": [left, right],
                          "versions_by_split": {left: sorted(lv), right: sorted(rv)},
                          "unverifiable_reasons": ["cross_version_identity_coverage_incomplete"]},
                         "Version changes alone do not establish participant independence")

    for context, indices in contexts.items():
        if context not in bad_context:
            policy = policies[context[0]]
            populated = {rows[i]["split"] for i in indices}
            required_splits = {split for pair in policy.incompatible for split in pair}
            missing = sorted(required_splits - populated)
            emit("context_assessment", S.UNVERIFIABLE if missing else S.VALID_RELATIONSHIP,
                 indices,
                 {"analysis_id": context[0], "context": context[1],
                  "verified_content_independence": policy.verified_content_independence,
                  "missing_configured_split_populations": missing,
                  "membership_count": len(indices)},
                 "Configured comparison populations missing" if missing else
                 "No overlap or unresolved memberships under configured checks")
    return findings
