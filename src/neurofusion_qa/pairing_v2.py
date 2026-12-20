"""I3: conditional pairing validation with external, review-bound evidence."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .findings_v2 import AuditFindingV2, FindingStatus
from .identity_v2 import stable_id


_SCOPE = ("dataset_namespace", "dataset_version")
_BINDING_FIELDS = (
    "dataset_namespace", "dataset_version", "participant_id",
    "participant_record_key", "source_path", "modality", "task", "session_id",
    "direction",
)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _read(path):
    payload = Path(path).read_bytes()
    return json.loads(payload), hashlib.sha256(payload).hexdigest()


def _scope(row):
    return tuple(row.get(k, "") for k in _SCOPE)


@dataclass(frozen=True)
class PairingPolicy:
    applicable: bool
    pairing_policy: str = ""
    session_policy: str = ""
    left_modality: str = ""
    right_modality: str = ""
    task_rule: str = ""
    allowed_task_pairs: tuple[tuple[str, str], ...] = ()
    session_rule: str = ""


def parse_pairing_policy(config):
    if not isinstance(config, dict) or config.get("policy_version") != "1.0":
        raise ValueError("Unsupported I3 policy version")
    entries = config.get("datasets")
    if not isinstance(entries, list) or not entries:
        raise ValueError("I3 policy requires dataset scopes")
    policies = {}
    for raw in entries:
        if not isinstance(raw, dict) or not all(_text(v) for v in _scope(raw)):
            raise ValueError("I3 policy requires namespace and version")
        scope = _scope(raw)
        if scope in policies:
            raise ValueError("Duplicate I3 policy scope")
        applicable = raw.get("applicable")
        if type(applicable) is not bool:
            raise ValueError("I3 applicability must be explicit")
        base = set(_SCOPE) | {"applicable"}
        if not applicable:
            if set(raw) != base:
                raise ValueError("Not-applicable I3 scope cannot declare pairing rules")
            policies[scope] = PairingPolicy(False)
            continue
        fields = {"pairing_policy", "session_policy", "left_modality",
                  "right_modality", "task_rule", "session_rule"}
        if not base | fields <= set(raw) or set(raw) - base - fields - {"allowed_task_pairs"}:
            raise ValueError("Malformed I3 policy")
        if not all(_text(raw[field]) for field in fields):
            raise ValueError("I3 rule fields must be nonempty")
        if raw["left_modality"] == raw["right_modality"]:
            raise ValueError("I3 must declare different modalities")
        if raw["task_rule"] not in {"same_task", "allowed_pairs"}:
            raise ValueError("Unsupported I3 task rule")
        if raw["session_rule"] not in {"same_session", "allow_separate"}:
            raise ValueError("Unsupported I3 session rule")
        task_pairs = raw.get("allowed_task_pairs", [])
        if not isinstance(task_pairs, list) or not all(
            isinstance(pair, list) and len(pair) == 2 and all(_text(v) for v in pair)
            for pair in task_pairs
        ):
            raise ValueError("Invalid allowed task pairs")
        if (raw["task_rule"] == "allowed_pairs") != bool(task_pairs):
            raise ValueError("Allowed task-pair list must match task rule")
        policies[scope] = PairingPolicy(
            True, raw["pairing_policy"], raw["session_policy"],
            raw["left_modality"], raw["right_modality"], raw["task_rule"],
            tuple(tuple(pair) for pair in task_pairs), raw["session_rule"],
        )
    return policies


def load_pairing_policy(path):
    obj, digest = _read(path)
    return parse_pairing_policy(obj), digest


@dataclass(frozen=True)
class IdentityEvidence:
    assertions: dict[str, dict]
    approved_ids: frozenset[str]
    evidence_sha256: str | None
    review_sha256: str | None


def parse_identity_evidence(obj, digest, review=None, review_digest=None):
    """A review is an explicit external trust decision bound to exact bytes.

    A review record is not a cryptographic signature or a claim of biological
    identity. Candidate assertions and pair rows may never approve themselves.
    """
    if not isinstance(obj, dict) or obj.get("evidence_version") != "1.0":
        raise ValueError("Unsupported pairing evidence format")
    if not _text(digest) or not _text(obj.get("origin")):
        raise ValueError("Evidence digest and source origin are required")
    rows = obj.get("assertions")
    if not isinstance(rows, list):
        raise ValueError("Evidence assertions must be a list")
    assertions, ids = {}, set()
    required = set(_BINDING_FIELDS) | {
        "acquisition_id", "assertion_id", "evidence_source", "source_revision"
    }
    nullable = {"session_id", "direction"}
    for row in rows:
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError("Malformed acquisition identity assertion")
        if not all(isinstance(row[k], str) for k in required) or not all(
            _text(row[k]) for k in required - nullable
        ):
            raise ValueError("Incomplete acquisition identity assertion")
        aid, sid = row["acquisition_id"], row["assertion_id"]
        if aid in assertions or sid in ids:
            raise ValueError("Duplicate acquisition or assertion identity in evidence")
        ns, version = _scope(row)
        if row["participant_record_key"] != stable_id(ns, version, row["participant_id"]):
            raise ValueError("Inconsistent participant key in identity evidence")
        # The V2 acquisition key contract binds the assertion to this path.
        if aid != stable_id(ns, version, row["source_path"]):
            raise ValueError("Inconsistent acquisition key in identity evidence")
        assertions[aid] = dict(row)
        ids.add(sid)

    approved = frozenset()
    if review is not None:
        if not isinstance(review, dict) or review.get("review_version") != "1.0":
            raise ValueError("Unsupported evidence review format")
        if review.get("evidence_sha256") != digest:
            raise ValueError("Review does not match exact evidence artifact digest")
        if not _text(review_digest):
            raise ValueError("Review digest is required")
        if not all(_text(review.get(k)) for k in ("reviewer", "review_date", "review_method")):
            raise ValueError("Review requires reviewer, date and method")
        date.fromisoformat(review["review_date"])
        selected = review.get("approved_assertion_ids")
        if not isinstance(selected, list) or not all(_text(v) for v in selected):
            raise ValueError("Review must explicitly enumerate approved assertions")
        if len(set(selected)) != len(selected) or not set(selected) <= ids:
            raise ValueError("Review contains duplicate or unknown assertion IDs")
        approved = frozenset(selected)
    return IdentityEvidence(assertions, approved, digest, review_digest)


def load_identity_evidence(evidence_path=None, review_path=None):
    if evidence_path is None:
        if review_path is not None:
            raise ValueError("Cannot supply review without its evidence artifact")
        return IdentityEvidence({}, frozenset(), None, None)
    obj, digest = _read(evidence_path)
    review, review_digest = _read(review_path) if review_path is not None else (None, None)
    return parse_identity_evidence(obj, digest, review, review_digest)


def audit_pairing_v2(tables, policies, evidence):
    """One record-level outcome per declared pair; no implicit identity inference."""
    for name in ("dataset_registry", "acquisitions", "pairings"):
        if name not in tables:
            raise ValueError(f"Missing I3 manifest: {name}")
    acquisition_index = defaultdict(list)
    for row in tables["acquisitions"]:
        acquisition_index[row["acquisition_id"]].append(row)
    findings = []

    for index, row in enumerate(tables["dataset_registry"]):
        policy = policies.get(_scope(row))
        if policy is not None and not policy.applicable:
            findings.append(AuditFindingV2(
                "I3", "I3.dataset_applicability", FindingStatus.NOT_APPLICABLE,
                "dataset_registry", (row["dataset_record_id"],), (index,),
                "No cross-modal pairing required for configured dataset scope",
                {"scope": _scope(row)},
            ))

    for index, pair in enumerate(tables["pairings"]):
        violations, unresolved, observations = [], [], []
        basis = {}
        a, b = pair["left_acquisition_id"], pair["right_acquisition_id"]
        if a and a == b:
            violations.append("same_acquisition_on_both_sides")
        resolved = {}
        for side, aid in (("left", a), ("right", b)):
            targets = acquisition_index.get(aid, [])
            if len(targets) != 1:
                unresolved.append(f"{side}_acquisition_unresolved")
                continue
            row = targets[0]
            resolved[side] = row
            ref = evidence.assertions.get(aid)
            approved = ref is not None and ref["assertion_id"] in evidence.approved_ids
            basis[side] = {
                "acquisition_id": aid,
                "assertion_id": ref["assertion_id"] if ref else None,
                "source": ref["evidence_source"] if ref else None,
                "reviewed": approved,
            }
            if approved:
                mismatches = [field for field in _BINDING_FIELDS
                              if row.get(field, "") != ref[field]]
                if mismatches:
                    violations.append(f"{side}_acquisition_disagrees_with_reviewed_evidence")
                    basis[side]["binding_mismatches"] = mismatches
            else:
                unresolved.append(f"{side}_identity_evidence_" +
                                  ("unreviewed" if ref else "missing"))

        # Determine the configured scope from resolved acquisition records;
        # a mutable pairing row cannot select another policy to relax checks.
        scopes = {_scope(row) for row in resolved.values()}
        policy = None
        if any(not all(_text(v) for v in scope) for scope in scopes):
            unresolved.append("acquisition_scope_unverifiable")
        elif len(scopes) > 1:
            violations.append("incompatible_dataset_record_scopes")
        elif len(scopes) == 1:
            scope = next(iter(scopes))
            policy = policies.get(scope)
            if _scope(pair) != scope:
                violations.append("pair_scope_disagrees_with_acquisition_scope")
        else:
            # With no endpoints, do not treat a claimed scope as identity proof.
            unresolved.append("pair_scope_unverifiable")
        if policy is None:
            unresolved.append("no_applicable_external_pairing_policy")
        elif not policy.applicable:
            violations.append("pairing_in_nonapplicable_dataset")
        else:
            for field in ("pairing_policy", "session_policy"):
                if pair.get(field) != getattr(policy, field):
                    violations.append(f"{field}_declaration_conflict")
            for side, modality in (("left", policy.left_modality),
                                   ("right", policy.right_modality)):
                if side in resolved:
                    actual = resolved[side].get("modality", "")
                    if not _text(actual):
                        unresolved.append(f"{side}_modality_missing")
                    elif actual != modality:
                        violations.append(f"{side}_modality_incompatible")
            if len(resolved) == 2:
                left, right = resolved["left"], resolved["right"]
                lt, rt = left.get("task", ""), right.get("task", "")
                if not _text(lt) or not _text(rt):
                    unresolved.append("task_compatibility_unverifiable")
                elif ((policy.task_rule == "same_task" and lt != rt)
                      or (policy.task_rule == "allowed_pairs"
                          and (lt, rt) not in policy.allowed_task_pairs)):
                    violations.append("task_policy_incompatible")
                # The pair-level task records the left task.
                if not _text(pair.get("task", "")):
                    unresolved.append("pair_task_missing")
                elif _text(lt) and pair["task"] != lt:
                    violations.append("pair_task_declaration_conflict")
                if policy.session_rule == "same_session":
                    ls, rs = left.get("session_id", ""), right.get("session_id", "")
                    if not _text(ls) or not _text(rs):
                        unresolved.append("session_compatibility_unverifiable")
                    elif ls != rs:
                        violations.append("session_policy_incompatible")

        if len(resolved) == 2:
            # Manifest labels are observations, not trusted identity evidence.
            left, right = resolved["left"], resolved["right"]
            claimed = pair.get("participant_record_key", "")
            owners = (left.get("participant_record_key", ""),
                      right.get("participant_record_key", ""))
            if not all(_text(v) for v in (*owners, claimed)) or len(set((*owners, claimed))) != 1:
                observations.append("manifest_participant_keys_missing_or_disagree")
            if (pair.get("participant_id", "") != left.get("participant_id", "")
                    or pair.get("participant_id", "") != right.get("participant_id", "")):
                observations.append("manifest_participant_labels_disagree")

        reviewed = {side: evidence.assertions[item["acquisition_id"]]
                    for side, item in basis.items() if item["reviewed"]}
        if len(reviewed) == 2:
            if (reviewed["left"]["participant_record_key"] !=
                    reviewed["right"]["participant_record_key"]):
                violations.append("independently_supported_participant_mismatch")
        for side, ref in reviewed.items():
            if (pair.get("participant_record_key", "") != ref["participant_record_key"]
                    or pair.get("participant_id", "") != ref["participant_id"]):
                violations.append(f"pair_claim_disagrees_with_{side}_reviewed_identity")

        if violations:
            status = FindingStatus.CONFIRMED_VIOLATION
            message = "Pairing violates configured constraints or reviewed identity evidence"
        elif unresolved:
            status = FindingStatus.UNVERIFIABLE
            message = "Insufficient independently reviewed evidence to verify pairing"
        else:
            status = FindingStatus.VALID_RELATIONSHIP
            message = "Pairing supported by reviewed dataset-record identity and compatibility policy"
        findings.append(AuditFindingV2(
            "I3", "I3.cross_modal_pairing", status, "pairings",
            (pair["pair_id"],), (index,), message,
            {"left_acquisition_id": a, "right_acquisition_id": b,
             "violations": sorted(set(violations)),
             "unverifiable_reasons": sorted(set(unresolved)),
             "manifest_observations": observations, "identity_evidence": basis},
        ))
    return findings
