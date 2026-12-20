from __future__ import annotations

import argparse
import json

from collections import Counter
from pathlib import Path

from build_coverage_and_provenance import load_tsv
from build_logical_inventory import stable_id, write_tsv


ACCESSIONS = ("ds004796", "ds004504")


def verify_unique(rows: list[dict], field: str):

    counts = Counter(row[field] for row in rows)

    duplicates = [
        key for key, count in counts.items()
        if count > 1
    ]

    if duplicates:
        raise ValueError(
            f"Duplicate {field}: {duplicates[:5]}"
        )


def build_manifests(inventory_root: Path, output: Path):

    tables = {
        "dataset_registry": [],
        "participants": [],
        "acquisitions": [],
        "file_references": [],
        "acquisition_files": [],
        "pairings": [],
        "derivatives": [],
    }

    for accession in ACCESSIONS:

        directory = inventory_root / accession

        snapshot = json.loads(
            (directory / "snapshot_inventory.json")
            .read_text(encoding="utf-8")
        )

        namespace = snapshot["dataset_namespace"]
        version = snapshot["dataset_version"]

        dataset_record_id = stable_id(namespace, version)

        tables["dataset_registry"].append({
            "dataset_record_id": dataset_record_id,
            "accession": accession,
            "dataset_namespace": namespace,
            "dataset_version": version,
            "dataset_doi": snapshot["dataset_doi"],
            "bids_version": snapshot["bids_version"],
            "git_commit": snapshot["git_commit"],
            "license": snapshot["license"],
            "source": snapshot["source"],
            "inspection_time_utc": snapshot["inspection_time_utc"],
        })

        participants = load_tsv(
            directory / "participant_inventory.tsv"
        )

        acquisitions = load_tsv(
            directory / "acquisition_inventory.tsv"
        )

        files = load_tsv(
            directory / "file_reference_inventory.tsv"
        )

        derivatives = load_tsv(
            directory / "derivative_inventory.tsv"
        )

        # Validate snapshot provenance before combining.

        for rows in (participants, acquisitions, files, derivatives):

            for row in rows:

                if row["dataset_namespace"] != namespace:
                    raise ValueError("Unexpected namespace")

                if row["dataset_version"] != version:
                    raise ValueError("Unexpected dataset version")

        verify_unique(participants, "version_record_key")
        verify_unique(participants, "participant_id")
        verify_unique(acquisitions, "acquisition_id")
        verify_unique(derivatives, "derivative_id")
        verify_unique(files, "file_path")

        person_index = {
            row["participant_id"]: row["version_record_key"]
            for row in participants
        }

        file_index = {}

        # Participant records.

        for row in participants:

            tables["participants"].append({
                **row,
                "dataset_record_id": dataset_record_id,
                "persistent_identity_status": "unverified",
            })

        # Physical file references.

        for row in files:

            file_id = stable_id(
                namespace,
                version,
                row["file_path"],
            )

            file_index[row["file_path"]] = file_id

            tables["file_references"].append({
                **row,
                "file_ref_id": file_id,
                "dataset_record_id": dataset_record_id,
            })

        # Logical acquisitions.

        acquisition_ids = set()

        for row in acquisitions:

            acquisition_id = row["acquisition_id"]
            acquisition_ids.add(acquisition_id)

            participant_key = person_index[
                row["participant_id"]
            ]

            source_file_id = file_index[
                row["source_path"]
            ]

            tables["acquisitions"].append({
                **row,
                "dataset_record_id": dataset_record_id,
                "participant_record_key": participant_key,
                "source_file_ref_id": source_file_id,
            })

            tables["acquisition_files"].append({
                "acquisition_id": acquisition_id,
                "file_ref_id": source_file_id,
                "file_role": "anchor",
            })

            for companion in json.loads(
                row["companion_paths"]
            ):

                tables["acquisition_files"].append({
                    "acquisition_id": acquisition_id,
                    "file_ref_id": file_index[companion],
                    "file_role": "companion",
                })

        # Derivative records.

        for row in derivatives:

            candidates = json.loads(
                row["candidate_parent_ids"]
            )

            if not set(candidates).issubset(acquisition_ids):
                raise ValueError(
                    "Unknown candidate parent acquisition"
                )

            tables["derivatives"].append({
                **row,
                "dataset_record_id": dataset_record_id,

                "participant_record_key": person_index[
                    row["participant_id"]
                ],

                "file_ref_id": file_index[
                    row["derivative_path"]
                ],

                "parent_source_ids": "[]",

                "provenance_evidence_status": (
                    "candidate_relationship_only"
                ),
            })

        # Cross-modal pairing candidates.

        pairing_path = directory / "pairing_candidates.tsv"

        if pairing_path.exists():

            for row in load_tsv(pairing_path):

                if row["dataset_namespace"] != namespace:
                    raise ValueError("Unexpected pairing namespace")

                if row["dataset_version"] != version:
                    raise ValueError("Unexpected pairing version")

                if (
                    row["left_acquisition_id"] not in acquisition_ids
                    or row["right_acquisition_id"] not in acquisition_ids
                ):
                    raise ValueError(
                        "Unknown pairing acquisition ID"
                    )

                tables["pairings"].append({
                    **row,
                    "dataset_record_id": dataset_record_id,

                    "participant_record_key": person_index[
                        row["participant_id"]
                    ],

                    "independent_identity_evidence_id": "",

                    "review_status": (
                        "pending_independent_review"
                    ),
                })

    # Structural integrity checks across the combined inventory.

    verify_unique(
        tables["dataset_registry"],
        "dataset_record_id",
    )

    verify_unique(
        tables["participants"],
        "version_record_key",
    )

    verify_unique(
        tables["acquisitions"],
        "acquisition_id",
    )

    verify_unique(
        tables["file_references"],
        "file_ref_id",
    )

    verify_unique(
        tables["pairings"],
        "pair_id",
    )

    verify_unique(
        tables["derivatives"],
        "derivative_id",
    )

    link_keys = {
        (row["acquisition_id"], row["file_ref_id"])
        for row in tables["acquisition_files"]
    }

    if len(link_keys) != len(tables["acquisition_files"]):
        raise ValueError("Duplicate acquisition-file relationship")

    # These analytical manifests will be populated later.
    # Empty files represent unavailable evidence, not fabricated data.

    empty_schemas = {
        "participant_equivalence": [
            "equivalence_id",
            "left_participant_record_key",
            "right_participant_record_key",
            "evidence_source",
            "evidence_type",
            "review_status",
        ],

        "splits": [
            "membership_id",
            "participant_record_key",
            "acquisition_id",
            "derivative_id",
            "analysis_id",
            "fold",
            "split",
            "analysis_role",
            "evidence_origin",
        ],

        "metric_population": [
            "membership_id",
            "analysis_id",
            "participant_record_key",
            "sample_id",
            "inclusion_status",
            "aggregation_level",
            "evidence_origin",
        ],

        "metric_summary": [
            "metric_id",
            "analysis_id",
            "metric_name",
            "reported_denominator",
            "aggregation_policy",
            "evidence_origin",
        ],
    }

    output.mkdir(parents=True, exist_ok=True)

    schema = {
        "schema_version": "2.0-draft",
        "tables": {},
    }

    for name, rows in tables.items():

        fields = list(rows[0]) if rows else []

        if not fields:
            continue

        write_tsv(
            output / f"{name}.tsv",
            rows,
            fields,
        )

        schema["tables"][name] = {
            "columns": fields,
            "row_count": len(rows),
        }

    for name, fields in empty_schemas.items():

        write_tsv(
            output / f"{name}.tsv",
            [],
            fields,
        )

        schema["tables"][name] = {
            "columns": fields,
            "row_count": 0,
        }

    (output / "manifest_schema.json").write_text(
        json.dumps(schema, indent=2),
        encoding="utf-8",
    )

    summary = {
        "schema_version": "2.0-draft",
        "dataset_count": len(tables["dataset_registry"]),
        "row_counts": {
            name: len(rows)
            for name, rows in tables.items()
        },
        "unpopulated_analytical_manifests": list(
            empty_schemas
        ),
        "status": "draft_pending_schema_and_evidence_review",
    }

    (output / "manifest_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print(json.dumps(summary, indent=2))


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--inventory-root",
        type=Path,
        default=Path("outputs/dataset_intake_v2"),
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("outputs/manifests_v2/combined"),
    )

    args = parser.parse_args()

    build_manifests(
        args.inventory_root,
        args.output,
    )


if __name__ == "__main__":
    main()