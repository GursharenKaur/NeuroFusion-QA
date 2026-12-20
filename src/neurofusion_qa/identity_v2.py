from __future__ import annotations

import hashlib
import json

from collections import defaultdict

from .identity import canonicalize_participant_id

from .findings_v2 import (
    AuditFindingV2,
    FindingStatus,
)


def stable_id(*values: str) -> str:

    value = json.dumps(
        values,
        ensure_ascii=False,
    )

    return hashlib.sha256(
        value.encode("utf-8")
    ).hexdigest()


def audit_identity_v2(
    tables: dict[str, list[dict]],
) -> list[AuditFindingV2]:

    findings = []

    def emit(
        rule,
        table,
        ids,
        indices,
        message,
        evidence=None,
        status=FindingStatus.CONFIRMED_VIOLATION,
    ):

        findings.append(
            AuditFindingV2(
                invariant="I1",
                rule_id=rule,
                status=status,
                table=table,

                record_ids=tuple(ids),
                row_indices=tuple(indices),

                message=message,
                evidence=evidence or {},
            )
        )

    # Unique identity-bearing record IDs.
    for table, field in (
        ("dataset_registry", "dataset_record_id"),
        ("participants", "version_record_key"),
        ("acquisitions", "acquisition_id"),
    ):
        groups = defaultdict(list)
        for index, row in enumerate(tables.get(table, [])):
            record_id = row.get(field, "")
            if not record_id.strip():
                emit("I1.record_id_completeness", table,
                     [record_id], [index], "Missing record identifier",
                     {"field": field})
            else:
                groups[record_id].append(index)
        for record_id, indices in groups.items():
            if len(indices) > 1:
                emit("I1.record_id_uniqueness", table,
                     [record_id] * len(indices), indices,
                     "Duplicate record identifier", {"field": field})

    scopes = defaultdict(list)
    for index, row in enumerate(tables.get("dataset_registry", [])):
        scope = (row.get("dataset_namespace", ""),
                 row.get("dataset_version", ""))
        record_id = row.get("dataset_record_id", "")
        if not all(value.strip() for value in scope):
            emit("I1.namespace_completeness", "dataset_registry",
                 [record_id], [index], "Incomplete registry identity")
        else:
            scopes[scope].append((index, record_id))
    for scope, members in scopes.items():
        if len(members) > 1:
            emit("I1.registry_scope_uniqueness", "dataset_registry",
                 [m[1] for m in members], [m[0] for m in members],
                 "Duplicate registry scope", {"scope": scope})

    registry = defaultdict(list)

    for row in tables.get("dataset_registry", []):

        registry[row["dataset_record_id"]].append(row)

    # Rule 1 and Rule 2:
    # Namespace completeness and registry consistency.

    scoped_tables = {
        "participants": "version_record_key",
        "acquisitions": "acquisition_id",
        "file_references": "file_ref_id",
        "derivatives": "derivative_id",
        "pairings": "pair_id",
    }

    for table, id_field in scoped_tables.items():

        for index, row in enumerate(
            tables.get(table, [])
        ):

            namespace = row.get("dataset_namespace", "")
            version = row.get("dataset_version", "")
            registry_id = row.get("dataset_record_id", "")

            missing = [
                field
                for field in (
                    "dataset_namespace",
                    "dataset_version",
                    "dataset_record_id",
                )
                if not row.get(field, "").strip()
            ]

            record_id = row.get(id_field, "")

            if missing:

                emit(
                    "I1.namespace_completeness",
                    table,
                    [record_id],
                    [index],
                    "Required dataset identity fields are missing",
                    {"missing_fields": missing},
                )

                continue

            targets = registry.get(registry_id, [])

            if not targets:

                emit(
                    "I1.registry_consistency",
                    table,
                    [record_id],
                    [index],
                    "Dataset registry reference does not exist",
                    {"dataset_record_id": registry_id},
                )

                continue

            if len(targets) > 1:

                emit(
                    "I1.registry_consistency",
                    table,
                    [record_id],
                    [index],
                    "Dataset registry reference is ambiguous",
                    {"dataset_record_id": registry_id},
                    status=FindingStatus.UNVERIFIABLE,
                )

                continue

            target = targets[0]

            if (
                target["dataset_namespace"] != namespace
                or target["dataset_version"] != version
            ):

                emit(
                    "I1.registry_consistency",
                    table,
                    [record_id],
                    [index],
                    "Namespace or version disagrees with registry",
                    {
                        "observed_namespace": namespace,
                        "observed_version": version,

                        "registry_namespace": (
                            target["dataset_namespace"]
                        ),

                        "registry_version": (
                            target["dataset_version"]
                        ),
                    },
                )

    # Rule 3, Rule 4 and Rule 5:
    # Participant identity and canonicalisation.

    canonical_groups = defaultdict(list)
    participant_index = defaultdict(list)

    for index, row in enumerate(
        tables.get("participants", [])
    ):

        participant_id = row.get("participant_id", "")
        namespace = row.get("dataset_namespace", "")
        version = row.get("dataset_version", "")

        record_key = row.get("version_record_key", "")
        dataset_key = row.get("dataset_participant_key", "")

        participant_index[record_key].append(row)

        if not participant_id.strip():

            emit(
                "I1.participant_identity_completeness",
                "participants",
                [record_key],
                [index],
                "Participant identifier is missing",
            )

            continue

        if not namespace.strip() or not version.strip():
            continue

        expected_dataset_key = stable_id(
            namespace,
            participant_id,
        )

        expected_record_key = stable_id(
            namespace,
            version,
            participant_id,
        )

        if (
            dataset_key != expected_dataset_key
            or record_key != expected_record_key
        ):

            emit(
                "I1.participant_key_consistency",
                "participants",
                [record_key],
                [index],
                "Participant identity keys are inconsistent",
                {
                    "participant_id": participant_id,
                    "expected_dataset_key": (
                        expected_dataset_key
                    ),
                    "expected_record_key": (
                        expected_record_key
                    ),
                },
            )

        try:
            canonical = canonicalize_participant_id(participant_id)
        except ValueError:
            emit("I1.invalid_canonical_identifier", "participants",
                 [record_key], [index],
                 "Participant label has no usable canonical form",
                 {"original_identifier": participant_id})
            continue

        canonical_groups[
            (namespace, version, canonical)
        ].append(
            (index, record_key, participant_id)
        )

    for key, members in canonical_groups.items():

        original_labels = {
            member[2] for member in members
        }

        if len(original_labels) > 1:

            emit(
                "I1.canonicalization_collision",
                "participants",
                [member[1] for member in members],
                [member[0] for member in members],
                "Distinct participant labels share a canonical form",
                {
                    "dataset_namespace": key[0],
                    "dataset_version": key[1],
                    "canonical_identifier": key[2],
                    "original_identifiers": sorted(
                        original_labels
                    ),
                },
            )

    # Rule 6, Rule 7 and Rule 8:
    # Acquisition identity consistency.

    acquisition_groups = defaultdict(list)

    for index, row in enumerate(
        tables.get("acquisitions", [])
    ):

        acquisition_id = row.get("acquisition_id", "")
        participant_key = row.get(
            "participant_record_key", ""
        )

        targets = participant_index.get(
            participant_key, []
        )

        if not targets:

            emit(
                "I1.acquisition_participant_consistency",
                "acquisitions",
                [acquisition_id],
                [index],
                "Referenced participant record does not exist",
                {
                    "participant_record_key": participant_key
                },
            )

        elif len(targets) > 1:

            emit(
                "I1.acquisition_participant_consistency",
                "acquisitions",
                [acquisition_id],
                [index],
                "Referenced participant record is ambiguous",
                {
                    "participant_record_key": participant_key
                },
                status=FindingStatus.UNVERIFIABLE,
            )

        else:

            participant = targets[0]

            mismatches = [
                field
                for field in (
                    "dataset_namespace",
                    "dataset_version",
                    "participant_id",
                )
                if row.get(field) != participant.get(field)
            ]

            if mismatches:

                emit(
                    "I1.acquisition_participant_consistency",
                    "acquisitions",
                    [acquisition_id],
                    [index],
                    "Acquisition identity disagrees with participant",
                    {"mismatched_fields": mismatches},
                )

        required_fields = (
            "dataset_namespace", "dataset_version", "participant_id",
            "modality", "datatype", "suffix",
        )
        missing_fields = [
            field for field in required_fields
            if not row.get(field, "").strip()
        ]
        if missing_fields:
            emit("I1.acquisition_key_completeness", "acquisitions",
                 [acquisition_id], [index],
                 "Incomplete logical acquisition key",
                 {"missing_fields": missing_fields})

        try:

            entities = json.loads(
                row.get("bids_entities", "")
            )

            if (
                not isinstance(entities, dict)
                or not all(
                    isinstance(value, str)
                    for value in entities.values()
                )
                or not entities.get("sub", "").strip()
            ):
                raise ValueError("Invalid BIDS entity mapping")

        except (ValueError, TypeError):

            emit(
                "I1.acquisition_entity_consistency",
                "acquisitions",
                [acquisition_id],
                [index],
                "BIDS entity evidence cannot be interpreted",
                status=FindingStatus.UNVERIFIABLE,
            )

            continue

        expected_fields = {
            "participant_id": (
                "sub-" + entities["sub"]
                if entities.get("sub")
                else ""
            ),

            "session_id": (
                "ses-" + entities["ses"]
                if entities.get("ses")
                else ""
            ),

            "task": entities.get("task", ""),
            "acquisition": entities.get("acq", ""),
            "run": entities.get("run", ""),
            "echo": entities.get("echo", ""),
            "direction": entities.get("dir", ""),
            "recording": entities.get("recording", ""),
        }

        entity_mismatches = {
            field: {
                "observed": row.get(field, ""),
                "expected": value,
            }

            for field, value in expected_fields.items()

            if row.get(field, "") != value
        }

        if entity_mismatches:

            emit(
                "I1.acquisition_entity_consistency",
                "acquisitions",
                [acquisition_id],
                [index],
                "Acquisition columns disagree with BIDS entities",
                {"mismatches": entity_mismatches},
            )

        required_key_fields = (
            "dataset_namespace",
            "dataset_version",
            "participant_id",
            "modality",
            "datatype",
            "suffix",
        )

        if any(
            not row.get(field, "").strip()
            for field in required_key_fields
        ):
            continue

        logical_key = (
            row["dataset_namespace"],
            row["dataset_version"],
            row["participant_id"],
            row.get("session_id", ""),
            row["modality"],
            row["datatype"],
            row["suffix"],
            tuple(sorted(entities.items())),
        )

        acquisition_groups[logical_key].append(
            (index, acquisition_id, row.get("source_path", ""))
        )

    for key, members in acquisition_groups.items():

        if len(members) > 1:

            emit(
                "I1.acquisition_key_uniqueness",
                "acquisitions",
                [member[1] for member in members],
                [member[0] for member in members],
                "Logical acquisition key occurs more than once",
                {
                    "acquisition_key": key,
                    "source_paths": [
                        member[2] for member in members
                    ],
                    "count": len(members),
                },
            )

    return findings