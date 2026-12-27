"""Opt-in policy sensitivity adapter; the evaluated I1 implementation is untouched."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .findings_v2 import AuditFindingV2, FindingStatus
from .identity_v2 import audit_identity_v2

CANONICAL_RULES = frozenset(("I1.invalid_canonical_identifier", "I1.canonicalization_collision"))
FIELDS = ("unicode_nfkc", "casefold", "remove_separators", "normalize_numeric")


@dataclass(frozen=True)
class Profile:
    unicode_nfkc: bool
    casefold: bool
    remove_separators: bool
    normalize_numeric: bool


LEGACY = Profile(True, True, True, True)
LABEL_PRESERVING = Profile(False, False, False, False)


@dataclass(frozen=True)
class CanonicalPolicy:
    default: Profile
    overrides: tuple[tuple[tuple[str, str], Profile], ...]

    def for_scope(self, namespace, version):
        return next((p for scope, p in self.overrides if scope == (namespace, version)), self.default)


def parse_profile(obj):
    if not isinstance(obj, dict) or set(obj) != set(FIELDS) or any(type(obj[k]) is not bool for k in FIELDS):
        raise ValueError("Canonicalization profile requires four explicit Boolean switches")
    return Profile(**obj)


def parse_policy(obj):
    if not isinstance(obj, dict) or set(obj) != {"policy_version", "default", "scope_overrides"} or obj["policy_version"] != "1.0":
        raise ValueError("Unsupported canonicalization policy contract")
    if not isinstance(obj["scope_overrides"], list):
        raise ValueError("Scope overrides must be a list")
    overrides = {}
    for item in obj["scope_overrides"]:
        if not isinstance(item, dict) or set(item) != {"dataset_namespace", "dataset_version", "profile"}:
            raise ValueError("Invalid scope override")
        scope = (item["dataset_namespace"], item["dataset_version"])
        if any(not isinstance(x, str) or not x.strip() for x in scope) or scope in overrides:
            raise ValueError("Missing or duplicate scope override")
        overrides[scope] = parse_profile(item["profile"])
    return CanonicalPolicy(parse_profile(obj["default"]), tuple(sorted(overrides.items())))


def load_policy(path):
    raw = Path(path).read_bytes()
    return parse_policy(json.loads(raw)), hashlib.sha256(raw).hexdigest()


def canonical_label(raw, profile):
    """Audit projection only. Never rewrites the raw label or identity keys.

    Prefix grammar and outer whitespace trimming are inherited conventions.
    Case folding, NFKC, separator removal and numeric normalization are optional.
    A collision is a conflict relative to the selected policy, not proof of two
    biological persons or proof that the records should be merged.
    """
    value = unicodedata.normalize("NFKC", raw) if profile.unicode_nfkc else raw
    value = (value.casefold() if profile.casefold else value).strip()
    label = re.sub(r"^sub(?:[-_.\s]+|$)", "", value)
    if profile.remove_separators:
        label = re.sub(r"[-_.\s]+", "", label)
    if not label:
        raise ValueError("Participant ID must contain a nonempty label after normalization.")
    if profile.normalize_numeric and label.isdigit():
        label = str(int(label))
    return f"sub-{label}"


def canonical_findings(tables, policy):
    groups = defaultdict(list)
    findings = []
    for index, row in enumerate(tables.get("participants", [])):
        raw, ns, ver = (row.get(k, "") for k in ("participant_id", "dataset_namespace", "dataset_version"))
        rid = row.get("version_record_key", "")
        if not raw.strip() or not ns.strip() or not ver.strip():
            continue  # original structural rules emit their own findings
        try:
            label = canonical_label(raw, policy.for_scope(ns, ver))
        except ValueError:
            findings.append(AuditFindingV2("I1","I1.invalid_canonical_identifier",FindingStatus.CONFIRMED_VIOLATION,
                "participants",(rid,),(index,),"Participant label has no usable canonical form",
                {"original_identifier":raw}))
            continue
        groups[(ns,ver,label)].append((index,rid,raw))
    for key,members in groups.items():
        labels = sorted({v[2] for v in members})
        if len(labels)>1:
            findings.append(AuditFindingV2("I1","I1.canonicalization_collision",FindingStatus.CONFIRMED_VIOLATION,
                "participants",tuple(v[1] for v in members),tuple(v[0] for v in members),
                "Distinct participant labels share a canonical form",
                {"dataset_namespace":key[0],"dataset_version":key[1],"canonical_identifier":key[2],
                 "original_identifiers":labels}))
    return findings


def audit_identity_with_policy(tables, policy):
    """New explicit adapter, never selected by the frozen auditor.

    Check independent reimplementation against the frozen projection first.
    Retain every non-canonical finding unchanged; alternate output ordering
    is not part of the frozen finding-order contract.
    """
    original = audit_identity_v2(tables)
    legacy = canonical_findings(tables, CanonicalPolicy(LEGACY, ()))
    if [f for f in original if f.rule_id in CANONICAL_RULES] != legacy:
        raise ValueError("Legacy projection failed exact frozen canonical finding reproduction")
    if policy.default == LEGACY and all(p == LEGACY for _, p in policy.overrides):
        return original
    return [f for f in original if f.rule_id not in CANONICAL_RULES] + canonical_findings(tables, policy)
