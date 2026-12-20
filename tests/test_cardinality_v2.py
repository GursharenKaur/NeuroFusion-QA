import json
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.cardinality_v2 import (
    audit_cardinality_v2, load_join_policy, parse_join_policy,
)
from neurofusion_qa.findings_v2 import FindingStatus

C = FindingStatus.CONFIRMED_VIOLATION
U = FindingStatus.UNVERIFIABLE
DEFAULT = Path(__file__).resolve().parents[1] / "config" / "join_policy_v2.json"


def audit(tables):
    rules, _ = load_join_policy(DEFAULT)
    return audit_cardinality_v2(tables, rules)


def bundle():
    # Fictional record identifiers. Multiple EEG windows and MRI directions,
    # metadata-only participants, and EEG-only participants are permitted.
    acquisitions = [
        {"acquisition_id": a, "participant_record_key": p}
        for a, p in (("e1", "p1"), ("mr1", "p1"), ("mr2", "p1"), ("e2", "p2"))
    ]
    return {
        "participants": [{"version_record_key": p} for p in ("p1", "p2", "p3")],
        "acquisitions": acquisitions,
        "file_references": [
            {"file_ref_id": f} for f in ("f-e1", "f-mr1", "f-mr2", "f-e2", "c1", "d1", "d2")
        ],
        "acquisition_files": [
            {"acquisition_id": a["acquisition_id"],
             "file_ref_id": "f-" + a["acquisition_id"], "file_role": "anchor"}
            for a in acquisitions
        ] + [
            {"acquisition_id": "e1", "file_ref_id": "c1", "file_role": "companion"}
        ],
        "pairings": [
            {"pair_id": pair, "left_acquisition_id": "e1",
             "right_acquisition_id": m, "expected_cardinality": "one_to_many"}
            for pair, m in (("pair1", "mr1"), ("pair2", "mr2"))
        ],
        "derivatives": [
            {"derivative_id": d, "participant_record_key": "p1"}
            for d in ("d1", "d2")
        ],
    }


def matches(findings, code, relationship, status=C):
    return [f for f in findings if
            f.rule_id == "I2." + code and f.status == status
            and f.evidence["relationship"] == relationship]


def test_valid_optional_and_repeated_acquisitions():
    t = bundle()
    snapshot = deepcopy(t)
    assert audit(t) == []
    assert t == snapshot


def test_optional_pair_table_can_be_empty():
    t = bundle()
    t["pairings"] = []
    assert audit(t) == []


def test_shared_companion_is_permitted_by_policy():
    t = bundle()
    t["acquisition_files"].append({
        "acquisition_id": "e2", "file_ref_id": "c1", "file_role": "companion",
    })
    assert audit(t) == []


def test_one_mri_to_multiple_eeg_violates_one_to_many():
    t = bundle()
    t["pairings"].append({
        "pair_id": "pair3", "left_acquisition_id": "e2",
        "right_acquisition_id": "mr1", "expected_cardinality": "one_to_many",
    })
    found = matches(audit(t), "maximum_cardinality", "cross_modal_pairing")
    assert len(found) == 1
    assert found[0].record_ids == ("pair1", "pair3")
    assert found[0].row_indices == (0, 2)
    assert found[0].evidence["side"] == "right"


def test_duplicate_pair_is_not_distinct_degree():
    t = bundle()
    clone = dict(t["pairings"][0], pair_id="clone")
    t["pairings"].append(clone)
    f = audit(t)
    assert matches(f, "duplicate_relationship", "cross_modal_pairing")
    assert not matches(f, "maximum_cardinality", "cross_modal_pairing")


def test_cardinality_declaration_cannot_override_external_policy():
    t = bundle()
    t["pairings"].append({
        "pair_id": "pair3", "left_acquisition_id": "e2",
        "right_acquisition_id": "mr1", "expected_cardinality": "many_to_many",
    })
    f = audit(t)
    assert matches(f, "cardinality_policy_conflict", "cross_modal_pairing")
    assert matches(f, "maximum_cardinality", "cross_modal_pairing")


def test_missing_required_anchor():
    t = bundle()
    t["acquisition_files"].pop(0)
    f = matches(audit(t), "minimum_cardinality", "acquisition_anchor")
    assert len(f) == 1 and f[0].record_ids == ("e1",)
    assert f[0].table == "acquisitions"


def test_second_anchor_is_prohibited():
    t = bundle()
    t["acquisition_files"].append({
        "acquisition_id": "e1", "file_ref_id": "c1", "file_role": "anchor"
    })
    f = matches(audit(t), "maximum_cardinality", "acquisition_anchor")
    assert len(f) == 1 and f[0].evidence["side"] == "left"


def test_same_anchor_cannot_belong_to_two_acquisitions():
    t = bundle()
    t["acquisition_files"][1]["file_ref_id"] = "f-e1"
    f = matches(audit(t), "maximum_cardinality", "acquisition_anchor")
    assert len(f) == 1 and f[0].evidence["side"] == "right"


def test_dangling_pair_reference_is_confirmed():
    t = bundle()
    t["pairings"][0]["right_acquisition_id"] = "unknown"
    f = matches(audit(t), "missing_endpoint", "cross_modal_pairing")
    assert len(f) == 1 and f[0].record_ids == ("pair1",)


def test_ambiguous_pair_reference_is_unverifiable():
    t = bundle()
    t["acquisitions"].append(deepcopy(t["acquisitions"][1]))
    f = matches(audit(t), "ambiguous_endpoint", "cross_modal_pairing", U)
    assert len(f) == 1 and f[0].record_ids == ("pair1",)


def test_unresolved_anchor_does_not_imply_no_declared_relationship():
    t = bundle()
    t["acquisition_files"][0]["file_ref_id"] = "missing"
    f = audit(t)
    assert matches(f, "missing_endpoint", "acquisition_anchor")
    assert matches(f, "minimum_cardinality_unverifiable", "acquisition_anchor", U)
    assert not matches(f, "minimum_cardinality", "acquisition_anchor")


def test_wrong_participant_reference():
    t = bundle()
    t["acquisitions"][0]["participant_record_key"] = "absent"
    f = matches(audit(t), "missing_endpoint", "participant_acquisition")
    assert len(f) == 1 and f[0].record_ids == ("e1",)


def test_derivative_optional_but_existing_derivative_requires_participant():
    t = bundle()
    t["derivatives"][0]["participant_record_key"] = ""
    f = matches(audit(t), "missing_endpoint", "participant_derivative")
    assert len(f) == 1 and f[0].record_ids == ("d1",)


def generic(cardinality, left_min=0, right_min=0):
    return {
        "policy_version": "1.0",
        "relationships": [{
            "name": "test", "edge_table": "edges", "edge_id_fields": ["id"],
            "left": {"table": "left", "key": "id", "edge_field": "l", "minimum": left_min},
            "right": {"table": "right", "key": "id", "edge_field": "r", "minimum": right_min},
            "cardinality": cardinality,
        }],
    }


def graph(pairs):
    return {
        "left": [{"id": "l1"}, {"id": "l2"}],
        "right": [{"id": "r1"}, {"id": "r2"}],
        "edges": [{"id": str(i), "l": l, "r": r} for i, (l, r) in enumerate(pairs)],
    }


def test_many_to_one_supported():
    t = graph([("l1", "r1"), ("l2", "r1")])
    rules = parse_join_policy(generic("many_to_one"))
    assert audit_cardinality_v2(t, rules) == []
    t["edges"].append({"id": "2", "l": "l1", "r": "r2"})
    f = matches(audit_cardinality_v2(t, rules), "maximum_cardinality", "test")
    assert len(f) == 1 and f[0].evidence["side"] == "left"


def test_required_minimum_distinct_from_optional():
    t = graph([("l1", "r1")])
    rules = parse_join_policy(generic("one_to_one", left_min=1, right_min=0))
    f = audit_cardinality_v2(t, rules)
    assert len(f) == 1 and f[0].record_ids == ("l2",)


def test_many_to_many_supported():
    t = graph([("l1", "r1"), ("l1", "r2"), ("l2", "r1"), ("l2", "r2")])
    rules = parse_join_policy(generic("many_to_many"))
    assert audit_cardinality_v2(t, rules) == []


def test_malformed_policy_is_rejected():
    for bad in (generic("unsupported"), generic("one_to_one", left_min=2),
                generic("one_to_many", right_min=-1)):
        try:
            parse_join_policy(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("Invalid policy accepted")


def test_missing_manifest_is_rejected_not_silently_ignored():
    t = bundle()
    del t["pairings"]
    try:
        audit(t)
    except ValueError as exc:
        assert "pairings" in str(exc)
    else:
        raise AssertionError("Missing required table was ignored")


def test_wrong_configured_column_is_rejected():
    t = graph([("l1", "r1")])
    spec = generic("one_to_one")
    spec["relationships"][0]["right"]["edge_field"] = "wrong"
    try:
        audit_cardinality_v2(t, parse_join_policy(spec))
    except ValueError as exc:
        assert "wrong" in str(exc)
    else:
        raise AssertionError("Nonexistent policy column was ignored")


def test_policy_hash_matches_bytes():
    import hashlib
    rules, digest = load_join_policy(DEFAULT)
    assert len(rules) == 5
    assert digest == hashlib.sha256(DEFAULT.read_bytes()).hexdigest()


def test_distinct_wrong_pair_can_pass_i2_cardinality_only():
    # I3 must check identity; I2 must not claim every well-shaped join is true.
    t = bundle()
    t["pairings"][0]["left_acquisition_id"] = "e2"
    assert audit(t) == []
