from __future__ import annotations

import argparse
import csv
import io
import json
import subprocess

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=True,
    )
    return result.stdout.decode("utf-8")


def file_extension(path: PurePosixPath) -> str:
    name = path.name.lower()

    for extension in (".nii.gz", ".tsv.gz", ".json.gz"):
        if name.endswith(extension):
            return extension

    return path.suffix.lower() or "<no_extension>"


def read_tree(repo: Path) -> list[dict]:
    output = git(repo, "ls-tree", "-r", "-z", "HEAD")

    entries = []

    for entry in output.split("\0"):
        if not entry:
            continue

        metadata, path = entry.split("\t", 1)
        mode, object_type, object_id = metadata.split()

        entries.append({
            "path": path,
            "git_mode": mode,
            "object_type": object_type,
            "git_object_id": object_id,
        })

    return entries


def classify_scope(path: PurePosixPath) -> str:
    root = path.parts[0]

    if root.startswith("sub-"):
        return "raw_subject"

    if root == "derivatives":
        return "derivatives"

    if root == "sourcedata":
        return "sourcedata"

    return "dataset_level"


def inspect_dataset(repo: Path) -> dict:
    accession = repo.name

    description = json.loads(
        git(repo, "show", "HEAD:dataset_description.json")
    )

    version = git(
        repo, "describe", "--tags", "--exact-match"
    ).strip()

    commit = git(repo, "rev-parse", "HEAD").strip()

    participants_text = git(
        repo, "show", "HEAD:participants.tsv"
    )

    reader = csv.DictReader(
        io.StringIO(participants_text),
        delimiter="\t",
    )

    participants = list(reader)

    if "participant_id" not in (reader.fieldnames or []):
        raise ValueError("Missing participant_id column")

    participant_ids = [
        row["participant_id"].strip()
        for row in participants
        if row.get("participant_id", "").strip()
    ]

    entries = read_tree(repo)

    subject_dirs = set()
    scope_counts = Counter()
    extension_counts = defaultdict(Counter)
    raw_datatype_counts = Counter()
    git_mode_counts = Counter()
    examples = defaultdict(dict)

    for entry in entries:
        path = PurePosixPath(entry["path"])
        scope = classify_scope(path)
        extension = file_extension(path)

        scope_counts[scope] += 1
        extension_counts[scope][extension] += 1
        git_mode_counts[entry["git_mode"]] += 1

        examples[scope].setdefault(
            extension, entry["path"]
        )

        if scope == "raw_subject":
            subject_dirs.add(path.parts[0])

            if len(path.parts) >= 3:
                datatype_index = (
                    2 if path.parts[1].startswith("ses-") else 1
                )

                if len(path.parts) > datatype_index + 1:
                    raw_datatype_counts[
                        path.parts[datatype_index]
                    ] += 1

    participant_set = set(participant_ids)
    participant_counts = Counter(participant_ids)

    summary = {
        "accession": accession,
        "dataset_namespace": f"openneuro:{accession}",
        "dataset_version": version,
        "git_commit": commit,
        "dataset_name": description.get("Name"),
        "dataset_doi": description.get("DatasetDOI"),
        "bids_version": description.get("BIDSVersion"),
        "license": description.get("License"),
        "source": f"https://openneuro.org/datasets/{accession}",
        "inspection_time_utc": datetime.now(timezone.utc).isoformat(),

        "participant_inventory": {
            "metadata_rows": len(participants),
            "unique_participant_ids": len(participant_set),
            "missing_participant_id_rows": (
                len(participants) - len(participant_ids)
            ),
            "duplicate_participant_ids": [
                identifier
                for identifier, count in participant_counts.items()
                if count > 1
            ],
            "subject_directories": len(subject_dirs),
            "participants_with_subject_directories": len(
                participant_set & subject_dirs
            ),
            "metadata_only_participants": len(
                participant_set - subject_dirs
            ),
            "subject_directories_without_metadata": len(
                subject_dirs - participant_set
            ),
        },

        "repository_inventory": {
            "tracked_entries": len(entries),
            "file_counts_by_scope": dict(scope_counts),
            "extensions_by_scope": {
                scope: dict(counts)
                for scope, counts in extension_counts.items()
            },
            "raw_datatype_file_counts": dict(raw_datatype_counts),
            "git_mode_counts": dict(git_mode_counts),
            "symlink_entries": git_mode_counts["120000"],
            "example_paths": dict(examples),
        },

        "limitations": [
            "Inventory is derived from a version-pinned Git snapshot.",
            "Tracked entries are not equivalent to recordings.",
            "File content integrity has not been verified.",
            "Symbolic links are not assumed to be verified data.",
            "Metadata-only participants are not automatically violations.",
        ],
    }

    return summary


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--dataset-root",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--output-root",
        type=Path,
        default=Path("outputs/dataset_intake_v2"),
    )

    args = parser.parse_args()

    for accession in ("ds004796", "ds004504"):
        repo = args.dataset_root / accession

        summary = inspect_dataset(repo)

        output_dir = args.output_root / accession
        output_dir.mkdir(parents=True, exist_ok=True)

        output_path = output_dir / "snapshot_inventory.json"

        output_path.write_text(
            json.dumps(summary, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        print("\n" + "=" * 70)
        print(accession)
        print("=" * 70)

        print(json.dumps(
            summary,
            indent=2,
            ensure_ascii=False,
        ))

        print(f"\nSaved: {output_path}")


if __name__ == "__main__":
    main()