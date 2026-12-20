from __future__ import annotations

import argparse
import csv
import io
import json
import re
import subprocess

from collections import Counter, defaultdict
from pathlib import Path

from inspect_dataset_snapshot import read_tree, git
from build_logical_inventory import write_tsv


ANNEX_HASH_PATTERN = re.compile(
    r"^(SHA256E?|SHA512E?|SHA1E?|MD5E?)-s(\d+)--"
    r"([a-fA-F0-9]+)(?:\..*)?$"
)

HASH_LENGTHS = {
    "SHA256": 64,
    "SHA512": 128,
    "SHA1": 40,
    "MD5": 32,
}


def load_tsv(path: Path) -> list[dict]:
    with path.open(
        encoding="utf-8",
        newline=""
    ) as handle:

        return list(
            csv.DictReader(handle, delimiter="\t")
        )


def read_git_blobs(
    repo: Path,
    object_ids: list[str]
) -> dict[str, bytes]:

    ids = sorted(set(object_ids))

    if not ids:
        return {}

    process = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "cat-file",
            "--batch",
        ],
        input=("\n".join(ids) + "\n").encode(),
        capture_output=True,
        check=True,
    )

    stream = io.BytesIO(process.stdout)
    blobs = {}

    for _ in ids:

        header = stream.readline().decode().strip().split()

        if len(header) != 3:
            raise ValueError(
                f"Unexpected Git object response: {header}"
            )

        object_id, object_type, size = header

        if object_type != "blob":
            raise ValueError(
                f"Expected Git blob: {object_id}"
            )

        size = int(size)
        data = stream.read(size)

        if len(data) != size:
            raise ValueError(
                f"Incomplete Git blob: {object_id}"
            )

        if stream.read(1) != b"\n":
            raise ValueError(
                f"Invalid Git blob framing: {object_id}"
            )

        blobs[object_id] = data

    return blobs


def parse_annex_reference(blob: bytes) -> dict:

    target = blob.decode(
        "utf-8",
        errors="replace"
    ).strip()

    if "/annex/objects/" not in target.replace("\\", "/"):
        return {}

    key = target.replace("\\", "/").split("/")[-1]

    match = ANNEX_HASH_PATTERN.fullmatch(key)

    if not match:
        return {
            "annex_key": key,
            "declared_hash_status": "unsupported_annex_key",
        }

    backend, size, digest = match.groups()

    algorithm = backend.removesuffix("E")

    if len(digest) != HASH_LENGTHS[algorithm]:
        return {
            "annex_key": key,
            "declared_hash_status": "invalid_hash_format",
        }

    return {
        "annex_key": key,
        "hash_algorithm": algorithm,
        "declared_content_hash": digest.lower(),
        "declared_size_bytes": int(size),
        "declared_hash_status": "declared_not_verified",
    }


def process_dataset(
    repo: Path,
    inventory_dir: Path,
    config: dict,
):

    participants = load_tsv(
        inventory_dir / "participant_inventory.tsv"
    )

    acquisitions = load_tsv(
        inventory_dir / "acquisition_inventory.tsv"
    )

    derivatives = load_tsv(
        inventory_dir / "derivative_inventory.tsv"
    )

    version = git(
        repo, "describe", "--tags", "--exact-match"
    ).strip()

    commit = git(repo, "rev-parse", "HEAD").strip()

    if version != config["dataset_version"]:
        raise ValueError("Unexpected dataset version")

    if commit != config["expected_git_commit"]:
        raise ValueError("Unexpected dataset commit")

    supported_modalities = sorted({
        rule["modality"]
        for rule in config["acquisition_rules"]
    })

    acquisitions_by_person = defaultdict(list)

    for row in acquisitions:
        acquisitions_by_person[row["participant_id"]].append(row)

    coverage = []
    coverage_groups = Counter()
    task_coverage = defaultdict(set)
    task_directions = Counter()

    for participant in participants:

        participant_id = participant["participant_id"]

        records = acquisitions_by_person.get(
            participant_id, []
        )

        modalities = sorted({
            row["modality"]
            for row in records
        })

        missing = [
            modality
            for modality in supported_modalities
            if modality not in modalities
        ]

        combination = (
            "+".join(modalities)
            if modalities else "metadata_only"
        )

        coverage_groups[combination] += 1

        for row in records:

            task_coverage[
                (row["modality"], row["task"])
            ].add(participant_id)

            task_directions[
                (
                    row["modality"],
                    row["task"],
                    row["direction"],
                )
            ] += 1

        coverage.append({
            "dataset_namespace": participant["dataset_namespace"],
            "dataset_version": participant["dataset_version"],
            "participant_id": participant_id,

            "available_modalities": json.dumps(modalities),

            "unobserved_dataset_modalities": json.dumps(missing),

            "acquisition_count": len(records),

            "eeg_acquisition_count": sum(
                row["modality"] == "EEG"
                for row in records
            ),

            "mri_acquisition_count": sum(
                row["modality"] == "MRI"
                for row in records
            ),

            "coverage_group": combination,

            "missingness_assessment": "not_reviewed",
        })

    write_tsv(
        inventory_dir / "modality_coverage.tsv",
        coverage,
        [
            "dataset_namespace",
            "dataset_version",
            "participant_id",
            "available_modalities",
            "unobserved_dataset_modalities",
            "acquisition_count",
            "eeg_acquisition_count",
            "mri_acquisition_count",
            "coverage_group",
            "missingness_assessment",
        ],
    )

    # Collect acquisition and derivative component references.

    file_roles = defaultdict(set)

    for row in acquisitions:

        file_roles[row["source_path"]].add(
            "acquisition_anchor"
        )

        for companion in json.loads(row["companion_paths"]):
            file_roles[companion].add(
                "acquisition_companion"
            )

    for row in derivatives:

        file_roles[row["derivative_path"]].add(
            "derivative"
        )

    tree = {
        entry["path"]: entry
        for entry in read_tree(repo)
    }

    ids = [
        tree[path]["git_object_id"]
        for path in file_roles
        if tree[path]["git_mode"] == "120000"
    ]

    blobs = read_git_blobs(repo, ids)

    file_inventory = []

    for path, roles in sorted(file_roles.items()):

        entry = tree[path]

        annex = {}

        if entry["git_mode"] == "120000":

            annex = parse_annex_reference(
                blobs[entry["git_object_id"]]
            )

        file_inventory.append({
            "dataset_namespace": config["dataset_namespace"],
            "dataset_version": config["dataset_version"],
            "file_path": path,
            "file_roles": json.dumps(sorted(roles)),
            "git_object_id": entry["git_object_id"],
            "git_mode": entry["git_mode"],

            "annex_key": annex.get("annex_key", ""),
            "hash_algorithm": annex.get("hash_algorithm", ""),
            "declared_content_hash": annex.get(
                "declared_content_hash", ""
            ),
            "declared_size_bytes": annex.get(
                "declared_size_bytes", ""
            ),
            "declared_hash_status": annex.get(
                "declared_hash_status", "unavailable"
            ),

            "verified_content_hash": "",
            "content_verification_status": "not_verified",
        })

    write_tsv(
        inventory_dir / "file_reference_inventory.tsv",
        file_inventory,
        [
            "dataset_namespace",
            "dataset_version",
            "file_path",
            "file_roles",
            "git_object_id",
            "git_mode",
            "annex_key",
            "hash_algorithm",
            "declared_content_hash",
            "declared_size_bytes",
            "declared_hash_status",
            "verified_content_hash",
            "content_verification_status",
        ],
    )

    summary = {
        "dataset": repo.name,

        "coverage_groups": dict(coverage_groups),

        "participants_by_modality_and_task": [
            {
                "modality": modality,
                "task": task,
                "participants": len(people),
            }
            for (modality, task), people
            in sorted(task_coverage.items())
        ],

        "acquisitions_by_task_and_direction": [
            {
                "modality": modality,
                "task": task,
                "direction": direction,
                "acquisitions": count,
            }
            for (modality, task, direction), count
            in sorted(task_directions.items())
        ],

        "file_references": len(file_inventory),

        "declared_hash_status": dict(Counter(
            row["declared_hash_status"]
            for row in file_inventory
        )),

        "declared_hash_algorithms": dict(Counter(
            row["hash_algorithm"]
            for row in file_inventory
            if row["hash_algorithm"]
        )),

        "locally_verified_content_hashes": 0,
    }

    (inventory_dir / "coverage_and_provenance_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print("\n" + "=" * 60)
    print(json.dumps(summary, indent=2))


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dataset-root",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--inventory-root",
        type=Path,
        default=Path("outputs/dataset_intake_v2"),
    )

    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/datasets/snapshot_adapters.json"),
    )

    args = parser.parse_args()

    configs = json.loads(
        args.config.read_text(encoding="utf-8")
    )

    for accession, config in configs.items():

        process_dataset(
            args.dataset_root / accession,
            args.inventory_root / accession,
            config,
        )


if __name__ == "__main__":
    main()