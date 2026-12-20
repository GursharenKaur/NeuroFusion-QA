from __future__ import annotations

import argparse
import csv
import json

from collections import Counter
from pathlib import Path


class ManifestSchemaError(ValueError):
    """Manifest cannot be interpreted using the schema."""


def load_schema(path: Path) -> dict:

    schema = json.loads(
        path.read_text(encoding="utf-8-sig")
    )

    if "schema_version" not in schema:
        raise ManifestSchemaError("Missing schema version")

    if not isinstance(schema.get("tables"), dict):
        raise ManifestSchemaError("Missing table definitions")

    return schema


def load_table(
    path: Path,
    required_columns: list[str],
) -> list[dict]:

    if not path.is_file():
        raise ManifestSchemaError(
            f"Missing manifest: {path.name}"
        )

    with path.open(
        encoding="utf-8-sig",
        newline="",
    ) as handle:

        reader = csv.DictReader(
            handle,
            delimiter="\t",
        )

        columns = reader.fieldnames or []

        if len(columns) != len(set(columns)):
            raise ManifestSchemaError(
                f"Duplicate column names: {path.name}"
            )

        missing = set(required_columns) - set(columns)
        unexpected = set(columns) - set(required_columns)

        if missing or unexpected:
            raise ManifestSchemaError(
                f"{path.name}: "
                f"missing={sorted(missing)}, "
                f"unexpected={sorted(unexpected)}"
            )

        rows = []

        for line_number, row in enumerate(reader, start=2):

            if None in row or any(
                value is None for value in row.values()
            ):
                raise ManifestSchemaError(
                    f"Malformed row in {path.name}: "
                    f"line {line_number}"
                )

            rows.append(row)

        return rows


def load_manifest_bundle(
    manifest_dir: Path,
    schema: dict,
) -> dict[str, list[dict]]:

    tables = {}

    for name, definition in schema["tables"].items():

        tables[name] = load_table(
            manifest_dir / f"{name}.tsv",
            definition["columns"],
        )

    return tables


def validate_reference_integrity(
    tables: dict[str, list[dict]],
    schema: dict,
) -> list[dict]:

    """
    Preliminary relational checks for reference manifests.

    These checks report problems instead of modifying records.
    They are separate from input schema validation.
    """

    findings = []

    for table_name, definition in schema["tables"].items():

        rows = tables[table_name]

        primary_fields = definition.get(
            "primary_key", []
        )

        if primary_fields:

            key_counts = Counter(
                tuple(row[field] for field in primary_fields)
                for row in rows
            )

            for key, count in key_counts.items():

                if any(value == "" for value in key):

                    findings.append({
                        "type": "missing_primary_key",
                        "table": table_name,
                        "fields": primary_fields,
                        "key": list(key),
                    })

                if count > 1:

                    findings.append({
                        "type": "duplicate_primary_key",
                        "table": table_name,
                        "fields": primary_fields,
                        "key": list(key),
                        "count": count,
                    })

        for relation in definition.get("foreign_keys", []):

            field = relation["field"]

            target_name = relation["target_table"]
            target_field = relation["target_field"]

            target_keys = {
                row[target_field]
                for row in tables[target_name]
                if row[target_field] != ""
            }

            for index, row in enumerate(rows):

                value = row[field]

                if value == "" and relation.get("nullable"):
                    continue

                if not value or value not in target_keys:

                    findings.append({
                        "type": "foreign_key_violation",
                        "table": table_name,
                        "row_index": index,
                        "field": field,
                        "value": value,
                        "target_table": target_name,
                        "target_field": target_field,
                    })

    return findings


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

    args = parser.parse_args()

    schema = load_schema(args.schema)

    tables = load_manifest_bundle(
        args.manifest_dir,
        schema,
    )

    findings = validate_reference_integrity(
        tables,
        schema,
    )

    summary = {
        "schema_version": schema["schema_version"],
        "schema_validation": "passed",
        "table_count": len(tables),

        "row_counts": {
            name: len(rows)
            for name, rows in tables.items()
        },

        "total_rows": sum(
            len(rows) for rows in tables.values()
        ),

        "structural_findings_count": len(findings),

        "structural_findings": findings,

        "scope": (
            "Representation, primary-key and "
            "foreign-key checks only"
        ),
    }

    output_path = (
        args.manifest_dir
        / "reference_structure_validation.json"
    )

    output_path.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2))
    print("Saved:", output_path)

    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())