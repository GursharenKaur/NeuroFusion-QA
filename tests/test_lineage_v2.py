import hashlib
import json
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.findings_v2 import FindingStatus as S
from neurofusion_qa.lineage_v2 import audit_lineage_v2, load_lineage_policy, parse_lineage_policy

POLICY = Path(__file__).resolve().parents[1] / "config/lineage_policy_v2.json"
NS, V = "test:dataset", "1"


def digest(text):
    # Synthetic fixture digests only, not real biomedical hashes.
    return hashlib.sha256(text.encode()).hexdigest()


def file_ref(ref, path, *, ns=NS, version=V, verified=True, content=None):
    value = digest(content if content is not None else ref)
    return dict(file_ref_id=ref, file_path=path,
                dataset_namespace=ns, dataset_version=version,
                hash_algorithm="SHA256", declared_content_hash=value,
                verified_content_hash=value if verified else "",
                content_verification_status="verified" if verified else "not_verified")


def acquisition(aid, owner, fr, *, modality="EEG"):
    return dict(acquisition_id=aid, participant_record_key=owner,
                dataset_namespace=fr["dataset_namespace"], dataset_version=fr["dataset_version"],
                modality=modality, source_file_ref_id=fr["file_ref_id"],
                source_path=fr["file_path"], source_hash=fr["verified_content_hash"])


def config(parent, fr, *, params=None, selector=None):
    value = dict(pipeline="fixture_pipeline", parameters=params or {},
                 parent_hashes={parent: [{"file_ref_id": fr["file_ref_id"],
                                           "sha256": fr["declared_content_hash"]}]})
    if selector is not None:
        value["output_selector"] = selector
    return json.dumps(value)


def derivative(did, owner, fr, parent, parent_fr, *, params=None, selector=None):
    return dict(derivative_id=did, participant_record_key=owner,
                dataset_namespace=fr["dataset_namespace"], dataset_version=fr["dataset_version"],
                file_ref_id=fr["file_ref_id"], derivative_path=fr["file_path"],
                derivative_hash=fr["verified_content_hash"], candidate_parent_ids="[]",
                declared_parent_ids=json.dumps([parent]), parent_source_ids=json.dumps([parent]),
                processing_configuration=config(parent, parent_fr, params=params, selector=selector),
                pipeline_version="1.0")


def bundle():
    raw1, raw2 = file_ref("r1", "sub-1/eeg/raw.set"), file_ref("r2", "sub-2/eeg/raw.set")
    out1, out2 = file_ref("dfile1", "derivatives/sub-1/window1.npy"), file_ref(
        "dfile2", "derivatives/sub-1/window2.npy"
    )
    return dict(
        acquisitions=[acquisition("a1", "p1", raw1), acquisition("a2", "p2", raw2)],
        acquisition_files=[dict(acquisition_id=a, file_ref_id=r, file_role="anchor")
                           for a, r in (("a1", "r1"), ("a2", "r2"))],
        file_references=[raw1, raw2, out1, out2],
        derivatives=[derivative("d1", "p1", out1, "a1", raw1),
                     derivative("d2", "p1", out2, "a1", raw1)],
    )


def audit(t, *, duplicate_policy=None):
    obj = json.loads(POLICY.read_bytes())
    if duplicate_policy is not None:
        obj["cross_participant_signal_duplicates"] = duplicate_policy
    return {f.record_ids[0]: f for f in audit_lineage_v2(t, parse_lineage_policy(obj))}


def outcome(t, key, status, reason=None, **kw):
    f = audit(t, **kw)[key]
    assert f.status == status, (f.status, f.evidence)
    if reason:
        assert reason in (f.evidence["violations"] + f.evidence["unverifiable_reasons"]), f.evidence
    return f


def set_config(row, **updates):
    value = json.loads(row["processing_configuration"])
    value.update(updates)
    row["processing_configuration"] = json.dumps(value)


def test_valid_repeated_processing_and_distinct_windows():
    t = bundle()
    set_config(t["derivatives"][1], parameters={"filter": "different"})
    assert all(f.status == S.VALID_RELATIONSHIP for f in audit(t).values())


def test_distinct_selectors_in_shared_container_are_valid():
    t = bundle()
    t["derivatives"][1]["file_ref_id"] = t["derivatives"][0]["file_ref_id"]
    t["derivatives"][1]["derivative_path"] = t["derivatives"][0]["derivative_path"]
    t["derivatives"][1]["derivative_hash"] = t["derivatives"][0]["derivative_hash"]
    for d, start in zip(t["derivatives"], (0, 128)):
        set_config(d, output_selector={"kind": "sample_interval", "start": start, "stop": start + 256})
    assert all(f.status == S.VALID_RELATIONSHIP for f in audit(t).values())


def test_same_output_selector_is_duplicate_even_with_different_configs():
    t = bundle()
    for field in ("file_ref_id", "derivative_path", "derivative_hash"):
        t["derivatives"][1][field] = t["derivatives"][0][field]
    for i, d in enumerate(t["derivatives"]):
        set_config(d, parameters={"run": i}, output_selector={"kind": "item", "key": "window0"})
    for key in ("d1", "d2"):
        outcome(t, key, S.CONFIRMED_VIOLATION, "prohibited_derivative_output_reuse")


def test_whole_file_and_distinct_window_selector_not_automatically_duplicate():
    t = bundle()
    for field in ("file_ref_id", "derivative_path", "derivative_hash"):
        t["derivatives"][1][field] = t["derivatives"][0][field]
    set_config(t["derivatives"][1], output_selector={"kind": "item", "key": "window1"})
    assert all(f.status == S.VALID_RELATIONSHIP for f in audit(t).values())


def test_candidate_parent_never_promoted_to_declared_lineage():
    t = bundle()
    d = t["derivatives"][0]
    d.update(declared_parent_ids="[]", parent_source_ids="[]", candidate_parent_ids='["a1"]',
             processing_configuration="", pipeline_version="")
    f = outcome(t, "d1", S.UNVERIFIABLE, "declared_parent_relationship_unavailable")
    assert f.evidence["candidate_parent_count"] == 1


def test_missing_parent_is_confirmed_violation():
    t = bundle()
    d = t["derivatives"][0]
    d["declared_parent_ids"] = d["parent_source_ids"] = '["absent"]'
    set_config(d, parent_hashes={})
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "declared_parent_does_not_exist")


def test_parent_wrong_participant_violates_scope():
    t = bundle()
    t["derivatives"][0] = derivative("d1", "p1", t["file_references"][2], "a2",
                                     t["file_references"][1])
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "parent_participant_scope_conflict")


def test_conflicting_parent_aliases():
    t = bundle()
    t["derivatives"][0]["parent_source_ids"] = '["a2"]'
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "parent_declarations_conflict")


def test_duplicate_parent_ids():
    t = bundle()
    t["derivatives"][0]["declared_parent_ids"] = '["a1","a1"]'
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "repeated_declared_parent_id")


def test_missing_processing_provenance():
    t = bundle()
    t["derivatives"][0]["pipeline_version"] = ""
    outcome(t, "d1", S.UNVERIFIABLE, "pipeline_version_unavailable")


def test_unavailable_parent_hash_not_fabricated():
    t = bundle()
    set_config(t["derivatives"][0], parent_hashes={})
    outcome(t, "d1", S.UNVERIFIABLE, "declared_parent_hash_unavailable")


def test_parent_hash_mismatch():
    t = bundle()
    set_config(t["derivatives"][0], parent_hashes={"a1": [
        {"file_ref_id": "r1", "sha256": digest("wrong")}
    ]})
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "parent_claimed_hash_conflict")


def test_declared_hash_mismatch_without_verified_bytes_is_metadata_conflict():
    t = bundle()
    t["file_references"][0].update(verified_content_hash="", content_verification_status="not_verified")
    set_config(t["derivatives"][0], parent_hashes={"a1": [
        {"file_ref_id": "r1", "sha256": digest("wrong")}
    ]})
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "parent_claimed_hash_conflict")


def test_hash_reference_bound_to_parent():
    t = bundle()
    set_config(t["derivatives"][0], parent_hashes={"a1": [
        {"file_ref_id": "r2", "sha256": t["file_references"][1]["declared_content_hash"]}
    ]})
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "hash_reference_not_associated_with_declared_parent")


def test_multi_file_source_requires_complete_parent_hash_coverage():
    t = bundle()
    companion = file_ref("c1", "sub-1/eeg/raw.eeg")
    t["file_references"].append(companion)
    t["acquisition_files"].append(dict(acquisition_id="a1", file_ref_id="c1", file_role="companion"))
    outcome(t, "d1", S.UNVERIFIABLE, "parent_file_hash_coverage_incomplete")
    cfg = json.loads(t["derivatives"][0]["processing_configuration"])
    cfg["parent_hashes"]["a1"].append({"file_ref_id": "c1", "sha256": companion["declared_content_hash"]})
    t["derivatives"][0]["processing_configuration"] = json.dumps(cfg)
    outcome(t, "d1", S.VALID_RELATIONSHIP)


def test_annex_declared_digest_is_not_verified_content():
    t = bundle()
    fr = t["file_references"][0]
    fr["content_verification_status"] = "not_verified"
    # Even a nonempty digest field cannot promote an unverified status.
    outcome(t, "a1", S.UNVERIFIABLE, "source_anchor_content_hash_unverified")
    outcome(t, "d1", S.UNVERIFIABLE, "parent_content_hash_unverified")


def test_declared_and_verified_file_hash_conflict():
    t = bundle()
    t["file_references"][0]["verified_content_hash"] = digest("altered")
    outcome(t, "a1", S.CONFIRMED_VIOLATION, "source_anchor_verified_hash_disagrees_with_declaration")


def test_source_reference_path_mismatch():
    t = bundle()
    t["acquisitions"][0]["source_path"] = "wrong/path.set"
    outcome(t, "a1", S.CONFIRMED_VIOLATION, "source_file_path_conflict")
    outcome(t, "d1", S.UNVERIFIABLE, "source_parent_integrity_unverified")


def test_reused_verified_signal_requires_review_by_default():
    t = bundle()
    t["file_references"][1].update(declared_content_hash=t["file_references"][0]["declared_content_hash"],
                                    verified_content_hash=t["file_references"][0]["verified_content_hash"])
    t["acquisitions"][1]["source_hash"] = t["file_references"][1]["verified_content_hash"]
    for aid in ("a1", "a2"):
        outcome(t, aid, S.UNVERIFIABLE, "shared_signal_digest_across_participant_records_review_required")


def test_explicit_policy_prohibits_verified_cross_participant_signal_reuse():
    t = bundle()
    t["file_references"][1].update(declared_content_hash=t["file_references"][0]["declared_content_hash"],
                                    verified_content_hash=t["file_references"][0]["verified_content_hash"])
    t["acquisitions"][1]["source_hash"] = t["file_references"][1]["verified_content_hash"]
    outcome(t, "a2", S.CONFIRMED_VIOLATION, "prohibited_verified_signal_reuse_across_participants",
            duplicate_policy="prohibit_verified_within_version")


def test_declared_only_shared_digest_not_confirmed_even_with_strict_policy():
    t = bundle()
    t["file_references"][1].update(declared_content_hash=t["file_references"][0]["declared_content_hash"],
                                    verified_content_hash="", content_verification_status="not_verified")
    t["acquisitions"][1]["source_hash"] = ""
    outcome(t, "a2", S.UNVERIFIABLE, "shared_signal_digest_across_participant_records_review_required",
            duplicate_policy="prohibit_verified_within_version")


def test_equal_content_across_dataset_versions_not_proof_of_wrong_identity():
    t = bundle()
    r2 = t["file_references"][1]
    r2.update(dataset_version="2", declared_content_hash=t["file_references"][0]["declared_content_hash"],
              verified_content_hash=t["file_references"][0]["verified_content_hash"])
    t["acquisitions"][1].update(dataset_version="2", source_hash=r2["verified_content_hash"])
    outcome(t, "a2", S.UNVERIFIABLE, "shared_signal_digest_across_participant_records_review_required",
            duplicate_policy="prohibit_verified_within_version")


def test_identical_output_bytes_for_same_participant_distinct_paths_are_allowed():
    t = bundle()
    fr1, fr2 = t["file_references"][2:]
    fr2.update(declared_content_hash=fr1["declared_content_hash"], verified_content_hash=fr1["verified_content_hash"])
    t["derivatives"][1]["derivative_hash"] = fr2["verified_content_hash"]
    outcome(t, "d2", S.VALID_RELATIONSHIP)


def test_whole_derivative_digest_across_participants_requires_review():
    t = bundle()
    fr1, fr2 = t["file_references"][2:]
    fr2.update(declared_content_hash=fr1["declared_content_hash"], verified_content_hash=fr1["verified_content_hash"])
    t["derivatives"][1] = derivative("d2", "p2", fr2, "a2", t["file_references"][1])
    outcome(t, "d2", S.UNVERIFIABLE,
            "shared_whole_derivative_digest_across_participant_records_review_required")


def test_valid_derivative_chain():
    t = bundle()
    t["derivatives"][1] = derivative("d2", "p1", t["file_references"][3], "d1",
                                     t["file_references"][2])
    outcome(t, "d2", S.VALID_RELATIONSHIP)


def test_cycle_localization_and_upstream_unverifiability():
    t = bundle()
    f1, f2 = t["file_references"][2:]
    f3 = file_ref("dfile3", "derivatives/sub-1/window3.npy")
    t["file_references"].append(f3)
    t["derivatives"] = [derivative("d1", "p1", f1, "d2", f2),
                        derivative("d2", "p1", f2, "d1", f1),
                        derivative("d3", "p1", f3, "d1", f1)]
    for d in ("d1", "d2"):
        outcome(t, d, S.CONFIRMED_VIOLATION, "derivative_lineage_cycle")
    outcome(t, "d3", S.UNVERIFIABLE, "upstream_derivative_lineage_unverified")


def test_ambiguous_parent_not_treated_as_identity_proof():
    t = bundle()
    t["acquisitions"].append(deepcopy(t["acquisitions"][0]))
    outcome(t, "d1", S.UNVERIFIABLE, "declared_parent_reference_ambiguous")


def test_invalid_subresource_interval_is_rejected():
    t = bundle()
    set_config(t["derivatives"][0], output_selector={"kind": "sample_interval", "start": 8, "stop": 3})
    outcome(t, "d1", S.CONFIRMED_VIOLATION, "invalid_derivative_output_selector")


def test_real_style_unretrieved_source_and_candidate_derivative_are_unverifiable():
    t = bundle()
    for fr in t["file_references"]:
        fr.update(verified_content_hash="", content_verification_status="not_verified")
    for a in t["acquisitions"]:
        a["source_hash"] = ""
    for d in t["derivatives"]:
        d.update(declared_parent_ids="[]", parent_source_ids="[]", candidate_parent_ids='["a1"]',
                 processing_configuration="", pipeline_version="", derivative_hash="")
    assert all(f.status == S.UNVERIFIABLE for f in audit(t).values())


def test_audit_is_nonmutating_and_policy_hash_exact():
    t = bundle()
    before = deepcopy(t)
    audit(t)
    assert t == before
    _, sha = load_lineage_policy(POLICY)
    assert sha == hashlib.sha256(POLICY.read_bytes()).hexdigest()


def test_duplicate_header_hashes_not_treated_as_duplicate_signals():
    t = bundle()
    for i, (a, fr) in enumerate(zip(t["acquisitions"], t["file_references"][:2])):
        fr["file_path"] = fr["file_path"].replace(".set", ".vhdr")
        fr["declared_content_hash"] = fr["verified_content_hash"] = digest("same-header")
        a["source_path"], a["source_hash"] = fr["file_path"], fr["verified_content_hash"]
        signal = file_ref("signal" + str(i), fr["file_path"].replace(".vhdr", ".eeg"))
        t["file_references"].append(signal)
        t["acquisition_files"].append(dict(acquisition_id=a["acquisition_id"],
                                           file_ref_id=signal["file_ref_id"], file_role="companion"))
    for aid in ("a1", "a2"):
        outcome(t, aid, S.VALID_RELATIONSHIP)


def test_duplicate_derivative_record_ids_are_confirmed():
    t = bundle()
    t["derivatives"].append(deepcopy(t["derivatives"][0]))
    rules, _ = load_lineage_policy(POLICY)
    found = [f for f in audit_lineage_v2(t, rules)
             if f.record_ids == ("d1",)]
    assert len(found) == 2
    assert all(f.status == S.CONFIRMED_VIOLATION and
               "derivative_id_missing_or_duplicated" in f.evidence["violations"] for f in found)
