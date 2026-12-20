import pytest

from neurofusion_qa.manifest_v2 import (
    ManifestSchemaError,
    load_manifest_bundle,
    load_table,
    validate_reference_integrity,
)


@pytest.fixture
def schema():

    return {
        "schema_version": "2.0-draft",
        "tables": {
            "participants": {
                "columns": ["participant_id"],
                "primary_key": ["participant_id"],
                "foreign_keys": [],
            },

            "acquisitions": {
                "columns": [
                    "acquisition_id",
                    "participant_id",
                ],

                "primary_key": ["acquisition_id"],

                "foreign_keys": [
                    {
                        "field": "participant_id",
                        "target_table": "participants",
                        "target_field": "participant_id",
                        "nullable": False,
                    }
                ],
            },
        },
    }


def test_valid_relationship(schema):

    tables = {
        "participants": [
            {"participant_id": "sub-01"},
        ],

        "acquisitions": [
            {
                "acquisition_id": "A1",
                "participant_id": "sub-01",
            },
            {
                "acquisition_id": "A2",
                "participant_id": "sub-01",
            },
        ],
    }

    assert validate_reference_integrity(
        tables, schema
    ) == []


def test_duplicate_primary_key(schema):

    tables = {
        "participants": [
            {"participant_id": "sub-01"},
            {"participant_id": "sub-01"},
        ],

        "acquisitions": [],
    }

    findings = validate_reference_integrity(
        tables, schema
    )

    assert any(
        f["type"] == "duplicate_primary_key"
        for f in findings
    )


def test_foreign_key_violation(schema):

    tables = {
        "participants": [
            {"participant_id": "sub-01"},
        ],

        "acquisitions": [
            {
                "acquisition_id": "A1",
                "participant_id": "sub-99",
            },
        ],
    }

    findings = validate_reference_integrity(
        tables, schema
    )

    assert any(
        f["type"] == "foreign_key_violation"
        for f in findings
    )


def test_loader_preserves_duplicates(tmp_path, schema):

    (tmp_path / "participants.tsv").write_text(
        "participant_id\nsub-01\nsub-01\n",
        encoding="utf-8",
    )

    (tmp_path / "acquisitions.tsv").write_text(
        "acquisition_id\tparticipant_id\n",
        encoding="utf-8",
    )

    tables = load_manifest_bundle(
        tmp_path, schema
    )

    assert len(tables["participants"]) == 2


def test_missing_required_column(tmp_path):

    path = tmp_path / "participants.tsv"

    path.write_text(
        "wrong_column\nsub-01\n",
        encoding="utf-8",
    )

    with pytest.raises(ManifestSchemaError):

        load_table(path, ["participant_id"])


def test_missing_manifest(tmp_path, schema):

    with pytest.raises(ManifestSchemaError):

        load_manifest_bundle(
            tmp_path, schema
        )


def test_nullable_foreign_key(schema):

    schema["tables"]["acquisitions"][
        "foreign_keys"
    ][0]["nullable"] = True

    tables = {
        "participants": [],

        "acquisitions": [
            {
                "acquisition_id": "A1",
                "participant_id": "",
            },
        ],
    }

    assert validate_reference_integrity(
        tables, schema
    ) == []


def test_duplicate_column_names(tmp_path):

    path = tmp_path / "participants.tsv"

    path.write_text(
        "participant_id\tparticipant_id\n"
        "sub-01\tsub-01\n",
        encoding="utf-8",
    )

    with pytest.raises(ManifestSchemaError):

        load_table(path, ["participant_id"])