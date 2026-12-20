import hashlib
import json
import subprocess
import tempfile
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.findings_v2 import FindingStatus as S
from neurofusion_qa.pairing_v2 import (
    audit_pairing_v2, load_identity_evidence, load_pairing_policy,
    parse_identity_evidence, parse_pairing_policy,
)
from neurofusion_qa.identity_v2 import stable_id
from scripts.build_pairing_evidence_v2 import extract_snapshot

A, B = "test:multimodal", "test:eeg-only"
V = "1"
RULE = "same_dataset_participant_and_task"
SESSION = "separate_acquisition_sessions_allowed"
POLICY_PATH = Path(__file__).resolve().parents[1] / "config/pairing_policy_v2.json"


def policy(task_rule="same_task", session_rule="allow_separate"):
    item = dict(dataset_namespace=A, dataset_version=V, applicable=True,
                pairing_policy=RULE, session_policy=SESSION,
                left_modality="EEG", right_modality="MRI",
                task_rule=task_rule, session_rule=session_rule)
    if task_rule == "allowed_pairs":
        item["allowed_task_pairs"] = [["rest", "memory"]]
    return {
        "policy_version": "1.0",
        "datasets": [item, dict(dataset_namespace=B, dataset_version=V, applicable=False)],
    }


def acquisition(label, modality, *, ns=A, task="rest", session="", direction=""):
    path = f"{label}/{modality}/{task}/{session}/{direction}"
    return dict(
        acquisition_id=stable_id(ns, V, path),
        dataset_namespace=ns, dataset_version=V, participant_id=label,
        participant_record_key=stable_id(ns, V, label), modality=modality,
        source_path=path, task=task, session_id=session, direction=direction,
    )


def edge(left, right, pair_id="pair1"):
    return dict(pair_id=pair_id, dataset_namespace=left["dataset_namespace"],
                dataset_version=V, left_acquisition_id=left["acquisition_id"],
                right_acquisition_id=right["acquisition_id"],
                participant_record_key=left["participant_record_key"],
                participant_id=left["participant_id"], pairing_policy=RULE,
                session_policy=SESSION, task=left["task"])


def bundle():
    e1 = acquisition("sub-01", "EEG", session="ses-eeg")
    m1 = acquisition("sub-01", "MRI", session="ses-mri", direction="AP")
    e2 = acquisition("sub-02", "EEG", session="ses-eeg")
    m2 = acquisition("sub-02", "MRI", session="ses-mri", direction="PA")
    return {
        "dataset_registry": [dict(dataset_record_id="ds-A", dataset_namespace=A, dataset_version=V),
                             dict(dataset_record_id="ds-B", dataset_namespace=B, dataset_version=V)],
        "acquisitions": [e1, m1, e2, m2],
        "pairings": [edge(e1, m1, "pair1"), edge(e2, m2, "pair2")],
    }


def artifact(t):
    return dict(
        evidence_version="1.0", origin="synthetic_independent_reference_fixture",
        assertions=[dict(deepcopy(a), assertion_id="assert-" + a["acquisition_id"],
                         evidence_source="synthetic_reference",
                         source_revision="fixture-v1") for a in t["acquisitions"]],
    )


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def review_for(obj, selected=None):
    return dict(review_version="1.0", evidence_sha256=digest(obj),
                reviewer="synthetic_test_reviewer", review_date="2026-01-01",
                review_method="fixture-only test approval",
                approved_assertion_ids=selected if selected is not None else
                [row["assertion_id"] for row in obj["assertions"]])


def approved(t, selected=None):
    obj = artifact(t)
    rev = review_for(obj, selected)
    return parse_identity_evidence(obj, digest(obj), rev, digest(rev))


def outcomes(t, ev=None, spec=None):
    return audit_pairing_v2(t, parse_pairing_policy(spec or policy()),
                            ev if ev is not None else load_identity_evidence())


def pairs(findings):
    return [f for f in findings if f.table == "pairings"]


def test_approved_pair_and_separate_sessions_are_valid():
    t = bundle()
    ev = approved(t)
    assert all(f.status == S.VALID_RELATIONSHIP for f in pairs(outcomes(t, ev)))


def test_one_eeg_to_multiple_mri_directions():
    t = bundle()
    left = t["acquisitions"][0]
    m = acquisition("sub-01", "MRI", session="ses-mri", direction="PA")
    t["acquisitions"].append(m)
    t["pairings"].append(edge(left, m, "pair3"))
    assert all(f.status == S.VALID_RELATIONSHIP for f in pairs(outcomes(t, approved(t))))


def test_missing_evidence_is_unverifiable_even_for_matching_labels():
    f = pairs(outcomes(bundle()))
    assert all(x.status == S.UNVERIFIABLE for x in f)


def test_candidate_evidence_cannot_approve_itself():
    t = bundle()
    obj = artifact(t)
    for p in t["pairings"]:
        p["review_status"] = "approved"
        p["independent_identity_evidence_id"] = "claimed"
    ev = parse_identity_evidence(obj, digest(obj))
    assert all(f.status == S.UNVERIFIABLE for f in pairs(outcomes(t, ev)))


def test_cardinality_preserving_permutation_is_detected_with_reviewed_evidence():
    t = bundle()
    ev = approved(t)
    t["pairings"][0]["right_acquisition_id"], t["pairings"][1]["right_acquisition_id"] = (
        t["pairings"][1]["right_acquisition_id"], t["pairings"][0]["right_acquisition_id"]
    )
    f = pairs(outcomes(t, ev))
    assert [x.record_ids for x in f] == [("pair1",), ("pair2",)]
    assert all(x.status == S.CONFIRMED_VIOLATION for x in f)
    assert all("independently_supported_participant_mismatch" in x.evidence["violations"] for x in f)


def test_same_permutation_without_evidence_is_unverifiable():
    t = bundle()
    t["pairings"][0]["right_acquisition_id"] = t["acquisitions"][3]["acquisition_id"]
    f = pairs(outcomes(t))[0]
    assert f.status == S.UNVERIFIABLE
    assert "manifest_participant_keys_missing_or_disagree" in f.evidence["manifest_observations"]


def test_evidence_bound_to_original_acquisition_not_mutable_owner():
    t = bundle()
    ev = approved(t)
    t["acquisitions"][1]["participant_id"] = "sub-02"
    t["acquisitions"][1]["participant_record_key"] = t["acquisitions"][2]["participant_record_key"]
    f = pairs(outcomes(t, ev))[0]
    assert f.status == S.CONFIRMED_VIOLATION
    assert "right_acquisition_disagrees_with_reviewed_evidence" in f.evidence["violations"]


def test_claimed_pair_participant_conflicts_with_reviewed_owner():
    t = bundle()
    ev = approved(t)
    t["pairings"][0]["participant_id"] = "sub-02"
    f = pairs(outcomes(t, ev))[0]
    assert f.status == S.CONFIRMED_VIOLATION


def test_partial_review_does_not_confirm_both_identities():
    t = bundle()
    selected = ["assert-" + t["acquisitions"][0]["acquisition_id"]]
    f = pairs(outcomes(t, approved(t, selected)))[0]
    assert f.status == S.UNVERIFIABLE
    assert f.evidence["identity_evidence"]["left"]["reviewed"] is True
    assert f.evidence["identity_evidence"]["right"]["reviewed"] is False


def test_different_dataset_scope_is_not_identity_equivalence():
    t = bundle()
    t["acquisitions"][1]["dataset_namespace"] = B
    f = pairs(outcomes(t))[0]
    assert f.status == S.CONFIRMED_VIOLATION
    assert "incompatible_dataset_record_scopes" in f.evidence["violations"]


def test_eeg_only_dataset_is_not_applicable():
    f = outcomes(bundle())
    n = [x for x in f if x.status == S.NOT_APPLICABLE]
    assert len(n) == 1 and n[0].record_ids == ("ds-B",)


def test_pair_in_nonapplicable_scope_is_prohibited():
    t = bundle()
    l = acquisition("sub-01", "EEG", ns=B)
    r = acquisition("sub-01", "MRI", ns=B)
    t["acquisitions"] += [l, r]
    t["pairings"].append(edge(l, r, "pair3"))
    assert pairs(outcomes(t))[-1].status == S.CONFIRMED_VIOLATION


def test_task_conflict_without_identity_evidence_is_policy_violation():
    t = bundle()
    t["acquisitions"][1]["task"] = "memory"
    f = pairs(outcomes(t))[0]
    assert f.status == S.CONFIRMED_VIOLATION
    assert "task_policy_incompatible" in f.evidence["violations"]


def test_configurable_allowed_task_pairs():
    l, r = acquisition("sub-01", "EEG"), acquisition("sub-01", "MRI", task="memory")
    t = bundle()
    t["acquisitions"], t["pairings"] = [l, r], [edge(l, r)]
    f = pairs(outcomes(t, approved(t), policy("allowed_pairs")))[0]
    assert f.status == S.VALID_RELATIONSHIP


def test_same_session_policy_rejects_known_different_sessions():
    t = bundle()
    f = pairs(outcomes(t, approved(t), policy(session_rule="same_session")))[0]
    assert f.status == S.CONFIRMED_VIOLATION
    assert "session_policy_incompatible" in f.evidence["violations"]


def test_missing_session_is_unverifiable_under_same_session_policy():
    l, r = acquisition("sub-01", "EEG"), acquisition("sub-01", "MRI")
    t = bundle()
    t["acquisitions"], t["pairings"] = [l, r], [edge(l, r)]
    f = pairs(outcomes(t, approved(t), policy(session_rule="same_session")))[0]
    assert f.status == S.UNVERIFIABLE


def test_mutable_pair_policy_cannot_relax_task_constraint():
    t = bundle()
    t["pairings"][0]["pairing_policy"] = "accept_all"
    f = pairs(outcomes(t, approved(t)))[0]
    assert "pairing_policy_declaration_conflict" in f.evidence["violations"]


def test_wrong_modality_is_confirmed():
    t = bundle()
    t["acquisitions"][1]["modality"] = "EEG"
    assert pairs(outcomes(t))[0].status == S.CONFIRMED_VIOLATION


def test_unresolved_endpoint_does_not_assert_identity_mismatch():
    t = bundle()
    t["pairings"][0]["right_acquisition_id"] = "unknown"
    f = pairs(outcomes(t))[0]
    assert f.status == S.UNVERIFIABLE


def test_duplicate_endpoint_is_unverifiable():
    t = bundle()
    t["acquisitions"].append(deepcopy(t["acquisitions"][1]))
    assert pairs(outcomes(t))[0].status == S.UNVERIFIABLE


def must_reject(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("Malformed independent input accepted")


def test_review_must_match_evidence_digest():
    obj = artifact(bundle())
    rev = review_for(obj)
    rev["evidence_sha256"] = "wrong"
    must_reject(lambda: parse_identity_evidence(obj, digest(obj), rev, digest(rev)))


def test_unknown_approval_id_is_rejected():
    obj = artifact(bundle())
    rev = review_for(obj, ["unknown"])
    must_reject(lambda: parse_identity_evidence(obj, digest(obj), rev, digest(rev)))


def test_duplicate_evidence_assertions_are_rejected():
    obj = artifact(bundle())
    obj["assertions"].append(deepcopy(obj["assertions"][0]))
    must_reject(lambda: parse_identity_evidence(obj, digest(obj)))


def test_wrong_evidence_path_binding_is_rejected():
    obj = artifact(bundle())
    obj["assertions"][0]["source_path"] = "different"
    must_reject(lambda: parse_identity_evidence(obj, digest(obj)))


def test_review_without_evidence_is_rejected():
    must_reject(lambda: load_identity_evidence(review_path=Path("unused")))


def test_valid_policy_load_and_hash():
    rules, sha = load_pairing_policy(POLICY_PATH)
    assert sha == hashlib.sha256(POLICY_PATH.read_bytes()).hexdigest()
    assert rules[("openneuro:ds004796", "1.1.0")].applicable
    assert not rules[("openneuro:ds004504", "1.0.9")].applicable


def test_unknown_policy_does_not_claim_valid_pair():
    t = bundle()
    spec = policy()
    spec["datasets"].pop(0)
    assert pairs(outcomes(t, approved(t), spec))[0].status == S.UNVERIFIABLE


def test_pairing_audit_preserves_inputs():
    t = bundle()
    ev = approved(t)
    before = deepcopy(t)
    before_evidence = deepcopy(ev.assertions)
    outcomes(t, ev)
    assert t == before and ev.assertions == before_evidence


def test_snapshot_evidence_uses_committed_paths_not_working_tree():
    with tempfile.TemporaryDirectory() as directory:
        repo = Path(directory)
        def g(*args):
            return subprocess.check_output(["git", "-C", str(repo), *args],
                                           stderr=subprocess.STDOUT, text=True).strip()
        g("init", "-q")
        g("config", "user.email", "fixture@example.invalid")
        g("config", "user.name", "Fixture")
        (repo / "participants.tsv").write_text("participant_id\nsub-01\n")
        (repo / "dataset_description.json").write_text(json.dumps(
            {"DatasetDOI": "doi:10.0000/fixture"}
        ))
        for rel in ("sub-01/eeg/sub-01_task-rest_eeg.vhdr",
                    "sub-01/func/sub-01_task-rest_dir-AP_bold.nii.gz"):
            path = repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic placeholder")
        g("add", ".")
        g("commit", "-qm", "fixture")
        g("tag", "1.0.0")
        spec = dict(dataset_accession="ds000001", dataset_namespace="test:git",
                    dataset_version="1.0.0", git_commit=g("rev-parse", "HEAD"),
                    dataset_doi="10.0000/fixture")
        (repo / "participants.tsv").write_text("participant_id\nsub-99\n")
        rows = extract_snapshot(repo, spec)
        assert len(rows) == 2 and {r["participant_id"] for r in rows} == {"sub-01"}
        assert {r["modality"] for r in rows} == {"EEG", "MRI"}
