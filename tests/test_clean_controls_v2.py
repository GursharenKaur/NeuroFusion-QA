"""Construction and development integration checks; never audit formal holdout seeds."""
import json
import runpy
import tempfile
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import (build_control, design, digest, scenario, semantic_signature,
                                              write_control, FOLDS, PROFILES)
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle, validate_reference_integrity
from neurofusion_qa.evaluation_v2 import evaluate_job_index

ROOT=Path(__file__).resolve().parents[1]
SCHEMA_PATH=ROOT/"config/manifest_schema_v2.json"
PROTOCOL_PATH=ROOT/"config/benchmark_protocol_v2.json"


def schema():
    return load_schema(SCHEMA_PATH)


def protocol():
    return json.loads(PROTOCOL_PATH.read_bytes())


def fixture(profile="balanced_multimodal"):
    return build_control(12,profile,41,schema())


def callable_from(script,name):
    return runpy.run_path(str(ROOT/"scripts"/script))[name]


def test_formal_design_has_100_structurally_distinct_graphs():
    jobs=design(protocol(),"formal")
    signatures=[semantic_signature(scenario(n,p,s)) for n,p,s in jobs]
    assert len(jobs)==100 and len(set(signatures))==100


def test_semantic_fingerprint_ignores_renaming_row_order_and_fold_relabelling():
    people=scenario(12,"independent_namespaces",41)
    changed=deepcopy(people)
    for i,p in enumerate(changed):
        p["label"]=f"renamed-{i}"
        p["test_fold"]=str((int(p["test_fold"])+1)%3)
        p["scope_index"]=1-p["scope_index"]
    assert semantic_signature(people)==semantic_signature(list(reversed(changed)))


def test_development_seeds_and_structures_are_separate():
    p=protocol()
    dev=design(p,"development")
    formal=design(p,"formal")
    assert len(dev)==5
    assert set(s for _,_,s in dev).isdisjoint(s for _,_,s in formal)
    assert set(semantic_signature(scenario(n,p,s)) for n,p,s in dev).isdisjoint(
        semantic_signature(scenario(n,p,s)) for n,p,s in formal)


def test_all_profiles_use_exact_actual_schema_and_valid_references():
    s=schema()
    for p in PROFILES:
        t=fixture(p)["tables"]
        assert set(t)==set(s["tables"])
        for name,rows in t.items():
            assert all(set(r)==set(s["tables"][name]["columns"]) for r in rows)
        assert not validate_reference_integrity(t,s)


def test_reproducible_reference_construction():
    assert fixture("repeated_acquisitions")==fixture("repeated_acquisitions")


def test_optional_modalities_and_metadata_only_are_legitimate():
    t=fixture("optional_modalities")["tables"]
    mods=defaultdict(set)
    for a in t["acquisitions"]:
        mods[a["participant_record_key"]].add(a["modality"])
    assert any(v=={"EEG"} for v in mods.values())
    assert any(v=={"EEG","MRI"} for v in mods.values())
    assert any(p["version_record_key"] not in mods for p in t["participants"])


def test_repeated_runs_echo_direction_and_one_to_many_pairings():
    t=fixture("repeated_acquisitions")["tables"]
    mri=[r for r in t["acquisitions"] if r["modality"]=="MRI"]
    assert {r["direction"] for r in mri}=={"AP","PA"}
    assert {r["echo"] for r in mri}=={"1","2"}
    assert {"1","2"} <= {r["run"] for r in mri}
    assert all(v==2 for v in Counter(r["left_acquisition_id"] for r in t["pairings"]).values())
    assert len({r["right_acquisition_id"] for r in t["pairings"]})==len(t["pairings"])


def test_namespaces_can_reuse_local_labels_without_shared_person_keys():
    t=fixture("independent_namespaces")["tables"]
    assert len(t["dataset_registry"])==2
    count=Counter(p["participant_id"] for p in t["participants"])
    assert set(count.values())=={2}
    assert len({p["version_record_key"] for p in t["participants"]})==12


def test_windows_share_container_but_not_logical_selector():
    t=fixture("multiple_derivatives")["tables"]
    groups=defaultdict(list)
    for d in t["derivatives"]:
        groups[d["file_ref_id"]].append(json.loads(d["processing_configuration"]))
    assert any(len(v)>1 for v in groups.values())
    for group in groups.values():
        selectors=[json.dumps(x.get("output_selector",{"kind":"whole_file"}),sort_keys=True) for x in group]
        assert len(selectors)==len(set(selectors))
    assert {"filter_a","filter_b"} <= {x["parameters"].get("config") for g in groups.values() for x in g}


def test_per_fold_subject_separation_and_cross_fold_reuse():
    t=fixture("multiple_derivatives")["tables"]
    groups=defaultdict(set)
    for r in t["splits"]:
        groups[(r["participant_record_key"],r["fold"])].add(r["split"])
    assert all(len(v)==1 for v in groups.values())
    for r in t["participants"]:
        assert {next(iter(groups[r["version_record_key"],f])) for f in FOLDS}=={"train","validation","test"}


def test_independent_population_counts_and_prediction_memberships():
    x=fixture("multiple_derivatives")
    t=x["tables"]
    expected=x["expected_denominators"]
    assert expected["participant"]==len(t["participants"])
    assert expected["acquisition"]==len(t["acquisitions"])
    assert expected["derivative"]==len(t["derivatives"])
    assert expected["window"]==3*sum(a["modality"]=="EEG" for a in t["acquisitions"])
    assert len(x["predictions"])==sum(expected.values())==len(t["metric_population"])
    assert len(set(expected.values()))>=3


def test_roundtrip_and_hash_bound_synthetic_authority():
    with tempfile.TemporaryDirectory() as tmp:
        c=fixture()
        path=Path(tmp)/"case"
        hashes,truth_sha=write_control(path,c,schema(),n=12,profile="balanced_multimodal",seed=41,
                                      experiment_id="dev_case",mode="development")
        assert load_manifest_bundle(path/"candidate",schema())==c["tables"]
        assert all(digest(path/k)==v for k,v in hashes.items())
        assert digest(path/"truth.json")==truth_sha
        review=json.loads((path/"audit_inputs/pairing_review.json").read_bytes())
        assert review["reviewer"]=="synthetic_fixture_constructor_NOT_human_review"
        assert review["evidence_sha256"]==digest(path/"audit_inputs/pairing_evidence.json")
        truth=json.loads((path/"truth.json").read_bytes())
        assert truth["expected_findings"]==[] and truth["independent_review_status"]=="pending_second_author_review"
        assert (path/"candidate").resolve()!=(path/"reference").resolve()


def test_subprocess_command_never_passes_ground_truth():
    command=callable_from("run_clean_controls_v2.py","command")
    args=command(Path("bundle"),Path("case"),Path("audit.json"))
    assert not any("truth" in str(a) for a in args)
    assert "--metric-reference-dir" in args and "--prediction-membership" in args
    assert all(f"I{i}" in args for i in range(1,7))


def test_full_development_runner_and_evaluator():
    generate=callable_from("generate_clean_controls_v2.py","generate")
    run=callable_from("run_clean_controls_v2.py","run")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        bundle=root/"bundle"
        result=generate(bundle,SCHEMA_PATH,PROTOCOL_PATH,ROOT/"config/join_policy_v2.json",
                        ROOT/"config/lineage_policy_v2.json","development")
        assert result["generated"]==5 and not result["failed"]
        report=run(bundle,root/"run")
        assert report["completed"]==5 and report["failed"]==0
        summary=evaluate_job_index(root/"run/jobs_index.json")
        assert summary["overall"]["valid_jobs"]==5
        assert summary["overall"]["configuration_detection"]["clean_false_alarms"]==0
        assert summary["overall"]["confirmed_plus_unverifiable_exact_match"]["exact_matches"]==5


def test_modified_input_is_retained_as_failed_job():
    generate=callable_from("generate_clean_controls_v2.py","generate")
    run=callable_from("run_clean_controls_v2.py","run")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        bundle=root/"bundle"
        generate(bundle,SCHEMA_PATH,PROTOCOL_PATH,ROOT/"config/join_policy_v2.json",
                 ROOT/"config/lineage_policy_v2.json","development")
        plan=json.loads((bundle/"generation_index.json").read_bytes())
        # Only schedule the affected development case to keep this unit test small.
        plan["jobs"]=[plan["jobs"][0]]
        (bundle/"generation_index.json").write_text(json.dumps(plan),encoding="utf-8")
        victim=bundle/plan["jobs"][0]["directory"]/"candidate/participants.tsv"
        victim.write_bytes(victim.read_bytes()+b"\n")
        result=run(bundle,root/"run")
        assert result["failed"]==1 and not result["completed"]
        jobs=json.loads((root/"run/jobs_index.json").read_bytes())["jobs"]
        assert jobs[0]["execution_status"]=="failed" and "modified input" in jobs[0]["failure_reason"]
        assert evaluate_job_index(root/"run/jobs_index.json")["overall"]["failed_jobs"]==1
