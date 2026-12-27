"""Candidate-only conventional comparator plus a canonical alternate key.

This deliberately shares the *frozen normalization function* (not audit findings)
with IdentityGuard-BIDS to avoid confounding a comparison with normalization rules.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .identity import canonicalize_participant_id
from .manifest_v2 import load_manifest_bundle, load_schema
from .relational_baseline_v2 import evaluate as conventional, read_predictions

METHOD = "conventional_relational_canonical_v2"


def evaluate(tables, schema, join_policy, pairing_policy, split_policy, metric_policy,
             predictions=None):
    result = conventional(tables, schema, join_policy, pairing_policy, split_policy,
                          metric_policy, predictions)
    findings = result["findings"]
    pk = schema["tables"]["participants"]["primary_key"]
    rows = tables["participants"]
    groups = defaultdict(list)

    def emit(rule, indices, **details):
        findings.append(dict(rule_id=rule, table="participants", row_indices=indices,
                             record_keys=[[rows[i][k] for k in pk] for i in indices],
                             details=details))

    # Scope and eligibility identical to the frozen I1 canonicalisation check.
    for i, row in enumerate(rows):
        namespace = row["dataset_namespace"]
        version = row["dataset_version"]
        label = row["participant_id"]
        if not (namespace.strip() and version.strip() and label.strip()):
            continue  # conventional completeness constraints already cover these
        try:
            normalized = canonicalize_participant_id(label)
        except ValueError:
            emit("invalid_canonical_identifier", [i], original_identifier=label)
            continue
        groups[(namespace, version, normalized)].append(i)
    for (namespace, version, normalized), indices in sorted(groups.items()):
        labels = sorted({rows[i]["participant_id"] for i in indices})
        if len(labels) > 1:
            emit("canonical_alternate_key_collision", indices,
                 dataset_namespace=namespace, dataset_version=version,
                 canonical_identifier=normalized, original_identifiers=labels)

    # Do not remove unsupported checks from the historical module's global list.
    result["unsupported_checks"] = [
        x for x in result["unsupported_checks"]
        if x != "canonicalisation_algorithm_and_persistent_identity_resolution"
    ] + ["persistent_identity_resolution_beyond_scoped_canonical_key"]
    result["checks"]["scoped_canonical_alternate_key"] = (
        "evaluated" if rows else "not_applicable")
    result["method"] = METHOD
    result["constraint_finding_count"] = len(findings)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("manifest-dir", "schema", "join-policy", "pairing-policy",
                "split-policy", "metric-policy", "output"):
        p.add_argument("--" + key, required=True, type=Path)
    p.add_argument("--prediction-membership", type=Path)
    a = p.parse_args()
    if a.output.exists():
        raise FileExistsError("Use a new output path")
    schema = load_schema(a.schema)
    read = lambda path: json.loads(path.read_bytes())
    result = evaluate(load_manifest_bundle(a.manifest_dir, schema), schema,
                      read(a.join_policy), read(a.pairing_policy), read(a.split_policy),
                      read(a.metric_policy),
                      read_predictions(a.prediction_membership) if a.prediction_membership else None)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k != "findings"}, indent=2))


if __name__ == "__main__":
    main()
