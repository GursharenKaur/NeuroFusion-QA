from __future__ import annotations

import argparse
import json

from collections import Counter, defaultdict
from pathlib import Path

from build_coverage_and_provenance import load_tsv
from build_logical_inventory import stable_id, write_tsv


SOURCE_DOI = "10.1038/s41597-024-03106-5"

SOURCE_URL = (
    "https://pmc.ncbi.nlm.nih.gov/articles/PMC10920678/"
)

# Published in the dataset descriptor's Missing data section.
DOCUMENTED_MRI_ABSENCE = {
    "sub-06",
    "sub-22",
    "sub-28",
    "sub-30",
    "sub-50",
    "sub-51",
    "sub-52",
    "sub-60",
    "sub-61",
    "sub-71",
}

DOCUMENTED_EEG_TASK_ABSENCE = {
    ("sub-51", "sternberg"),
    ("sub-55", "rest"),
}

TASKS = {"msit", "rest", "sternberg"}
DIRECTIONS = {"AP", "PA"}


def review_pearl(inventory_dir: Path):

    acquisitions = load_tsv(
        inventory_dir / "acquisition_inventory.tsv"
    )

    participants = load_tsv(
        inventory_dir / "participant_inventory.tsv"
    )

    eeg = [
        row for row in acquisitions
        if row["modality"] == "EEG"
    ]

    mri = [
        row for row in acquisitions
        if row["modality"] == "MRI"
    ]

    eeg_people = {
        row["participant_id"] for row in eeg
    }

    mri_people = {
        row["participant_id"] for row in mri
    }

    observed_mri_absence = eeg_people - mri_people

    eeg_index = defaultdict(list)
    mri_index = defaultdict(list)

    for row in eeg:
        eeg_index[
            (row["participant_id"], row["task"])
        ].append(row)

    for row in mri:
        mri_index[
            (row["participant_id"], row["task"], row["direction"])
        ].append(row)

    observed_eeg_task_absence = {
        (person, task)
        for person in eeg_people
        for task in TASKS
        if not eeg_index.get((person, task))
    }

    task_direction_discrepancies = []

    for person in sorted(mri_people):
        for task in sorted(TASKS):
            for direction in sorted(DIRECTIONS):

                count = len(
                    mri_index.get(
                        (person, task, direction), []
                    )
                )

                if count != 1:
                    task_direction_discrepancies.append({
                        "participant_id": person,
                        "task": task,
                        "direction": direction,
                        "observed_count": count,
                    })

    pairs = []
    ambiguous_groups = []

    for person in sorted(eeg_people & mri_people):
        for task in sorted(TASKS):

            left = eeg_index.get((person, task), [])

            if not left:
                continue

            if len(left) != 1:
                ambiguous_groups.append({
                    "participant_id": person,
                    "task": task,
                    "modality": "EEG",
                    "count": len(left),
                })
                continue

            for direction in sorted(DIRECTIONS):

                right = mri_index.get(
                    (person, task, direction), []
                )

                if len(right) != 1:
                    continue

                left_id = left[0]["acquisition_id"]
                right_id = right[0]["acquisition_id"]

                pairs.append({
                    "pair_id": stable_id(
                        left_id,
                        right_id,
                        "same_participant_task",
                    ),

                    "dataset_namespace": (
                        left[0]["dataset_namespace"]
                    ),

                    "dataset_version": (
                        left[0]["dataset_version"]
                    ),

                    "left_acquisition_id": left_id,
                    "right_acquisition_id": right_id,

                    "participant_id": person,
                    "task": task,
                    "mri_direction": direction,

                    "pairing_policy": (
                        "same_dataset_participant_and_task"
                    ),

                    "session_policy": (
                        "separate_acquisition_sessions_allowed"
                    ),

                    "expected_cardinality": "one_to_many",

                    "evidence_source": SOURCE_URL,

                    "identity_evidence_status": (
                        "candidate_pending_independent_review"
                    ),
                })

    write_tsv(
        inventory_dir / "pairing_candidates.tsv",
        pairs,
        [
            "pair_id",
            "dataset_namespace",
            "dataset_version",
            "left_acquisition_id",
            "right_acquisition_id",
            "participant_id",
            "task",
            "mri_direction",
            "pairing_policy",
            "session_policy",
            "expected_cardinality",
            "evidence_source",
            "identity_evidence_status",
        ],
    )

    summary = {
        "dataset": "ds004796",
        "published_evidence": SOURCE_DOI,

        "participant_metadata_count": len(participants),

        "eeg_participants": len(eeg_people),
        "mri_participants": len(mri_people),

        "observed_mri_absence_count": len(
            observed_mri_absence
        ),

        "documented_mri_absence_count": len(
            DOCUMENTED_MRI_ABSENCE
        ),

        "mri_missingness_exact_match": (
            observed_mri_absence == DOCUMENTED_MRI_ABSENCE
        ),

        "undocumented_mri_absences": sorted(
            observed_mri_absence - DOCUMENTED_MRI_ABSENCE
        ),

        "documented_mri_absences_not_observed": sorted(
            DOCUMENTED_MRI_ABSENCE - observed_mri_absence
        ),

        "observed_eeg_task_absence_count": len(
            observed_eeg_task_absence
        ),

        "documented_eeg_task_absence_count": len(
            DOCUMENTED_EEG_TASK_ABSENCE
        ),

        "eeg_task_missingness_exact_match": (
            observed_eeg_task_absence
            == DOCUMENTED_EEG_TASK_ABSENCE
        ),

        "undocumented_eeg_task_absences": sorted(
            observed_eeg_task_absence
            - DOCUMENTED_EEG_TASK_ABSENCE
        ),

        "documented_eeg_absences_not_observed": sorted(
            DOCUMENTED_EEG_TASK_ABSENCE
            - observed_eeg_task_absence
        ),

        "task_direction_discrepancies": (
            task_direction_discrepancies
        ),

        "candidate_pairs": len(pairs),

        "candidate_pairs_by_task": dict(Counter(
            row["task"] for row in pairs
        )),

        "candidate_pairs_by_direction": dict(Counter(
            row["mri_direction"] for row in pairs
        )),

        "ambiguous_groups": ambiguous_groups,

        "review_status": "pending_second_author_review",
    }

    return summary


def review_alzheimer(inventory_dir: Path):

    acquisitions = load_tsv(
        inventory_dir / "acquisition_inventory.tsv"
    )

    derivatives = load_tsv(
        inventory_dir / "derivative_inventory.tsv"
    )

    participants = load_tsv(
        inventory_dir / "participant_inventory.tsv"
    )

    participant_ids = {
        row["participant_id"]
        for row in participants
    }

    raw_people = {
        row["participant_id"]
        for row in acquisitions
    }

    derivative_people = {
        row["participant_id"]
        for row in derivatives
    }

    raw_counts = Counter(
        row["participant_id"]
        for row in acquisitions
    )

    derivative_counts = Counter(
        row["participant_id"]
        for row in derivatives
    )

    return {
        "dataset": "ds004504",

        "published_evidence": "10.3390/data8060095",

        "participant_count": len(participant_ids),

        "raw_recordings": len(acquisitions),

        "derivative_recordings": len(derivatives),

        "raw_participant_coverage_complete": (
            raw_people == participant_ids
        ),

        "derivative_participant_coverage_complete": (
            derivative_people == participant_ids
        ),

        "one_raw_recording_per_participant": all(
            raw_counts[p] == 1 for p in participant_ids
        ),

        "one_derivative_per_participant": all(
            derivative_counts[p] == 1
            for p in participant_ids
        ),

        "unique_candidate_parent_count": sum(
            len(json.loads(row["candidate_parent_ids"])) == 1
            for row in derivatives
        ),

        "cross_modal_pairing": "not_applicable",

        "file_level_lineage_status": "unverified",

        "review_status": "pending_second_author_review",
    }


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--inventory-root",
        type=Path,
        default=Path("outputs/dataset_intake_v2"),
    )

    args = parser.parse_args()

    reviewers = {
        "ds004796": review_pearl,
        "ds004504": review_alzheimer,
    }

    for accession, reviewer in reviewers.items():

        directory = args.inventory_root / accession

        summary = reviewer(directory)

        path = directory / "relationship_review_summary.json"

        path.write_text(
            json.dumps(summary, indent=2),
            encoding="utf-8",
        )

        print("\n" + "=" * 65)
        print(json.dumps(summary, indent=2))
        print("Saved:", path)


if __name__ == "__main__":
    main()