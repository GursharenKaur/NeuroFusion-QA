import json
import tempfile
from collections import Counter
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.evaluation_v2 import (
    evaluate_configuration, evaluate_job_index, summarize_jobs, wilson_interval,
    bootstrap_configuration_intervals, locations,
)


def finding(rule="I1.namespace_completeness", ids=("p",), rows=(0,),
            table="participants",status="confirmed_violation", evidence=None):
    return dict(invariant=rule.split(".")[0],rule_id=rule,table=table,status=status,
                record_ids=list(ids),row_indices=list(rows),evidence=evidence or {})


def truth(expected=(), *, eid="case", complete=True, family="C1"):
    return dict(truth_version="1.0",experiment_id=eid,experiment_group="E3",
                dataset="synthetic_fixture",corruption_family=family,
                unverifiable_expected_complete=complete,expected_findings=list(expected),
                clean_control=(family=="clean"),
                families_required=["I1","I2","I3","I4","I5","I6"])


def audit(findings=()):
    f=list(findings); c=Counter(x["status"] for x in f)
    return dict(families_executed=["I1","I2","I3","I4","I5","I6"],findings=f,
                finding_count=len(f),confirmed_violation_count=c["confirmed_violation"],
                unverifiable_count=c["unverifiable"],findings_by_status=dict(c))


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("Invalid evaluation input accepted")


def test_exact_detection_classification_localization():
    e=finding()
    r=evaluate_configuration(truth([e]),audit([e]))
    assert r["confirmed_finding_sets"]["exact_match"]
    assert r["record_localization"]["tp"]==1
    assert r["rule_localization"]["f1"]==1
    assert r["invariant_classification"]["exact_match"]


def test_extra_detection_not_filtered_using_truth():
    e=finding()
    extra=finding(ids=("other",),rows=(1,))
    r=evaluate_configuration(truth([e]),audit([e,extra]))
    assert r["record_localization"]["fp"]==1
    assert r["confirmed_finding_sets"]["fp"]==1
    assert not r["confirmed_finding_sets"]["exact_match"]


def test_wrong_invariant_detects_configuration_but_not_correct_type():
    r=evaluate_configuration(truth([finding()]),audit([finding("I2.maximum_cardinality")]))
    assert r["detected_configuration_fault"]
    assert r["invariant_classification"]["tp"]==0
    assert r["invariant_classification"]["fp"]==1
    assert r["invariant_classification"]["fn"]==1


def test_wrong_rule_same_record_localization():
    r=evaluate_configuration(truth([finding()]),audit([finding("I1.record_id_completeness")]))
    assert r["record_localization"]["tp"]==1
    assert r["rule_localization"]["tp"]==0
    assert not r["confirmed_finding_sets"]["exact_match"]


def test_context_distinguishes_join_rules():
    e=finding("I2.duplicate_relationship",evidence={"relationship":"acquisition_file"})
    p=finding("I2.duplicate_relationship",evidence={"relationship":"acquisition_anchor"})
    r=evaluate_configuration(truth([e]),audit([p]))
    assert r["record_localization"]["tp"]==1
    assert r["rule_localization"]["fp"]==1 and r["rule_localization"]["fn"]==1


def test_duplicate_ids_at_distinct_row_occurrences_are_not_collapsed():
    e=finding(ids=("p","p"),rows=(0,1))
    r=evaluate_configuration(truth([e]),audit([e]))
    assert r["record_localization"]["tp"]==2


def test_partial_group_localization_not_exact():
    e=finding(ids=("p","q"),rows=(0,1))
    p=finding(ids=("p",),rows=(0,))
    r=evaluate_configuration(truth([e]),audit([p]))
    assert r["record_localization"]["tp"]==1 and r["record_localization"]["fn"]==1
    assert not r["confirmed_finding_sets"]["exact_match"]


def test_valid_and_na_are_not_false_positives():
    f=[finding(status="valid_relationship"),finding("I3.dataset_applicability",status="not_applicable")]
    r=evaluate_configuration(truth(family="clean"),audit(f))
    assert not r["detected_configuration_fault"] and r["confirmed_finding_sets"]["exact_match"]
    assert r["record_localization"]["f1"] is None


def test_unverifiable_is_not_confirmed_detection():
    e=finding(); p=dict(e,status="unverifiable")
    r=evaluate_configuration(truth([e]),audit([p]))
    assert not r["detected_configuration_fault"]
    assert r["record_localization"]["fn"]==1
    assert r["unverifiable_finding_sets"]["fp"]==1


def test_expected_unverifiable_incorrectly_confirmed_is_false_positive():
    u=finding(status="unverifiable")
    r=evaluate_configuration(truth([u]),audit([dict(u,status="confirmed_violation")]))
    assert r["confirmed_fp_on_expected_unverifiable_records"]==1
    assert r["record_localization"]["fp"]==1


def test_partial_unknown_truth_not_claimed_exact():
    r=evaluate_configuration(truth(complete=False),audit([finding(status="unverifiable")]))
    assert r["unverifiable_finding_sets"] is None
    assert r["confirmed_plus_unverifiable_exact_match"] is None


def test_missing_expected_unit_localized_without_observed_row():
    f=finding("I6.population_traceability",ids=("population",),rows=(),table="metric_population",
              evidence={"population_id":"population","missing_sample_ids":["s1","s2"]})
    assert locations(f)==[("missing_sample","s1",None),("missing_sample","s2",None)]
    r=evaluate_configuration(truth([f]),audit([f]))
    assert r["record_localization"]["tp"]==2


def test_explicit_negative_population_fpr_and_outside_fp():
    t=truth([finding()])
    t["negative_units"]=[dict(invariant="I1",table="participants",record_id="negative",
                               row_index=1,location_kind="observed_row"),
                         dict(invariant="I1",table="participants",record_id="negative2",
                               row_index=2,location_kind="observed_row")]
    r=evaluate_configuration(t,audit([finding(),finding(ids=("negative",),rows=(1,)),
                                     finding(ids=("outside",),rows=(3,))]))
    assert r["false_positive_rate"]==0.5
    assert r["false_positives_outside_defined_negative_population"]==1


def test_no_negative_population_no_fpr():
    r=evaluate_configuration(truth(),audit([finding()]))
    assert r["false_positive_rate"] is None


def test_duplicate_finding_identity_is_invalid_artifact():
    f=finding()
    rejected(lambda:evaluate_configuration(truth([f]),audit([f,f])))


def test_misaligned_row_and_record_identity_is_invalid():
    rejected(lambda:evaluate_configuration(truth(),audit([finding(ids=("p","q"),rows=(0,))])))


def test_summary_disagreement_invalid():
    a=audit([finding()])
    a["confirmed_violation_count"]=0
    rejected(lambda:evaluate_configuration(truth(),a))


def test_partial_execution_invalid_for_declared_family_population():
    a=audit()
    a["families_executed"]=["I1"]
    rejected(lambda:evaluate_configuration(truth(),a))


def test_configuration_clean_rate_and_failed_job_retention():
    a=evaluate_configuration(truth([finding()],eid="fault"),audit([finding()]))
    b=evaluate_configuration(truth(eid="clean",family="clean"),audit([finding()]))
    c={"experiment_id":"failed","status":"failed","expected_configuration_fault":True}
    s=summarize_jobs([a,b,c])
    assert s["valid_jobs"]==2 and s["failed_jobs"]==1 and s["scheduled_jobs"]==3
    assert s["configuration_detection"]["clean_false_alarm_rate"]==1
    assert s["configuration_detection"]["detection_lower_bound_including_known_failed_positive_jobs"]==0.5


def test_job_index_retains_missing_audit_and_valid_jobs():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        (p/"t1.json").write_text(json.dumps(truth([finding()],eid="one")))
        (p/"t2.json").write_text(json.dumps(truth(eid="two",family="clean")))
        (p/"a1.json").write_text(json.dumps(audit([finding()])))
        (p/"index.json").write_text(json.dumps(dict(index_version="1.0",jobs=[
            dict(experiment_id="one",truth_path="t1.json",audit_path="a1.json",execution_status="completed"),
            dict(experiment_id="two",truth_path="t2.json",audit_path="missing.json",execution_status="completed")
        ])))
        result=evaluate_job_index(p/"index.json")
        assert [j["status"] for j in result["jobs"]]==["valid","failed"]
        assert result["overall"]["scheduled_jobs"]==2


def test_duplicate_job_ids_rejected_not_deduplicated():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/"index.json"
        p.write_text(json.dumps(dict(index_version="1.0",jobs=[{"experiment_id":"a"},{"experiment_id":"a"}])))
        rejected(lambda:evaluate_job_index(p))


def test_recorded_failed_run_not_reclassified_successful():
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        (p/"t.json").write_text(json.dumps(truth([finding()],eid="one")))
        (p/"a.json").write_text(json.dumps(audit([finding()])))
        (p/"index.json").write_text(json.dumps(dict(index_version="1.0",jobs=[
            dict(experiment_id="one",truth_path="t.json",audit_path="a.json",execution_status="failed",failure_reason="timeout")
        ])))
        r=evaluate_job_index(p/"index.json")
        assert r["jobs"][0]["status"]=="failed" and "timeout" in r["jobs"][0]["error"]


def test_wilson_interval_not_perfect_at_finite_sample():
    low,high=wilson_interval(100,100)
    assert 0.9<low<1 and high>0.999
    assert wilson_interval(0,0) is None


def test_bootstrap_resamples_configurations_deterministically():
    data=[dict(tp=4,fp=1,fn=0),dict(tp=1,fp=0,fn=3)]
    a=bootstrap_configuration_intervals(data,repetitions=50)
    b=bootstrap_configuration_intervals(data,repetitions=50)
    assert a==b and a["sampling_unit"]=="configuration"


def test_input_artifacts_remain_unchanged():
    e=truth([finding()]); a=audit([finding()])
    before=deepcopy((e,a))
    evaluate_configuration(e,a)
    assert (e,a)==before

def test_evidence_withheld_configuration_not_counted_as_clean_control():
    u=finding(status="unverifiable")
    negative=evaluate_configuration(truth([u],family="C4"),audit([u]))
    clean=evaluate_configuration(truth(family="clean"),audit())
    summary=summarize_jobs([negative,clean])["configuration_detection"]
    assert summary["negative_configurations"] == 2
    assert summary["clean_configurations"] == 1
    assert summary["clean_false_alarm_rate"] == 0


def test_true_fault_cannot_be_labelled_clean():
    t=truth([finding()],family="clean")
    rejected(lambda:evaluate_configuration(t,audit()))
