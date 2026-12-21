"""Development-only invented fixture integration, not real biomedical observations."""
import json
import runpy
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from neurofusion_qa.analytical_corruptions_v2 import (design,permutation,pairing_truth,reviewed_pairs,
                                                     split_mutation,metric_mutation)
from neurofusion_qa.clean_controls_v2 import stable,encode
from neurofusion_qa.pairing_v2 import load_pairing_policy,parse_identity_evidence,audit_pairing_v2
from neurofusion_qa.split_v2 import load_split_policy,load_equivalence_evidence,audit_split_v2
from neurofusion_qa.lineage_v2 import load_lineage_policy,audit_lineage_v2
from neurofusion_qa.cardinality_v2 import load_join_policy,audit_cardinality_v2
from neurofusion_qa.identity_v2 import audit_identity_v2
from neurofusion_qa.denominator_v2 import load_metric_policy,audit_denominator_v2
from neurofusion_qa.evaluation_v2 import evaluate_configuration
from test_real_corruptions_v2 import reference

ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/"config"

def read(name):return json.loads((CONFIG/name).read_bytes())


def fixture():
    t=reference()
    schema=read("manifest_schema_v2.json")["tables"]
    for a in list(t["acquisitions"]):
        if a["dataset_namespace"]!="openneuro:ds004796":continue
        ns,version,label=a["dataset_namespace"],a["dataset_version"],a["participant_id"]
        path=f"{label}/func/{label}_task-rest_dir-AP_bold.nii.gz"
        aid=stable(ns,version,path); fr=stable("ref",ns,version,path)
        m={**a,"acquisition_id":aid,"modality":"MRI","datatype":"func","suffix":"bold",
           "direction":"AP","source_path":path,"source_file_ref_id":fr,"source_hash":"",
           "bids_entities":encode({"sub":label[4:],"task":"rest","dir":"AP"})}
        t["acquisitions"].append(m)
        f={k:"" for k in schema["file_references"]["columns"]}
        f.update(dataset_namespace=ns,dataset_version=version,dataset_record_id=a["dataset_record_id"],
                 file_path=path,file_ref_id=fr,content_verification_status="not_retrieved")
        t["file_references"].append(f)
        t["acquisition_files"].append(dict(acquisition_id=aid,file_ref_id=fr,file_role="anchor"))
        p={k:"" for k in schema["pairings"]["columns"]}
        p.update(pair_id=stable("pair",a["acquisition_id"],aid),dataset_namespace=ns,dataset_version=version,
                 dataset_record_id=a["dataset_record_id"],left_acquisition_id=a["acquisition_id"],right_acquisition_id=aid,
                 participant_id=label,participant_record_key=a["participant_record_key"],task="rest",mri_direction="AP",
                 pairing_policy="same_dataset_participant_and_task",session_policy="separate_acquisition_sessions_allowed",
                 expected_cardinality="one_to_many")
        t["pairings"].append(p)
        # The earlier invented fixture used arbitrary acquisition ID convention.
        # Its EEG IDs already use stable(ns,version,path).
    split,_=load_split_policy(CONFIG/"split_policy_v2.json")
    build=runpy.run_path(str(ROOT/"scripts/build_split_fixtures_v2.py"))["build_memberships"]
    t["splits"],_=build(t,split,20270104)
    metrics,_=load_metric_policy(CONFIG/"metric_policy_v2.json")
    make=runpy.run_path(str(ROOT/"scripts/build_metric_fixtures_v2.py"))["generate_metric_memberships"]
    t["metric_population"],t["metric_summary"],pred,_=make(t,metrics)
    evidence={"evidence_version":"1.0","origin":"invented_development_fixture","assertions":[]}
    for a in t["acquisitions"]:
        if a["dataset_namespace"]!="openneuro:ds004796":continue
        fields=("dataset_namespace","dataset_version","participant_id","participant_record_key",
                "source_path","modality","task","session_id","direction","acquisition_id")
        evidence["assertions"].append({**{k:a[k] for k in fields},"assertion_id":stable("assert",a["acquisition_id"]),
                                       "evidence_source":"invented_fixture","source_revision":"invented"})
    review={"review_version":"1.0","evidence_sha256":"fixture_digest","reviewer":"invented_test_authority",
            "review_date":"2000-01-01","review_method":"invented test only",
            "approved_assertion_ids":[r["assertion_id"] for r in evidence["assertions"]]}
    return t,pred,evidence,review


def audit(case,reference_tables,evidence=None,review=None):
    t=case.tables
    jp,_=load_join_policy(CONFIG/"join_policy_v2.json")
    pp,_=load_pairing_policy(CONFIG/"pairing_policy_v2.json")
    lp,_=load_lineage_policy(CONFIG/"lineage_policy_v2.json")
    sp,_=load_split_policy(CONFIG/"split_policy_v2.json")
    mp,_=load_metric_policy(CONFIG/"metric_policy_v2.json")
    ev=parse_identity_evidence(evidence,"fixture_digest",review,"review_digest" if review else None) if evidence else load_pairing_policy_empty()
    findings=(audit_identity_v2(t)+audit_cardinality_v2(t,jp)+audit_pairing_v2(t,pp,ev)+audit_lineage_v2(t,lp)+
              audit_split_v2(t,sp,load_equivalence_evidence(),lp)+
              audit_denominator_v2(t,mp,reference_tables,t["prediction_membership"]))
    f=json.loads(json.dumps([asdict(x) for x in findings]))
    counts=Counter(x["status"] for x in f)
    return dict(families_executed=["I1","I2","I3","I4","I5","I6"],findings=f,finding_count=len(f),
                confirmed_violation_count=counts["confirmed_violation"],unverifiable_count=counts["unverifiable"],
                findings_by_status=dict(counts))


def load_pairing_policy_empty():
    from neurofusion_qa.pairing_v2 import load_identity_evidence
    return load_identity_evidence()


def score(case,report):
    truth=dict(truth_version="1.0",experiment_id="invented-only",experiment_group="development",
               dataset="invented",corruption_family="fixture",expected_findings=case.expected,
               unverifiable_expected_complete=False)
    result=evaluate_configuration(truth,report)
    assert result["confirmed_finding_sets"]["exact_match"],(result["confirmed_missing_finding_keys"],
                                                           result["confirmed_unexpected_finding_keys"])


def test_design_100_main_formal_and_17_development():
    p=read("benchmark_protocol_v2.json")
    jobs=design(p,"formal");dev=design(p,"development")
    assert len(jobs)==100 and len(dev)==17
    assert set(x[3] for x in jobs).isdisjoint(x[3] for x in dev)
    assert not any(d=="ds004504" and c=="C4" for d,c,*_ in jobs)
    assert set(Counter((d,c) for d,c,*_ in jobs).values())=={20}


def test_permutation_preserves_right_degrees_and_tasks():
    t,p,e,r=fixture(); old=deepcopy(t)
    case,meta=permutation(t,p,.2,151)
    assert t==old and meta["actual_affected_count"]==2
    assert Counter(x["right_acquisition_id"] for x in t["pairings"])==Counter(x["right_acquisition_id"] for x in case.tables["pairings"])
    assert all(c["before"]["right_acquisition_id"]!=c["after"]["right_acquisition_id"] for c in case.changes)
    assert all(c["before"]["left_acquisition_id"]==c["after"]["left_acquisition_id"] for c in case.changes)


def test_pairing_withheld_and_reviewed_exact_statuses():
    t,p,e,r=fixture()
    eligible=reviewed_pairs(t,e,r)
    case,_=permutation(t,p,.2,151,eligible)
    for condition in ("withheld","reviewed"):
        c=pairing_truth(case,condition,e,r)
        report=audit(c,t,e if condition=="reviewed" else None,r if condition=="reviewed" else None)
        score(c,report)
        actual={f["record_ids"][0]:f["status"] for f in report["findings"] if f["rule_id"]=="I3.cross_modal_pairing"}
        assert actual=={x["record_id"]:x["status"] for x in c.pair_statuses}


def test_reviewed_assertions_cannot_be_invented_from_mutated_pairing():
    t,p,e,r=fixture()
    bad=deepcopy(e);bad["assertions"][0]["participant_record_key"]="incorrect"
    try:reviewed_pairs(t,bad,r)
    except ValueError:pass
    else:raise AssertionError("Invalid binding accepted")


def test_c5_contracts_match_full_audit():
    t,p,e,r=fixture()
    sp=read("split_policy_v2.json");lp=read("lineage_policy_v2.json")
    for d in ("ds004796","ds004504"):
        variants=["participant_copy","acquisition_copy"]+(["derivative_copy"] if d=="ds004504" else [])
        for v in variants:
            c,meta=split_mutation(t,p,d,.2,163,v,sp,lp)
            assert len(c.tables["splits"])==len(t["splits"])+meta["actual_affected_count"]
            score(c,audit(c,t,e))


def test_c6_contracts_match_full_audit():
    t,p,e,r=fixture();mp=read("metric_policy_v2.json")
    for d in ("ds004796","ds004504"):
        for v in ("count_offset","duplicate_population","flip_inclusion","duplicate_prediction","window_count_as_participants"):
            c,meta=metric_mutation(t,p,d,.2,163,v,mp)
            score(c,audit(c,t,e))
            assert t["metric_summary"]==fixture()[0]["metric_summary"]


def test_mutations_are_deterministic_and_reference_unchanged():
    t,p,e,r=fixture(); prior=deepcopy((t,p))
    mp=read("metric_policy_v2.json")
    a,ma=metric_mutation(t,p,"ds004796",.2,163,"duplicate_prediction",mp)
    b,mb=metric_mutation(t,p,"ds004796",.2,163,"duplicate_prediction",mp)
    assert a.changes==b.changes and ma==mb and (t,p)==prior


def test_partial_review_limits_matched_c4_population():
    t,p,e,r=fixture()
    # Restrict to the first three actual pairs in the invented scope.
    approved_aids={a for row in t["pairings"][:3] for a in
                   (row["left_acquisition_id"],row["right_acquisition_id"])}
    r["approved_assertion_ids"]=[a["assertion_id"] for a in e["assertions"] if a["acquisition_id"] in approved_aids]
    eligible=reviewed_pairs(t,e,r)
    assert eligible=={0,1,2}
    case,meta=permutation(t,p,.2,151,eligible)
    c=pairing_truth(case,"reviewed",e,r)
    assert meta["eligible_count"]==3 and meta["actual_affected_count"]==2
    score(c,audit(c,t,e,r))
    assert Counter(x["status"] for x in c.pair_statuses)=={"confirmed_violation":2,"valid_relationship":1,"unverifiable":7}


def test_pairing_evaluation_checks_unmodified_rows_as_well_as_targets():
    import tempfile
    from neurofusion_qa.clean_controls_v2 import write_json,digest
    evaluate=runpy.run_path(str(ROOT/"scripts/evaluate_pairing_conditions_v2.py"))["evaluate"]
    t,p,e,r=fixture()
    case,_=permutation(t,p,.2,151)
    c=pairing_truth(case,"withheld",e,r)
    report=audit(c,t)
    row=next(x for x in c.pair_statuses if not x["targeted"])
    f=next(x for x in report["findings"] if x["rule_id"]=="I3.cross_modal_pairing" and x["record_ids"]==[row["record_id"]])
    f["status"]="valid_relationship"
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);truth=root/"truth.json";ap=root/"audit.json";index=root/"jobs.json"
        write_json(truth,dict(experiment_id="invented",evidence_condition="withheld",pairing_expected_statuses=c.pair_statuses))
        write_json(ap,report)
        write_json(index,{"jobs":[dict(experiment_id="invented",condition="withheld",corruption_family="C4",
                                      execution_status="completed",truth_path=str(truth),audit_path=str(ap),
                                      truth_sha256=digest(truth),audit_sha256=digest(ap))]})
        result=evaluate(index)["conditions"]["withheld"]
        assert result["targeted_status_accuracy"]==1 and result["exact_status_sets"]==0
