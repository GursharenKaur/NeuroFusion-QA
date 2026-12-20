from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json

from collections import Counter
from pathlib import Path, PurePosixPath

from inspect_dataset_snapshot import (
    git,
    read_tree,
    classify_scope,
    file_extension,
)


def stable_id(*values: str) -> str:
    value = json.dumps(values, ensure_ascii=False)
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def parse_bids_filename(path: PurePosixPath) -> dict:
    extension = file_extension(path)
    name = path.name

    if extension != "<no_extension>":
        name = name[:-len(extension)]

    parts = name.split("_")

    entities = {}

    for token in parts[:-1]:
        if "-" not in token:
            continue

        key, value = token.split("-", 1)

        if key in entities:
            raise ValueError(
                f"Repeated BIDS entity {key}: {path}"
            )

        entities[key] = value

    return {
        "entities": entities,
        "suffix": parts[-1],
        "extension": extension,
    }


def write_tsv(path: Path, rows: list[dict], fields: list[str]):
    with path.open(
        "w",
        newline="",
        encoding="utf-8"
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=fields,
            delimiter="\t",
        )
        writer.writeheader()
        writer.writerows(rows)


def build_inventory(repo: Path, config: dict, output: Path):

    namespace = config["dataset_namespace"]
    version = config["dataset_version"]

    actual_commit = git(repo, "rev-parse", "HEAD").strip()
    actual_version = git(
        repo, "describe", "--tags", "--exact-match"
    ).strip()

    if actual_commit != config["expected_git_commit"]:
        raise ValueError("Unexpected dataset commit")

    if actual_version != version:
        raise ValueError("Unexpected dataset version")

    entries = read_tree(repo)

    paths = {
        entry["path"]: entry
        for entry in entries
    }

    participant_text = git(
        repo, "show", "HEAD:participants.tsv"
    )

    source_participants = list(
        csv.DictReader(
            io.StringIO(participant_text),
            delimiter="\t",
        )
    )

    participant_rows = []
    acquisition_rows = []
    derivative_rows = []
    warnings = []

    subject_dirs = {
        PurePosixPath(path).parts[0]
        for path in paths
        if classify_scope(PurePosixPath(path)) == "raw_subject"
    }

    # Participant inventory
    for participant in source_participants:

        participant_id = participant["participant_id"]

        participant_rows.append({
            "participant_id": participant_id,
            "dataset_namespace": namespace,
            "dataset_version": version,

            "dataset_participant_key": stable_id(
                namespace, participant_id
            ),

            "version_record_key": stable_id(
                namespace, version, participant_id
            ),

            "has_subject_directory": (
                participant_id in subject_dirs
            ),

            "identity_evidence": "participants.tsv",

            "cross_version_equivalence": "not_established",
        })

    # Acquisition inventory
    for source_path, entry in sorted(paths.items()):

        path = PurePosixPath(source_path)

        if classify_scope(path) != "raw_subject":
            continue

        if len(path.parts) < 3:
            continue

        participant_id = path.parts[0]

        session_id = (
            path.parts[1]
            if path.parts[1].startswith("ses-")
            else ""
        )

        datatype_index = 2 if session_id else 1
        datatype = path.parts[datatype_index]

        extension = file_extension(path)

        matching_rules = [
            rule
            for rule in config["acquisition_rules"]
            if rule["datatype"] == datatype
            and rule["anchor_extension"] == extension
        ]

        if not matching_rules:
            continue

        rule = matching_rules[0]

        parsed = parse_bids_filename(path)
        entities = parsed["entities"]

        filename_subject = entities.get("sub", "")

        if f"sub-{filename_subject}" != participant_id:
            warnings.append({
                "type": "subject_path_filename_disagreement",
                "path": source_path,
            })

        filename_session = entities.get("ses", "")
        directory_session = (
            session_id.removeprefix("ses-")
            if session_id else ""
        )

        if filename_session != directory_session:
            warnings.append({
                "type": "session_path_filename_disagreement",
                "path": source_path,
            })

        base = source_path[:-len(extension)]

        companions = [
            base + companion
            for companion in rule["companion_extensions"]
        ]

        present_companions = [
            companion
            for companion in companions
            if companion in paths
        ]

        missing_companions = [
            companion
            for companion in companions
            if companion not in paths
        ]

        if missing_companions:
            warnings.append({
                "type": "missing_configured_companion",
                "path": source_path,
                "missing": missing_companions,
            })

        acquisition_rows.append({
            "acquisition_id": stable_id(
                namespace, version, source_path
            ),
            "dataset_namespace": namespace,
            "dataset_version": version,
            "participant_id": participant_id,
            "session_id": session_id,
            "modality": rule["modality"],
            "datatype": datatype,
            "task": entities.get("task", ""),
            "acquisition": entities.get("acq", ""),
            "run": entities.get("run", ""),
            "echo": entities.get("echo", ""),
            "direction": entities.get("dir", ""),
            "recording": entities.get("recording", ""),
            "suffix": parsed["suffix"],
            "source_path": source_path,
            "bids_entities": json.dumps(entities),
            "companion_paths": json.dumps(present_companions),
            "missing_companions": json.dumps(missing_companions),
            "git_object_id": entry["git_object_id"],
            "git_mode": entry["git_mode"],
            "source_hash": "",
            "source_hash_status": "not_verified",
        })

    # Derivative inventory
    raw_by_filename = {}

    for acquisition in acquisition_rows:
        name = PurePosixPath(
            acquisition["source_path"]
        ).name

        raw_by_filename.setdefault(name, []).append(
            acquisition["acquisition_id"]
        )

    for path_string, entry in sorted(paths.items()):

        path = PurePosixPath(path_string)

        if classify_scope(path) != "derivatives":
            continue

        if file_extension(path) not in {".set", ".nii.gz", ".vhdr"}:
            continue

        candidates = raw_by_filename.get(path.name, [])

        parsed = parse_bids_filename(path)
        subject = parsed["entities"].get("sub", "")

        derivative_rows.append({
            "derivative_id": stable_id(
                namespace, version, path_string
            ),
            "dataset_namespace": namespace,
            "dataset_version": version,
            "participant_id": f"sub-{subject}" if subject else "",
            "derivative_path": path_string,
            "candidate_parent_ids": json.dumps(candidates),
            "declared_parent_ids": "[]",
            "lineage_status": "unverified",
            "processing_configuration": "",
            "pipeline_version": "",
            "git_object_id": entry["git_object_id"],
            "derivative_hash": "",
            "derivative_hash_status": "not_verified",
        })

    output.mkdir(parents=True, exist_ok=True)

    write_tsv(
        output / "participant_inventory.tsv",
        participant_rows,
        [
            "participant_id",
            "dataset_namespace",
            "dataset_version",
            "dataset_participant_key",
            "version_record_key",
            "has_subject_directory",
            "identity_evidence",
            "cross_version_equivalence",
        ],
    )

    write_tsv(
        output / "acquisition_inventory.tsv",
        acquisition_rows,
        [
            "acquisition_id",
            "dataset_namespace",
            "dataset_version",
            "participant_id",
            "session_id",
            "modality",
            "datatype",
            "task",
            "acquisition",
            "run",
            "echo",
            "direction",
            "recording",
            "suffix",
            "source_path",
            "bids_entities",
            "companion_paths",
            "missing_companions",
            "git_object_id",
            "git_mode",
            "source_hash",
            "source_hash_status",
        ],
    )

    write_tsv(
        output / "derivative_inventory.tsv",
        derivative_rows,
        [
            "derivative_id",
            "dataset_namespace",
            "dataset_version",
            "participant_id",
            "derivative_path",
            "candidate_parent_ids",
            "declared_parent_ids",
            "lineage_status",
            "processing_configuration",
            "pipeline_version",
            "git_object_id",
            "derivative_hash",
            "derivative_hash_status",
        ],
    )

    summary = {
        "dataset": repo.name,
        "version": version,
        "git_commit": actual_commit,
        "participant_rows": len(participant_rows),
        "logical_acquisition_rows": len(acquisition_rows),
        "derivative_rows": len(derivative_rows),
        "acquisitions_by_modality": dict(Counter(
            row["modality"] for row in acquisition_rows
        )),
        "acquisitions_by_suffix": dict(Counter(
            row["suffix"] for row in acquisition_rows
        )),
        "acquisitions_by_task": dict(Counter(
            row["task"] for row in acquisition_rows
        )),
        "participants_with_acquisitions": len({
            row["participant_id"] for row in acquisition_rows
        }),
        "participants_by_modality": {
            modality: len({
                row["participant_id"]
                for row in acquisition_rows
                if row["modality"] == modality
            })
            for modality in sorted({
                row["modality"] for row in acquisition_rows
            })
        },
        "acquisitions_with_missing_companions": sum(
            bool(json.loads(row["missing_companions"]))
            for row in acquisition_rows
        ),
        "derivatives_with_single_candidate_parent": sum(
            len(json.loads(row["candidate_parent_ids"])) == 1
            for row in derivative_rows
        ),
        "warnings": len(warnings),
    }

    (output / "logical_inventory_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    (output / "intake_warnings.json").write_text(
        json.dumps(warnings, indent=2),
        encoding="utf-8",
    )

    print("\n" + "=" * 60)
    print(json.dumps(summary, indent=2))
    print("Output:", output)


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dataset-root",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/datasets/snapshot_adapters.json"),
    )

    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("outputs/dataset_intake_v2"),
    )

    args = parser.parse_args()

    configs = json.loads(
        args.config.read_text(encoding="utf-8")
    )

    for accession, config in configs.items():

        build_inventory(
            args.dataset_root / accession,
            config,
            args.output_root / accession,
        )


if __name__ == "__main__":
    main()