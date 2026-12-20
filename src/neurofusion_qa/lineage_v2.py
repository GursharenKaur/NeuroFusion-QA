"""I4: declared lineage, file-reference binding, and conservative content checks."""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

from .findings_v2 import AuditFindingV2, FindingStatus as S


_MISSING = {"", "unknown", "unavailable", "unverified", "not_verified",
            "not_retrieved", "not_available", "n/a", "null", "none"}


def _present(value):
    return isinstance(value, str) and value.strip().lower() not in _MISSING


def _sha(value):
    return value.strip().lower() if isinstance(value, str) and re.fullmatch(
        r"[0-9a-fA-F]{64}", value.strip()
    ) else None


def _scope(row):
    return (row.get("dataset_namespace", ""), row.get("dataset_version", ""))


def _owner(row):
    return (*_scope(row), row.get("participant_record_key", ""))


@dataclass(frozen=True)
class LineagePolicy:
    verified_statuses: frozenset[str]
    participant_scoped: bool
    duplicate_policy: str
    signal_extensions: dict[str, tuple[str, ...]]


def parse_lineage_policy(obj):
    required = {"policy_version", "verified_file_hash_statuses",
                "participant_scoped_derivatives", "cross_participant_signal_duplicates",
                "signal_file_extensions"}
    if not isinstance(obj, dict) or set(obj) != required or obj["policy_version"] != "1.0":
        raise ValueError("Invalid I4 lineage policy")
    statuses = obj["verified_file_hash_statuses"]
    if not isinstance(statuses, list) or not statuses or not all(
        _present(v) and v == v.strip() for v in statuses
    ):
        raise ValueError("Invalid verified hash status vocabulary")
    if type(obj["participant_scoped_derivatives"]) is not bool:
        raise ValueError("Participant-scoped policy must be explicit")
    duplicate = obj["cross_participant_signal_duplicates"]
    if not isinstance(duplicate, str) or duplicate not in {"review", "prohibit_verified_within_version"}:
        raise ValueError("Unknown source-content duplicate policy")
    extensions = obj["signal_file_extensions"]
    if not isinstance(extensions, dict) or not extensions or not all(
        _present(k) and isinstance(v, list) and v
        and all(isinstance(e, str) and e.startswith(".") and len(e) > 1 for e in v)
        for k, v in extensions.items()
    ):
        raise ValueError("Invalid configured signal-file extensions")
    return LineagePolicy(frozenset(statuses), obj["participant_scoped_derivatives"],
                         duplicate, {k: tuple(v) for k, v in extensions.items()})


def load_lineage_policy(path):
    payload = Path(path).read_bytes()
    return parse_lineage_policy(json.loads(payload)), hashlib.sha256(payload).hexdigest()


def _id_index(rows, key):
    result = defaultdict(list)
    for i, row in enumerate(rows):
        if _present(row.get(key)):
            result[row[key]].append(i)
    return result


def _list_ids(value):
    if not _present(value):
        return []
    parsed = json.loads(value)
    if not isinstance(parsed, list) or not all(_present(x) for x in parsed):
        raise ValueError("Expected JSON array of nonempty identifiers")
    return parsed


def _file_hashes(row, policy):
    """Return comparable SHA-256 declarations and explicitly verified digests.

    A digest string alone is not evidence that a file was retrieved or hashed.
    """
    if str(row.get("hash_algorithm", "")).upper().replace("-", "") != "SHA256":
        return None, None
    declared = _sha(row.get("declared_content_hash"))
    verified = (_sha(row.get("verified_content_hash"))
                if row.get("content_verification_status") in policy.verified_statuses
                else None)
    return declared, verified


def _cyclic_components(graph):
    """Iterative Kosaraju, avoiding recursion limits for long lineage chains."""
    reverse = defaultdict(list)
    for node, neighbors in graph.items():
        for neighbor in neighbors:
            reverse[neighbor].append(node)
    seen, finish = set(), []
    for root in graph:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(graph[root]))]
        while stack:
            node, iterator = stack[-1]
            try:
                neighbor = next(iterator)
            except StopIteration:
                finish.append(node)
                stack.pop()
                continue
            if neighbor not in seen:
                seen.add(neighbor)
                stack.append((neighbor, iter(graph[neighbor])))
    seen.clear()
    result = []
    for root in reversed(finish):
        if root in seen:
            continue
        stack, members = [root], []
        seen.add(root)
        while stack:
            node = stack.pop()
            members.append(node)
            for neighbor in reverse[node]:
                if neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        if len(members) > 1 or root in graph[root]:
            result.append(tuple(sorted(members)))
    return result


class Outcome:
    def __init__(self):
        self.violations = set()
        self.unresolved = set()
        self.detail = {}

    def result(self, rule, table, record_id, index):
        if self.violations:
            status, msg = S.CONFIRMED_VIOLATION, "Provenance constraint or declaration contradicted"
        elif self.unresolved:
            status, msg = S.UNVERIFIABLE, "Insufficient evidence to verify declared provenance"
        else:
            status, msg = S.VALID_RELATIONSHIP, "Configured provenance checks satisfied"
        return AuditFindingV2("I4", rule, status, table, (record_id,), (index,), msg, {
            "violations": sorted(self.violations), "unverifiable_reasons": sorted(self.unresolved),
            **self.detail,
        })


def audit_lineage_v2(tables, policy):
    """Audit declared parent edges and content references without inferring parents.

    Hash verification is conditional on the supplied file-reference evidence.
    This manifest-level auditor does not retrieve or hash biomedical files.
    """
    required = {
        "acquisitions": ("acquisition_id", "source_file_ref_id", "source_path",
                         "participant_record_key", "dataset_namespace", "dataset_version"),
        "derivatives": ("derivative_id", "participant_record_key", "file_ref_id",
                        "derivative_path", "declared_parent_ids", "parent_source_ids",
                        "candidate_parent_ids", "processing_configuration", "pipeline_version",
                        "dataset_namespace", "dataset_version"),
        "file_references": ("file_ref_id", "file_path", "dataset_namespace", "dataset_version",
                            "hash_algorithm", "declared_content_hash",
                            "verified_content_hash", "content_verification_status"),
        "acquisition_files": ("acquisition_id", "file_ref_id", "file_role"),
    }
    for name, cols in required.items():
        if name not in tables:
            raise ValueError(f"I4 requires manifest: {name}")
        if any(any(k not in row for k in cols) for row in tables[name]):
            raise ValueError(f"I4 manifest is missing a required column: {name}")

    acquisitions, derivatives, files = (tables[x] for x in
                                       ("acquisitions", "derivatives", "file_references"))
    ai, di, fi = (_id_index(rows, key) for rows, key in
                  ((acquisitions, "acquisition_id"), (derivatives, "derivative_id"),
                   (files, "file_ref_id")))
    links = defaultdict(list)
    for edge in tables["acquisition_files"]:
        links[edge["acquisition_id"]].append(edge)
    findings = []
    source_signals = defaultdict(list)
    source_state = [Outcome() for _ in acquisitions]
    deriv_state = [Outcome() for _ in derivatives]

    def resolve_file(ref, out, prefix):
        if not _present(ref) or not fi.get(ref):
            out.violations.add(prefix + "_file_reference_missing")
            return None
        if len(fi[ref]) != 1:
            out.unresolved.add(prefix + "_file_reference_ambiguous")
            return None
        return files[fi[ref][0]]

    def check_hashes(row, out, prefix, claimed=None):
        declared, verified = _file_hashes(row, policy)
        out.detail.setdefault("hash_evidence", []).append({
            "role": prefix, "file_ref_id": row.get("file_ref_id"),
            "declared_sha256": declared, "verified_sha256": verified,
            "claimed_sha256": _sha(claimed),
            "verification_status": row.get("content_verification_status"),
        })
        if _present(row.get("declared_content_hash")) and declared is None:
            out.unresolved.add(prefix + "_declared_hash_not_comparable_sha256")
        if row.get("content_verification_status") in policy.verified_statuses and verified is None:
            out.violations.add(prefix + "_verified_hash_missing_or_invalid")
        if verified and declared and verified != declared:
            out.violations.add(prefix + "_verified_hash_disagrees_with_declaration")
        if _present(claimed):
            normalized = _sha(claimed)
            if normalized is None:
                out.violations.add(prefix + "_invalid_claimed_sha256")
            elif (verified and normalized != verified) or (declared and normalized != declared):
                out.violations.add(prefix + "_claimed_hash_conflict")
        if not verified:
            out.unresolved.add(prefix + "_content_hash_unverified")
        return declared, verified

    def check_binding(owner, file, path_field, out, prefix):
        if _scope(owner) != _scope(file):
            out.violations.add(prefix + "_file_scope_conflict")
        if not _present(owner.get(path_field)) or not _present(file.get("file_path")):
            out.violations.add(prefix + "_file_path_missing")
        elif owner[path_field] != file["file_path"]:
            out.violations.add(prefix + "_file_path_conflict")
            out.detail.setdefault("path_conflicts", []).append({
                "role": prefix, "manifest_path": owner[path_field],
                "reference_path": file["file_path"],
            })

    raw_refs = defaultdict(set)
    for i, row in enumerate(acquisitions):
        out, aid, ref = source_state[i], row["acquisition_id"], row["source_file_ref_id"]
        anchor = resolve_file(ref, out, "source")
        if anchor is not None:
            check_binding(row, anchor, "source_path", out, "source")
            check_hashes(anchor, out, "source_anchor", row.get("source_hash"))
        edges = links[aid]
        raw_refs[aid].update(edge["file_ref_id"] for edge in edges)
        if ref not in {e["file_ref_id"] for e in edges if e["file_role"] == "anchor"}:
            out.violations.add("source_anchor_disagrees_with_acquisition_file_relationship")
        # Compare participant-specific signal files, never marker/header content.
        seen_signal_refs = set()
        for edge in edges:
            fr = resolve_file(edge["file_ref_id"], out, "source_link")
            if fr is None:
                continue
            if _scope(fr) != _scope(row):
                out.violations.add("source_link_file_scope_conflict")
            if edge["file_ref_id"] != ref:
                check_hashes(fr, out, "source_companion")
            extensions = policy.signal_extensions.get(row.get("modality"), ())
            if (extensions and fr.get("file_path", "").lower().endswith(extensions)
                    and edge["file_ref_id"] not in seen_signal_refs):
                seen_signal_refs.add(edge["file_ref_id"])
                declared, verified = _file_hashes(fr, policy)
                # Include both declared and verified keys; the group is confirmed
                # only if distinct owners share independently supplied verified digests.
                for digest_value in set(x for x in (declared, verified) if x):
                    source_signals[digest_value].append(
                        (i, aid, _owner(row), edge["file_ref_id"], verified == digest_value)
                    )
        if not seen_signal_refs:
            out.unresolved.add("source_signal_reference_unidentified")
        out.detail["file_reference_ids"] = sorted(raw_refs[aid])

    for digest_value, members in source_signals.items():
        owners = {m[2] for m in members if all(_present(v) for v in m[2])}
        if len(owners) < 2:
            continue
        by_scope = defaultdict(set)
        for _, _, owner, _, is_verified in members:
            if is_verified and all(_present(v) for v in owner):
                by_scope[owner[:2]].add(owner[2])
        prohibited_scopes = {
            scope for scope, keys in by_scope.items() if len(keys) > 1
        } if policy.duplicate_policy == "prohibit_verified_within_version" else set()
        for i, _, owner, _, verified in members:
            out = source_state[i]
            if verified and owner[:2] in prohibited_scopes:
                out.violations.add("prohibited_verified_signal_reuse_across_participants")
            else:
                out.unresolved.add("shared_signal_digest_across_participant_records_review_required")
            out.detail.setdefault("shared_signal_digests", []).append(digest_value)

    # Source rows and derivative rows are different namespaces for parent
    # resolution; an identifier found in both tables is ambiguous.
    graph = {aid: [] for aid, hits in di.items() if len(hits) == 1}
    physical_outputs = defaultdict(list)
    derivative_content = defaultdict(list)
    for i, row in enumerate(derivatives):
        out = deriv_state[i]
        did, ref = row["derivative_id"], row["file_ref_id"]
        out.detail["file_ref_id"] = ref
        out.detail["derivative_path"] = row.get("derivative_path")
        if not _present(did) or len(di.get(did, [])) != 1:
            out.violations.add("derivative_id_missing_or_duplicated")
        fr = resolve_file(ref, out, "derivative")
        if fr is not None:
            check_binding(row, fr, "derivative_path", out, "derivative")
            check_hashes(fr, out, "derivative", row.get("derivative_hash"))

        try:
            declared = _list_ids(row["declared_parent_ids"])
            normalized = _list_ids(row["parent_source_ids"])
            if (len(set(declared)) != len(declared) or len(set(normalized)) != len(normalized)):
                out.violations.add("repeated_declared_parent_id")
            if declared and normalized and set(declared) != set(normalized):
                out.violations.add("parent_declarations_conflict")
            parents = sorted(set(declared or normalized))
        except (ValueError, TypeError):
            parents = []
            out.violations.add("malformed_declared_parent_list")
        if not parents:
            out.unresolved.add("declared_parent_relationship_unavailable")
            # Candidate parents are informative but never establish lineage.
            try:
                out.detail["candidate_parent_count"] = len(_list_ids(row["candidate_parent_ids"]))
            except (ValueError, TypeError):
                out.unresolved.add("candidate_parent_metadata_uninterpretable")
        out.detail["declared_parent_ids"] = parents

        config = {}
        raw_config = row["processing_configuration"]
        if not _present(raw_config):
            out.unresolved.add("processing_configuration_unavailable")
        else:
            try:
                config = json.loads(raw_config)
                if not isinstance(config, dict) or not config:
                    raise ValueError("Expected nonempty processing configuration object")
            except (ValueError, TypeError):
                config = {}
                out.violations.add("malformed_processing_configuration")
        if not _present(row["pipeline_version"]):
            out.unresolved.add("pipeline_version_unavailable")
        if config and not _present(config.get("pipeline")):
            out.unresolved.add("pipeline_identity_unavailable")
        if config and not isinstance(config.get("parameters"), dict):
            out.unresolved.add("processing_parameters_unavailable")

        # Explicit subresource selectors permit multiple logical windows
        # to refer to the same physical output file. Whole-file is the
        # documented default for file-level derivative inventory rows.
        selector = config.get("output_selector", {"kind": "whole_file"})
        valid_selector = isinstance(selector, dict) and (
            selector == {"kind": "whole_file"}
            or (set(selector) == {"kind", "start", "stop"}
                and selector.get("kind") == "sample_interval"
                and type(selector["start"]) is int and type(selector["stop"]) is int
                and 0 <= selector["start"] < selector["stop"])
            or (set(selector) == {"kind", "key"} and selector.get("kind") == "item"
                and _present(selector.get("key")))
        )
        if not valid_selector:
            out.violations.add("invalid_derivative_output_selector")
        elif _present(row.get("derivative_path")):
            physical_outputs[(*_scope(row), row["derivative_path"])].append(
                (i, json.dumps(selector, sort_keys=True, separators=(",", ":")))
            )
            # A whole-file hash does not identify an extracted logical window.
            # Equal bytes from distinct processing runs for one participant are valid.
            if fr is not None and selector["kind"] == "whole_file":
                declared_hash, verified_hash = _file_hashes(fr, policy)
                for digest_value in set(v for v in (declared_hash, verified_hash) if v):
                    derivative_content[digest_value].append((i, _owner(row)))

        parent_hashes = config.get("parent_hashes", {})
        if not isinstance(parent_hashes, dict):
            out.violations.add("malformed_parent_hash_declarations")
            parent_hashes = {}
        if set(parent_hashes) - set(parents):
            out.violations.add("hash_declaration_for_undeclared_parent")

        for parent in parents:
            ah, dh = ai.get(parent, []), di.get(parent, [])
            out.detail.setdefault("parent_resolution", []).append({
                "parent_id": parent, "acquisition_matches": len(ah),
                "derivative_matches": len(dh),
            })
            if len(ah) + len(dh) == 0:
                out.violations.add("declared_parent_does_not_exist")
                continue
            if len(ah) + len(dh) != 1:
                out.unresolved.add("declared_parent_reference_ambiguous")
                continue
            parent_row = acquisitions[ah[0]] if ah else derivatives[dh[0]]
            allowed_refs = raw_refs[parent] if ah else {parent_row["file_ref_id"]}
            if ah and (source_state[ah[0]].violations or source_state[ah[0]].unresolved):
                out.unresolved.add("source_parent_integrity_unverified")
            if policy.participant_scoped:
                if not all(_present(v) for v in (*_owner(row), *_owner(parent_row))):
                    out.unresolved.add("parent_participant_scope_unverifiable")
                elif _owner(row) != _owner(parent_row):
                    out.violations.add("parent_participant_scope_conflict")
            if dh and did in graph:
                graph[did].append(parent)
            claims = parent_hashes.get(parent)
            if claims is None or claims == []:
                out.unresolved.add("declared_parent_hash_unavailable")
                continue
            if not isinstance(claims, list):
                out.violations.add("malformed_parent_hash_declarations")
                continue
            seen_refs = set()
            for claim in claims:
                if (not isinstance(claim, dict) or set(claim) != {"file_ref_id", "sha256"}
                        or not _present(claim.get("file_ref_id")) or not _sha(claim.get("sha256"))):
                    out.violations.add("malformed_parent_hash_declarations")
                    continue
                parent_ref = claim["file_ref_id"]
                if parent_ref in seen_refs:
                    out.violations.add("repeated_parent_hash_reference")
                seen_refs.add(parent_ref)
                if parent_ref not in allowed_refs:
                    out.violations.add("hash_reference_not_associated_with_declared_parent")
                    continue
                parent_file = resolve_file(parent_ref, out, "parent")
                if parent_file is not None:
                    check_hashes(parent_file, out, "parent", claim["sha256"])
            # Do not claim complete raw-bundle verification from one hash.
            if allowed_refs - seen_refs:
                out.unresolved.add("parent_file_hash_coverage_incomplete")

    for _, members in physical_outputs.items():
        selector_groups = defaultdict(list)
        for i, selector in members:
            selector_groups[selector].append(i)
        for group in selector_groups.values():
            if len(group) < 2:
                continue
            for i in group:
                deriv_state[i].violations.add("prohibited_derivative_output_reuse")
                deriv_state[i].detail["duplicate_output_group_size"] = len(group)
    for digest_value, members in derivative_content.items():
        owners = {owner for _, owner in members if all(_present(v) for v in owner)}
        if len(owners) > 1:
            for i, _ in members:
                deriv_state[i].unresolved.add(
                    "shared_whole_derivative_digest_across_participant_records_review_required"
                )
                deriv_state[i].detail.setdefault("shared_derivative_digests", []).append(
                    digest_value
                )

    for cycle in _cyclic_components(graph):
        for node in cycle:
            out = deriv_state[di[node][0]]
            out.violations.add("derivative_lineage_cycle")
            out.detail["cycle_size"] = len(cycle)
            out.detail["cycle_representative"] = cycle[0]

    # A structurally valid child alone cannot establish a verified upstream chain.
    children = defaultdict(set)
    for child, parents in graph.items():
        for parent in parents:
            children[parent].add(child)
    bad = {node for node in graph if (
        deriv_state[di[node][0]].violations or deriv_state[di[node][0]].unresolved
    )}
    queue = deque(bad)
    propagated = set(bad)
    while queue:
        node = queue.popleft()
        for child in children[node]:
            deriv_state[di[child][0]].unresolved.add("upstream_derivative_lineage_unverified")
            if child not in propagated:
                propagated.add(child)
                queue.append(child)

    for i, (row, out) in enumerate(zip(acquisitions, source_state)):
        findings.append(out.result("I4.source_integrity", "acquisitions", row["acquisition_id"], i))
    for i, (row, out) in enumerate(zip(derivatives, deriv_state)):
        findings.append(out.result("I4.derivative_lineage", "derivatives", row["derivative_id"], i))
    return findings
