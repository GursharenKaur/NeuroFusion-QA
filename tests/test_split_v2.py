import hashlib
import json
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.findings_v2 import FindingStatus as S
from neurofusion_qa.identity_v2 import stable_id
from neurofusion_qa.lineage_v2 import load_lineage_policy
from neurofusion_qa.split_v2 import (
    audit_split_v2, load_split_policy, load_equivalence_evidence,
    parse_split_policy, parse_equivalence_evidence,
)
from scripts.build_split_fixtures_v2 import build_memberships

ROOT = Path(__file__).resolve().parents[1]
LP, _ = load_lineage_policy(ROOT / "config/lineage_policy_v2.json")
AN = "test_analysis"


def spec(**overrides):
    value = dict(analysis_id=AN, allowed_scopes=[], allowed_folds=["0", "1"],
                 context_rule="per_fold", split_roles={"train": ["training"], "test": ["evaluation"]},
                 incompatible_splits=[["train", "test"]], subject_independence=True,
                 source_independence=True, derivative_independence=True,
                 verified_content_independence=False)
    value.update(overrides)
    return dict(policy_version="1.0", analyses=[value])


def person(label, ns="test:A", ver="1"):
    return dict(participant_id=label, dataset_namespace=ns, dataset_version=ver,
                version_record_key=stable_id(ns, ver, label),
                dataset_participant_key=stable_id(ns, label))


def participant_key(t, index):
    return t["participants"][index]["version_record_key"]


def file_ref(fid, path, p, *, verified=True, data=None):
    h = hashlib.sha256((data or fid).encode()).hexdigest()
    return dict(file_ref_id=fid, file_path=path, dataset_namespace=p["dataset_namespace"],
                dataset_version=p["dataset_version"], hash_algorithm="SHA256",
                declared_content_hash=h, verified_content_hash=h if verified else "",
                content_verification_status="verified" if verified else "not_verified")


def source(aid, p, fid):
    return dict(acquisition_id=aid, participant_record_key=p["version_record_key"],
                dataset_namespace=p["dataset_namespace"], dataset_version=p["dataset_version"],
                modality="EEG", source_file_ref_id=fid)


def derivative(did, p, parent, fid=None, selector=None):
    parents = json.dumps([parent]) if parent else "[]"
    config = {} if selector is None else {"output_selector": selector}
    return dict(derivative_id=did, participant_record_key=p["version_record_key"],
                dataset_namespace=p["dataset_namespace"], dataset_version=p["dataset_version"],
                file_ref_id=fid or did, derivative_path="derivatives/" + (fid or did),
                processing_configuration=json.dumps(config), declared_parent_ids=parents,
                parent_source_ids=parents, candidate_parent_ids="[]")


def membership(mid, p, split, *, fold="0", analysis=AN, aid="", did=""):
    return dict(membership_id=mid, participant_record_key=p["version_record_key"],
                acquisition_id=aid, derivative_id=did, analysis_id=analysis,
                fold=fold, split=split, analysis_role="training" if split == "train" else "evaluation",
                evidence_origin="synthetic_test_fixture")


def bundle():
    p1, p2 = person("sub-01"), person("sub-02")
    return dict(participants=[p1, p2], participant_equivalence=[],
                acquisitions=[source("a1", p1, "f1"), source("a2", p2, "f2")],
                acquisition_files=[dict(acquisition_id=a, file_ref_id=f, file_role="anchor")
                                   for a, f in (("a1", "f1"), ("a2", "f2"))],
                file_references=[file_ref("f1", "sub-01/raw.set", p1),
                                 file_ref("f2", "sub-02/raw.set", p2)],
                derivatives=[derivative("d1", p1, "a1"), derivative("d2", p1, "a1"),
                             derivative("d3", p2, "a2")],
                splits=[membership("m1", p1, "train", aid="a1"),
                        membership("m2", p2, "test", aid="a2")])


def run(t, policy=None, evidence=None):
    return audit_split_v2(t, parse_split_policy(policy or spec()),
                          evidence or load_equivalence_evidence(), LP)


def hits(results, rule, status=S.CONFIRMED_VIOLATION):
    return [f for f in results if f.rule_id == "I5." + rule and f.status == status]


def expect(t, rule, status=S.CONFIRMED_VIOLATION, *, policy=None, evidence=None):
    found = hits(run(t, policy, evidence), rule, status)
    assert found, (rule, run(t, policy, evidence))
    return found


def test_valid_subject_independent_split():
    f = run(bundle())
    assert len(f) == 1 and f[0].status == S.VALID_RELATIONSHIP


def test_subject_overlap_inside_same_fold():
    t = bundle()
    t["splits"][1] = membership("m2", t["participants"][0], "test")
    f = expect(t, "participant_overlap")[0]
    assert f.record_ids == ("m1", "m2")


def test_reuse_across_folds_is_valid():
    t = bundle()
    p1, p2 = t["participants"]
    t["splits"] += [membership("m3", p1, "test", fold="1"),
                    membership("m4", p2, "train", fold="1")]
    assert all(f.status == S.VALID_RELATIONSHIP for f in run(t))


def test_whole_analysis_context_detects_overlap_across_fold_labels():
    t = bundle()
    p1, p2 = t["participants"]
    t["splits"] += [membership("m3", p1, "test", fold="1"),
                    membership("m4", p2, "train", fold="1")]
    expect(t, "participant_overlap", policy=spec(context_rule="whole_analysis"))


def test_same_person_multiple_units_same_split_is_valid():
    t = bundle()
    p1 = t["participants"][0]
    t["splits"] += [membership("m3", p1, "train", did="d1"),
                    membership("m4", p1, "train", did="d2")]
    assert all(f.status == S.VALID_RELATIONSHIP for f in run(t))


def test_different_analysis_ids_are_separate():
    t = bundle()
    p1, p2 = t["participants"]
    other = dict(spec()["analyses"][0], analysis_id="other")
    t["splits"] += [membership("m3", p1, "test", analysis="other"),
                    membership("m4", p2, "train", analysis="other")]
    policy = spec()
    policy["analyses"].append(other)
    assert all(f.status == S.VALID_RELATIONSHIP for f in run(t, policy))


def test_source_overlap_detected_despite_conflicting_membership_owner():
    t = bundle()
    t["splits"][1]["acquisition_id"] = "a1"
    expect(t, "membership_integrity")
    f = expect(t, "source_overlap")[0]
    assert f.record_ids == ("m1", "m2")


def test_derivatives_from_same_root_leak_across_splits():
    t = bundle()
    p1 = t["participants"][0]
    t["splits"] = [membership("m1", p1, "train", did="d1"),
                   membership("m2", p1, "test", did="d2")]
    expect(t, "source_overlap")
    assert not hits(run(t), "derivative_overlap")


def test_indirect_derivative_ancestor_overlap():
    t = bundle()
    p1 = t["participants"][0]
    t["derivatives"][1] = derivative("d2", p1, "d1")
    t["splits"] = [membership("m1", p1, "train", did="d1"),
                   membership("m2", p1, "test", did="d2")]
    expect(t, "derivative_overlap")
    expect(t, "source_overlap")


def test_same_derivative_across_split_is_prohibited():
    t = bundle()
    p1 = t["participants"][0]
    t["splits"] = [membership("m1", p1, "train", did="d1"),
                   membership("m2", p1, "test", did="d1")]
    expect(t, "derivative_overlap")


def test_candidate_parent_not_used_as_proven_ancestry():
    t = bundle()
    d = t["derivatives"][0]
    d.update(declared_parent_ids="[]", parent_source_ids="[]", candidate_parent_ids='["a1"]')
    t["splits"][0] = membership("m1", t["participants"][0], "train", did="d1")
    expect(t, "membership_integrity", S.UNVERIFIABLE)
    assert not hits(run(t), "source_overlap")


def test_unresolved_lineage_cycle_not_clean_assessment():
    t = bundle()
    t["derivatives"][0].update(declared_parent_ids='["d2"]', parent_source_ids='["d2"]')
    t["derivatives"][1].update(declared_parent_ids='["d1"]', parent_source_ids='["d1"]')
    t["splits"][0] = membership("m1", t["participants"][0], "train", did="d1")
    f = expect(t, "membership_integrity", S.UNVERIFIABLE)[0]
    assert "derivative_lineage_cycle" in f.evidence["unverifiable_reasons"]


def test_unknown_acquisition_is_confirmed_membership_error():
    t = bundle()
    t["splits"][0]["acquisition_id"] = "absent"
    expect(t, "membership_integrity")


def test_wrong_analysis_role_is_confirmed():
    t = bundle()
    t["splits"][0]["analysis_role"] = "evaluation"
    expect(t, "membership_integrity")


def test_invalid_fold_is_confirmed():
    t = bundle()
    t["splits"][0]["fold"] = "9"
    expect(t, "membership_integrity")


def test_unknown_analysis_policy_unverifiable():
    t = bundle()
    t["splits"][0]["analysis_id"] = "unknown"
    expect(t, "membership_integrity", S.UNVERIFIABLE)


def test_no_split_population_is_not_applicable():
    t = bundle()
    t["splits"] = []
    assert run(t)[0].status == S.NOT_APPLICABLE


def test_missing_comparison_split_is_unverifiable():
    t = bundle()
    t["splits"].pop()
    expect(t, "context_assessment", S.UNVERIFIABLE)


def test_same_local_label_in_two_datasets_not_auto_equivalent():
    t = bundle()
    p = person("sub-01", ns="test:B")
    t["participants"].append(p)
    t["splits"][1] = membership("m2", p, "test")
    assert not hits(run(t), "participant_overlap")
    assert all(f.status == S.VALID_RELATIONSHIP for f in run(t))


def version_case(label="sub-01"):
    t = bundle()
    p = person(label, ver="2")
    t["participants"].append(p)
    t["splits"][1] = membership("m2", p, "test")
    return t


def test_same_label_across_versions_not_independence_proof():
    t = version_case()
    expect(t, "cross_version_independence", S.UNVERIFIABLE)
    assert not hits(run(t), "participant_overlap")


def test_different_labels_across_versions_not_independence_proof():
    t = version_case("sub-99")
    expect(t, "cross_version_independence", S.UNVERIFIABLE)


def evidence_objects(t, kind="authoritative_version_crosswalk"):
    a, b = t["participants"][0], t["participants"][-1]
    assertion = dict(equivalence_id="eq1", left_participant_record_key=a["version_record_key"],
                     right_participant_record_key=b["version_record_key"],
                     evidence_source="synthetic_crosswalk_fixture", evidence_type=kind)
    obj = dict(evidence_version="1.0", origin="synthetic_fixture", assertions=[assertion])
    rev = dict(review_version="1.0", evidence_sha256="fixture-sha", reviewer="fixture",
               review_date="2026-01-01", review_method="fixture_only", approved_equivalence_ids=["eq1"])
    return obj, rev


def test_reviewed_cross_version_equivalence_confirms_leakage():
    t = version_case("sub-99")
    obj, rev = evidence_objects(t)
    ev = parse_equivalence_evidence(obj, "fixture-sha", rev, "fixture-review")
    expect(t, "participant_overlap", evidence=ev)
    assert not hits(run(t, evidence=ev), "cross_version_independence", S.UNVERIFIABLE)


def test_manifest_self_claim_cannot_approve_equivalence():
    t = bundle()
    p = person("sub-07", ns="test:B")
    t["participants"].append(p)
    t["splits"][1] = membership("m2", p, "test")
    obj, _ = evidence_objects(t)
    t["participant_equivalence"].append(dict(obj["assertions"][0], review_status="approved"))
    expect(t, "candidate_equivalence_overlap", S.UNVERIFIABLE)
    assert not hits(run(t), "participant_overlap")


def test_unreviewed_external_equivalence_unverifiable():
    t = version_case()
    obj, _ = evidence_objects(t)
    ev = parse_equivalence_evidence(obj, "fixture-sha")
    expect(t, "candidate_equivalence_overlap", S.UNVERIFIABLE, evidence=ev)
    assert not hits(run(t, evidence=ev), "participant_overlap")


def test_hash_only_equivalence_cannot_be_approved():
    obj, rev = evidence_objects(version_case(), "file_hash_similarity")
    try:
        parse_equivalence_evidence(obj, "fixture-sha", rev, "fixture-review")
    except ValueError:
        pass
    else:
        raise AssertionError("Hash-only equivalence incorrectly accepted")


def test_review_digest_binding():
    obj, rev = evidence_objects(version_case())
    try:
        parse_equivalence_evidence(obj, "different", rev, "fixture-review")
    except ValueError:
        pass
    else:
        raise AssertionError("Review for different evidence accepted")


def test_shared_signal_reference_overlap():
    t = bundle()
    t["acquisition_files"][1]["file_ref_id"] = "f1"
    expect(t, "source_signal_reference_overlap")


def test_verified_source_content_overlap_optional_explicit_rule():
    t = bundle()
    t["file_references"][1]["verified_content_hash"] = t["file_references"][0]["verified_content_hash"]
    t["file_references"][1]["declared_content_hash"] = t["file_references"][0]["verified_content_hash"]
    assert not hits(run(t), "verified_source_content_overlap")
    expect(t, "verified_source_content_overlap", policy=spec(verified_content_independence=True))


def test_declared_only_digest_not_confirmed_content_overlap():
    t = bundle()
    t["file_references"][1]["declared_content_hash"] = t["file_references"][0]["verified_content_hash"]
    t["file_references"][1]["verified_content_hash"] = ""
    t["file_references"][1]["content_verification_status"] = "not_verified"
    f = run(t, spec(verified_content_independence=True))
    assert not hits(f, "verified_source_content_overlap")
    assert hits(f, "content_or_output_coverage", S.UNVERIFIABLE)


def test_distinct_windows_in_shared_container_not_derivative_output_overlap():
    t = bundle()
    p1, p2 = t["participants"]
    t["derivatives"] = [derivative("d1", p1, "a1", fid="container",
                                  selector={"kind": "item", "key": "window1"}),
                        derivative("d2", p2, "a2", fid="container",
                                  selector={"kind": "item", "key": "window2"})]
    t["splits"] = [membership("m1", p1, "train", did="d1"),
                   membership("m2", p2, "test", did="d2")]
    assert all(f.status == S.VALID_RELATIONSHIP for f in run(t))


def test_same_logical_output_under_different_ids_detected():
    t = bundle()
    p1, p2 = t["participants"]
    t["derivatives"] = [derivative("d1", p1, "a1", fid="container",
                                  selector={"kind": "item", "key": "same"}),
                        derivative("d2", p2, "a2", fid="container",
                                  selector={"kind": "item", "key": "same"})]
    t["splits"] = [membership("m1", p1, "train", did="d1"),
                   membership("m2", p2, "test", did="d2")]
    expect(t, "logical_derivative_output_overlap")


def test_fixture_generator_is_reproducible_and_subject_independent():
    t = bundle()
    for i in range(3, 8):
        p = person(f"sub-{i:02}")
        t["participants"].append(p)
        t["acquisitions"].append(source(f"a{i}", p, f"f{i}"))
    # Metadata-only participant must not be assigned.
    t["participants"].append(person("sub-no-acquisition"))
    config = spec(allowed_scopes=[["test:A", "1"]], allowed_folds=["0", "1", "2"],
                  split_roles={"train": ["training"], "validation": ["selection"], "test": ["evaluation"]},
                  incompatible_splits=[["train", "test"], ["train", "validation"], ["validation", "test"]])
    rules = parse_split_policy(config)
    r1, s1 = build_memberships(t, rules, 42)
    r2, s2 = build_memberships(t, rules, 42)
    assert r1 == r2 and s1 == s2 and s1[AN]["eligible_participants"] == 7
    assert len({r["membership_id"] for r in r1}) == len(r1)
    memberships = {}
    for r in r1:
        key = (r["participant_record_key"], r["fold"])
        memberships.setdefault(key, set()).add(r["split"])
    assert all(len(v) == 1 for v in memberships.values())


def test_inputs_unchanged_and_policy_hash_matches():
    t = bundle()
    before = deepcopy(t)
    run(t)
    assert t == before
    _, digest = load_split_policy(ROOT / "config/split_policy_v2.json")
    assert digest == hashlib.sha256((ROOT / "config/split_policy_v2.json").read_bytes()).hexdigest()
