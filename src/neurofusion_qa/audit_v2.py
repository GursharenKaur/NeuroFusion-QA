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
        "--families", nargs="+", choices=["I1", "I2"],
        default=["I1", "I2"],
    )
    parser.add_argument(
        "--join-policy", type=Path,
        default=Path("config/join_policy_v2.json"),
    )
    args = parser.parse_args()

    schema = load_schema(args.schema)

    tables = load_manifest_bundle(
        args.manifest_dir,
        schema,
    )

    families = [family for family in ("I1", "I2") if family in args.families]
    findings = []
    policy_sha256 = None
    if "I1" in families:
        findings.extend(audit_identity_v2(tables))
    if "I2" in families:
        rules, policy_sha256 = load_join_policy(args.join_policy)
        findings.extend(audit_cardinality_v2(tables, rules))

    summary = {
        "framework": "IdentityGuard-BIDS V2",
        "schema_version": schema["schema_version"],

        "families_executed": families,
        "join_policy_sha256": policy_sha256,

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

    print(json.dumps(summary, indent=2))
    print("Saved:", args.output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())