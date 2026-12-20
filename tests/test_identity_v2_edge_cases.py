import hashlib
import json
from copy import deepcopy

from neurofusion_qa.identity_v2 import audit_identity_v2
from neurofusion_qa.findings_v2 import FindingStatus

C = FindingStatus.CONFIRMED_VIOLATION
U = FindingStatus.UNVERIFIABLE


def key(*parts):
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def registry(namespace="test:A", version="1"):
    return dict(
        dataset_namespace=namespace,
        dataset_version=version,
        dataset_record_id=key(namespace, version),
    )


def participant(reg, label="sub-01"):
    ns, ver = reg["dataset_namespace"], reg["dataset_version"]
    return dict(
        **reg, participant_id=label,
        dataset_participant_key=key(ns, label),
        version_record_key=key(ns, ver, label),
    )


def acquisition(p, **extra_entities):
    entities = {"sub": p["participant_id"].removeprefix("sub-"),
                "task": "rest", **extra_entities}
    path = p["participant_id"] + "/func/" + "_".join(
        f"{name}-{value}" for name, value in entities.items()
    ) + "_bold.nii.gz"
    return dict(
        dataset_namespace=p["dataset_namespace"],
        dataset_version=p["dataset_version"],
        dataset_record_id=p["dataset_record_id"],
        participant_id=p["participant_id"],
        participant_record_key=p["version_record_key"],
        acquisition_id=key(p["dataset_namespace"],
                           p["dataset_version"], path),
        source_path=path,
        modality="MRI", datatype="func", suffix="bold",
        session_id="ses-" + entities["ses"] if "ses" in entities else "",
        task=entities["task"], acquisition=entities.get("acq", ""),
        run=entities.get("run", ""), echo=entities.get("echo", ""),
        direction=entities.get("dir", ""),
        recording=entities.get("recording", ""),
        bids_entities=json.dumps(entities),
    )


def bundle():
    r = registry()
    p = participant(r)
    return {
        "dataset_registry": [r],
        "participants": [p, participant(r, "sub-02")],
        "acquisitions": [acquisition(p, dir="AP")],
    }


def expect(t, rule, table, indices, status=C):
    matches = [
        f for f in audit_identity_v2(t)
        if f.rule_id == "I1." + rule and f.table == table
        and f.status == status and f.row_indices == tuple(indices)
    ]
    assert matches, (rule, table, indices, audit_identity_v2(t))
    return matches[0]


def test_clean_and_metadata_only():
    t = bundle()
    before = deepcopy(t)
    assert audit_identity_v2(t) == []
    assert t == before


def test_missing_namespace():
    t = bundle()
    t["participants"][0]["dataset_namespace"] = ""
    expect(t, "namespace_completeness", "participants", [0])


def test_registry_conflict():
    t = bundle()
    t["participants"][0]["dataset_namespace"] = "test:B"
    expect(t, "registry_consistency", "participants", [0])


def test_missing_participant_label():
    t = bundle()
    t["participants"][0]["participant_id"] = ""
    expect(t, "participant_identity_completeness", "participants", [0])


def test_invalid_canonical_identifier():
    t = bundle()
    t["participants"].append(participant(t["dataset_registry"][0], "sub-"))
    expect(t, "invalid_canonical_identifier", "participants", [2])


def test_canonical_collision():
    t = bundle()
    t["participants"].append(participant(t["dataset_registry"][0], "sub-001"))
    f = expect(t, "canonicalization_collision", "participants", [0, 2])
    assert set(f.evidence["original_identifiers"]) == {"sub-01", "sub-001"}
    assert f.record_ids == tuple(
        t["participants"][i]["version_record_key"] for i in (0, 2)
    )


def test_incorrect_participant_key():
    t = bundle()
    t["participants"][0]["version_record_key"] = "wrong"
    expect(t, "participant_key_consistency", "participants", [0])


def test_same_label_different_datasets():
    t = bundle()
    r = registry("test:B")
    t["dataset_registry"].append(r)
    t["participants"].append(participant(r))
    assert audit_identity_v2(t) == []


def test_same_label_different_versions():
    t = bundle()
    r = registry(version="2")
    t["dataset_registry"].append(r)
    p = participant(r)
    t["participants"].append(p)
    assert p["dataset_participant_key"] == t["participants"][0]["dataset_participant_key"]
    assert p["version_record_key"] != t["participants"][0]["version_record_key"]
    assert audit_identity_v2(t) == []


def test_duplicate_acquisition_key():
    t = bundle()
    a = deepcopy(t["acquisitions"][0])
    a["acquisition_id"] = "different-id"
    t["acquisitions"].append(a)
    expect(t, "acquisition_key_uniqueness", "acquisitions", [0, 1])


def test_repeated_valid_acquisitions():
    p = bundle()["participants"][0]
    for entity, values in {
        "run": ("1", "2"), "echo": ("1", "2"),
        "dir": ("AP", "PA"), "ses": ("1", "2"),
        "recording": ("a", "b"), "acq": ("a", "b"),
    }.items():
        t = bundle()
        t["acquisitions"] = [
            acquisition(p, **{entity: value}) for value in values
        ]
        assert audit_identity_v2(t) == [], entity


def test_missing_participant_reference():
    t = bundle()
    t["acquisitions"][0]["participant_record_key"] = "absent"
    expect(t, "acquisition_participant_consistency", "acquisitions", [0])


def test_wrong_participant_reference():
    t = bundle()
    t["acquisitions"][0]["participant_record_key"] = (
        t["participants"][1]["version_record_key"]
    )
    expect(t, "acquisition_participant_consistency", "acquisitions", [0])


def test_unverifiable_entity_evidence():
    for value in ("", "{", "{}", '{"sub": 1}', "[]"):
        t = bundle()
        t["acquisitions"][0]["bids_entities"] = value
        expect(t, "acquisition_entity_consistency", "acquisitions", [0], U)


def test_conflicting_entity_values():
    t = bundle()
    t["acquisitions"][0]["direction"] = "PA"
    expect(t, "acquisition_entity_consistency", "acquisitions", [0])


def test_missing_required_acquisition_field():
    t = bundle()
    t["acquisitions"][0]["suffix"] = ""
    expect(t, "acquisition_key_completeness", "acquisitions", [0])


def test_duplicate_identity_ids():
    for table in ("dataset_registry", "participants", "acquisitions"):
        t = bundle()
        last = len(t[table])
        t[table].append(deepcopy(t[table][0]))
        expect(t, "record_id_uniqueness", table, [0, last])


def test_duplicate_registry_scope():
    t = bundle()
    r = deepcopy(t["dataset_registry"][0])
    r["dataset_record_id"] = "different-id"
    t["dataset_registry"].append(r)
    expect(t, "registry_scope_uniqueness", "dataset_registry", [0, 1])


def test_blank_registry_scope():
    t = bundle()
    t["dataset_registry"][0]["dataset_version"] = ""
    expect(t, "namespace_completeness", "dataset_registry", [0])


def test_blank_acquisition_id():
    t = bundle()
    t["acquisitions"][0]["acquisition_id"] = ""
    expect(t, "record_id_completeness", "acquisitions", [0])
