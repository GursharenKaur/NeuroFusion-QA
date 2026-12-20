from __future__ import annotations

import argparse
import json

from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .manifest_v2 import (
    load_schema,
    load_manifest_bundle,
)

from .identity_v2 import audit_identity_v2
from .cardinality_v2 import audit_cardinality_v2, load_join_policy
from .lineage_v2 import audit_lineage_v2, load_lineage_policy
from .split_v2 import audit_split_v2, load_split_policy, load_equivalence_evidence
from .pairing_v2 import (
    audit_pairing_v2, load_pairing_policy, load_identity_evidence,
)


def main() -> int:

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--manifest-dir",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--schema",
        type=Path,
        default=Path(
            "config/manifest_schema_v2.json"
        ),
    )

    parser.add_argument(
        "--output",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--families", nargs="+", choices=["I1", "I2", "I3", "I4", "I5"],
        default=["I1", "I2", "I3", "I4", "I5"],
    )
    parser.add_argument(
        "--join-policy", type=Path,
        default=Path("config/join_policy_v2.json"),
    )
    parser.add_argument(
        "--pairing-policy", type=Path,
        default=Path("config/pairing_policy_v2.json"),
    )
    parser.add_argument("--pairing-evidence", type=Path)
    parser.add_argument("--pairing-review", type=Path)
    parser.add_argument(
        "--lineage-policy", type=Path,
        default=Path("config/lineage_policy_v2.json"),
    )
    parser.add_argument(
        "--split-policy", type=Path, default=Path("config/split_policy_v2.json"),
    )
    parser.add_argument("--equivalence-evidence", type=Path)
    parser.add_argument("--equivalence-review", type=Path)
    parser.add_argument("--summary-only", action="store_true",
                        help="Print counts only; still save all findings")
    args = parser.parse_args()

    schema = load_schema(args.schema)

    tables = load_manifest_bundle(
        args.manifest_dir,
        schema,
    )

    families = [family for family in ("I1", "I2", "I3", "I4", "I5") if family in args.families]
    findings = []
    policy_sha256 = None
    pairing_policy_sha256 = None
    evidence_sha256 = review_sha256 = None
    lineage_policy_sha256 = None
    split_policy_sha256 = None
    equivalence_evidence_sha256 = equivalence_review_sha256 = None
    if "I1" in families:
        findings.extend(audit_identity_v2(tables))
    if "I2" in families:
        rules, policy_sha256 = load_join_policy(args.join_policy)
        findings.extend(audit_cardinality_v2(tables, rules))

    if "I3" in families:
        policies, pairing_policy_sha256 = load_pairing_policy(args.pairing_policy)
        evidence = load_identity_evidence(args.pairing_evidence, args.pairing_review)
        evidence_sha256 = evidence.evidence_sha256
        review_sha256 = evidence.review_sha256
        findings.extend(audit_pairing_v2(tables, policies, evidence))

    if "I4" in families or "I5" in families:
        lineage_policy, lineage_policy_sha256 = load_lineage_policy(args.lineage_policy)
    if "I4" in families:
        findings.extend(audit_lineage_v2(tables, lineage_policy))
    if "I5" in families:
        split_policies, split_policy_sha256 = load_split_policy(args.split_policy)
        equivalence = load_equivalence_evidence(
            args.equivalence_evidence, args.equivalence_review
        )
        equivalence_evidence_sha256 = equivalence.evidence_sha256
        equivalence_review_sha256 = equivalence.review_sha256
        findings.extend(audit_split_v2(tables, split_policies, equivalence, lineage_policy))

    summary = {
        "framework": "IdentityGuard-BIDS V2",
        "schema_version": schema["schema_version"],

        "families_executed": families,
        "join_policy_sha256": policy_sha256,
        "pairing_policy_sha256": pairing_policy_sha256,
        "pairing_evidence_sha256": evidence_sha256,
        "pairing_review_sha256": review_sha256,
        "lineage_policy_sha256": lineage_policy_sha256,
        "split_policy_sha256": split_policy_sha256,
        "equivalence_evidence_sha256": equivalence_evidence_sha256,
        "equivalence_review_sha256": equivalence_review_sha256,
        "confirmed_violation_count": sum(
            f.status.value == "confirmed_violation" for f in findings
        ),
        "unverifiable_count": sum(f.status.value == "unverifiable" for f in findings),
        "findings_by_family_and_status": {
            family: dict(Counter(f.status.value for f in findings if f.invariant == family))
            for family in families
        },

        "finding_count": len(findings),

        "findings_by_status": dict(Counter(
            finding.status.value
            for finding in findings
        )),

        "findings_by_rule": dict(Counter(
            finding.rule_id
            for finding in findings
        )),

        "findings": [
            asdict(finding)
            for finding in findings
        ],
    }

    args.output.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    args.output.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    printed = {k: v for k, v in summary.items() if k != "findings"} if args.summary_only else summary
    print(json.dumps(printed, indent=2))
    print("Saved:", args.output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())