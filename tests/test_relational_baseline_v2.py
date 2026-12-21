"""Tests use invented fixtures; no real participant or file content assertions."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
import tempfile

from neurofusion_qa.analytical_corruptions_v2 import Case, permutation, split_mutation, metric_mutation
from neurofusion_qa.clean_controls_v2 import build_control,design,digest,write_json
from neurofusion_qa.relational_baseline_v2 import evaluate
from test_analytical_corruptions_v2 import fixture,audit,read,ROOT

SCHEMA=read("manifest_schema_v2.json")
JOIN=read("join_policy_v2.json")
PAIR=read("pairing_policy_v2.json")
SPLIT=read("split_policy_v2.json")
METRIC=read("metric_policy_v2.json")


def baseline(t,pred=None):
    return evaluate(t,SCHEMA,JOIN,PAIR,SPLIT,METRIC,pred)


def units(r):
    return {(f["table"],i) for f in r["findings"] for i in f["row_indices"]}


def rules(r):
    return {f["rule_id"] for f in r["findings"]}


def test_all_development_clean_profiles_are_supported():
    for n,profile,seed in design(read("benchmark_protocol_v2.json"),"development"):
        c=build_control(n,profile,seed,SCHEMA)
        r=evaluate(c["tables"],SCHEMA,JOIN,c["pairing_policy"],c["split_policy"],c["metric_policy"],c["predictions"])
        assert r["constraint_finding_count"]==0,(profile,r["findings"])


def test_required_values_keys_foreign_keys_and_scope_joins():
    t,p,_,_=fixture()
    t["participants"][0]["dataset_namespace"]=""
    t["acquisitions"][0]["participant_record_key"]="missing"
    t["acquisitions"].append(deepcopy(t["acquisitions"][1]))
    r=baseline(t,p)
    assert {"required_value","primary_key_uniqueness","foreign_key_reference","registry_join_consistency","exact_row_duplicate"}<=rules(r)
    assert ("participants",0) in units(r)


def test_anchor_cardinality_uses_distinct_neighbors_and_flags_duplicate_edges():
    t,p,_,_=fixture()
    old=t["acquisition_files"][0]
    t["acquisition_files"].append(deepcopy(old))
    r=baseline(t,p)
    assert "duplicate_relationship_acquisition_anchor" in rules(r)
    assert "maximum_cardinality" not in rules(r)
    t["acquisition_files"][-1]["file_ref_id"]=t["acquisition_files"][1]["file_ref_id"]
    assert "maximum_cardinality" in rules(baseline(t,p))


def test_conventional_pair_join_can_detect_permutations_without_authority():
    t,p,_,_=fixture()
    c,_=permutation(t,p,.2,151)
    result=baseline(c.tables,c.tables["prediction_membership"])
    assert "pair_declared_owner_consistency" in rules(result)
    assert {("pairings",x["row_index"]) for x in c.changes}<=units(result)
    assert "maximum_cardinality" not in rules(result)
    assert "independent_identity_evidence_and_biological_equivalence" in result["unsupported_checks"]


def test_direct_split_intersections_and_cross_fold_reuse():
    t,p,_,_=fixture()
    assert "split_intersection" not in rules(baseline(t,p))
    for v in ("participant_copy","acquisition_copy","derivative_copy"):
        c,_=split_mutation(t,p,"ds004504",.2,163,v,SPLIT,read("lineage_policy_v2.json"))
        assert "split_intersection" in rules(baseline(c.tables,c.tables["prediction_membership"]))


def test_candidate_count_and_duplicate_membership_checks():
    t,p,_,_=fixture()
    for v in ("count_offset","duplicate_population","flip_inclusion","duplicate_prediction","window_count_as_participants"):
        c,_=metric_mutation(t,p,"ds004796",.2,163,v,METRIC)
        r=baseline(c.tables,c.tables["prediction_membership"])
        assert { (x["table"],x["row_index"]) for x in c.changes }<=units(r),(v,r)


def test_independent_reference_adds_coverage_for_coordinated_population_omission():
    # A fully self-consistent candidate population omission is not detectable by
    # candidate-only counts. This is a unit-level demonstration, not an E3 result.
    t,p,_,_=fixture()
    c=Case(t,p)
    pol=METRIC["populations"][0]
    mid=pol["metrics"][0]["metric_id"]
    victim=next(r for r in c.tables["metric_population"] if r["analysis_id"]==pol["analysis_id"] and r["aggregation_level"]==pol["aggregation_level"] and r["inclusion_status"]=="included")
    c.tables["metric_population"].remove(victim)
    c.tables["prediction_membership"]=[r for r in c.tables["prediction_membership"] if not (r["metric_id"]==mid and r["sample_id"]==victim["sample_id"])]
    metric=next(r for r in c.tables["metric_summary"] if r["metric_id"]==mid)
    metric["reported_denominator"]=str(int(metric["reported_denominator"])-1)
    assert baseline(c.tables,c.tables["prediction_membership"])["constraint_finding_count"]==0
    result=audit(c,t)
    assert any(f["invariant"]=="I6" and f["status"]=="confirmed_violation" for f in result["findings"])


def test_baseline_subprocess_does_not_receive_reference_or_truth():
    sys.path.insert(0,str(ROOT/"scripts"))
    try:
        cmd=runpy.run_path(str(ROOT/"scripts/run_relational_baseline_v2.py"))["command"]
        args=cmd(Path("bundle"),Path("bundle/candidate"),Path("run/audit.json"),Path("bundle/config"),None)
        assert not any("truth" in x or "metric_reference" in x or "pairing_evidence" in x or "pairing_review" in x for x in args)
    finally:
        sys.path.pop(0)


def test_comparison_counts_withheld_separately_and_keeps_failed_jobs():
    compare=runpy.run_path(str(ROOT/"scripts/evaluate_relational_comparison_v2.py"))["evaluate"]
    with tempfile.TemporaryDirectory() as s:
        root=Path(s); bpath=root/"bi.json";ipath=root/"ii.json";tp=root/"truth.json";bp=root/"b.json";ap=root/"a.json"
        truth=dict(experiment_id="withheld",dataset="invented",corruption_family="C4",expected_findings=[],
                   clean_control=False,evidence_condition="withheld",mutations=[dict(table="pairings",row_index=0)])
        write_json(tp,truth)
        write_json(bp,dict(method="conventional_relational_baseline_v2",constraint_finding_count=1,checks={"pair":"evaluated"},
                           findings=[dict(rule_id="pair_declared_owner_consistency",table="pairings",row_indices=[0])]))
        write_json(ap,dict(confirmed_violation_count=0,unverifiable_count=1,
                           findings=[dict(status="unverifiable",table="pairings",row_indices=[0])]))
        j=dict(experiment_id="withheld",dataset="invented",corruption_family="C4",condition="withheld",
               execution_status="completed",truth_path=str(tp),truth_sha256=digest(tp))
        baseline_index=dict(method="conventional_relational_baseline_v2",mode="development",generation_index_sha256="same",
                            scope="E3_C4_C5_C6",reference_audit=None,git_commit="dev",jobs=[dict(j,audit_path=str(bp),audit_sha256=digest(bp))])
        ig_index=dict(mode="development",generation_index_sha256="same",git_commit="dev",
                      jobs=[dict(j,audit_path=str(ap),audit_sha256=digest(ap))])
        write_json(bpath,baseline_index);write_json(ipath,ig_index)
        r=compare([(bpath,ipath)])["overall"]
        assert r["matched_valid"]==1 and r["clean_controls"]==0
        assert r["evidence_withheld"]["baseline_mutated_row_alerts"]==1
        assert r["evidence_withheld"]["proposed_unverifiable_mutated_rows"]==1
        ig_index["jobs"][0]["execution_status"]="failed"
        write_json(ipath,ig_index)
        r=compare([(bpath,ipath)])["overall"]
        assert r["failed"]==1 and r["scheduled"]==1
