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

    args = parser.parse_args()

    schema = load_schema(args.schema)

    tables = load_manifest_bundle(
        args.manifest_dir,
        schema,
    )

    findings = audit_identity_v2(tables)

    summary = {
        "framework": "IdentityGuard-BIDS V2",
        "schema_version": schema["schema_version"],

        "families_executed": ["I1"],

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