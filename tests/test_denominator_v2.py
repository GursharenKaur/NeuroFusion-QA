import hashlib
import json
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.denominator_v2 import (
    audit_denominator_v2, parse_metric_policy, reconstruct_population,
    load_prediction_memberships, load_metric_policy, read_tsv_bytes,
)
from neurofusion_qa.findings_v2 import FindingStatus as S
from scripts.build_metric_fixtures_v2 import generate_metric_memberships

AN = "fixture_analysis"


def spec(kinds=("participant",), **overrides):
    values = []
    for kind in kinds:
        level = "window" if kind == "synthetic_window" else kind
        value = dict(
            population_id=level, analysis_id=AN, aggregation_level=level, unit_kind=kind,
            selected_split="test", selected_role="evaluation", folds=["0","1"],
            fold_aggregation="unique_unit", aggregation_policy="pooled_unique_test_units",
            allowed_modalities=["EEG"] if kind == "synthetic_window" else [],
            excluded_participant_record_keys=[], slots_per_source=3 if kind == "synthetic_window" else 0,
            metrics=[{"metric_id":"metric_" + level,"metric_name":"fixture_population_size"}],
        )
        value.update(overrides)
        values.append(value)
    return dict(policy_version="1.0", populations=values)


def ref():
    people = [dict(version_record_key=k) for k in ("p1","p2","p3")]
    acquisitions = [
        dict(acquisition_id="a1",participant_record_key="p1",modality="EEG"),
        dict(acquisition_id="a2",participant_record_key="p1",modality="MRI"),
        dict(acquisition_id="a3",participant_record_key="p2",modality="EEG"),
        dict(acquisition_id="a4",participant_record_key="p3",modality="EEG"),
    ]
    derivatives = [dict(derivative_id="d1", participant_record_key="p1"),
                   dict(derivative_id="d2", participant_record_key="p2")]
    rows = []
    def add(owner, aid="", did="", fold="0", split="test"):
        rows.append(dict(membership_id=f"m{len(rows)}",analysis_id=AN,fold=fold,split=split,
                         analysis_role="evaluation" if split=="test" else "training",
                         participant_record_key=owner,acquisition_id=aid,derivative_id=did))
    for owner, fold in (("p1","0"),("p2","1")):
        add(owner,fold=fold)
        for a in acquisitions:
            if a["participant_record_key"]==owner:
                add(owner,aid=a["acquisition_id"],fold=fold)
        for d in derivatives:
            if d["participant_record_key"]==owner:
                add(owner,did=d["derivative_id"],fold=fold)
    add("p3",fold="0",split="train")
    add("p3",aid="a4",fold="0",split="train")
    return dict(participants=people,acquisitions=acquisitions,derivatives=derivatives,splits=rows)


def fixture(kinds=("participant",), **overrides):
    reference = ref()
    policies = parse_metric_policy(spec(kinds,**overrides))
    pops, summaries, preds, sums = generate_metric_memberships(reference,policies)
    return dict(metric_population=pops,metric_summary=summaries),policies,reference,preds,sums


def run(t,p,r,pred):
    return audit_denominator_v2(t,p,r,pred)


def find(fs, rule, status=S.CONFIRMED_VIOLATION, reason=None):
    matches=[f for f in fs if f.rule_id=="I6."+rule and f.status==status
             and (reason is None or reason in f.evidence["violations"]+f.evidence["unverifiable_reasons"])]
    assert matches,(rule,reason,fs)
    return matches


def valid(t,p,r,pred):
    fs=run(t,p,r,pred)
    assert fs and all(f.status==S.VALID_RELATIONSHIP for f in fs),fs
    return fs


def test_correct_participant_denominator():
    t,p,r,pred,_=fixture()
    fs=valid(t,p,r,pred)
    assert len(fs)==3 and t["metric_summary"][0]["reported_denominator"]=="2"


def test_different_aggregation_levels_have_different_denominators():
    t,p,r,pred,_=fixture(("participant","acquisition","derivative","synthetic_window"))
    valid(t,p,r,pred)
    counts={m["metric_id"]:m["reported_denominator"] for m in t["metric_summary"]}
    assert counts=={"metric_participant":"2","metric_acquisition":"3",
                    "metric_derivative":"2","metric_window":"6"}


def test_window_count_as_participant_denominator_is_detected():
    t,p,r,pred,_=fixture(("participant","synthetic_window"))
    t["metric_summary"][0]["reported_denominator"]="6"
    f=find(run(t,p,r,pred),"denominator_traceability",reason="reported_denominator_disagrees_with_reference")[0]
    assert f.record_ids==("metric_participant",)


def test_duplicate_prediction_membership_even_when_denominator_unchanged():
    t,p,r,pred,_=fixture()
    pred.append(dict(pred[0],prediction_id="duplicate"))
    f=find(run(t,p,r,pred),"prediction_traceability",reason="duplicate_prediction_membership")[0]
    assert len(f.row_indices)==2
    find(run(t,p,r,pred),"denominator_traceability",reason="prediction_traceability_not_satisfied")


def test_duplicate_population_membership_even_with_same_unique_count():
    t,p,r,pred,_=fixture()
    t["metric_population"].append(dict(t["metric_population"][0],membership_id="dup"))
    find(run(t,p,r,pred),"population_traceability",reason="duplicate_population_unit")


def test_duplicate_prediction_id_different_units():
    t,p,r,pred,_=fixture()
    pred[1]["prediction_id"]=pred[0]["prediction_id"]
    find(run(t,p,r,pred),"prediction_traceability",reason="prediction_id_missing_or_duplicated")


def test_duplicate_metric_summary_is_detected():
    t,p,r,pred,_=fixture()
    t["metric_summary"].append(deepcopy(t["metric_summary"][0]))
    find(run(t,p,r,pred),"denominator_traceability",reason="metric_summary_missing_or_duplicated")


def test_reported_population_and_prediction_counts_can_all_agree_but_be_wrong():
    t,p,r,pred,_=fixture()
    t["metric_population"].pop()
    pred.pop()
    t["metric_summary"][0]["reported_denominator"]="1"
    f=run(t,p,r,pred)
    find(f,"population_traceability",reason="expected_population_units_missing")
    find(f,"prediction_traceability",reason="expected_prediction_memberships_missing")
    find(f,"denominator_traceability",reason="reported_denominator_disagrees_with_reference")


def test_wrong_membership_preserves_count_but_is_detected():
    t,p,r,pred,_=fixture()
    t["metric_population"][0]["sample_id"]="wrong_unit"
    pred[0]["sample_id"]="wrong_unit"
    f=run(t,p,r,pred)
    find(f,"population_traceability",reason="unexpected_population_unit")
    find(f,"prediction_traceability",reason="prediction_outside_expected_included_population")
    find(f,"denominator_traceability",reason="population_traceability_not_satisfied")


def test_wrong_owner_prediction_with_correct_unit_is_detected():
    t,p,r,pred,_=fixture()
    pred[0]["participant_record_key"]="other"
    find(run(t,p,r,pred),"prediction_traceability",reason="prediction_owner_or_evaluation_fold_conflict")


def test_wrong_prediction_fold_is_detected():
    t,p,r,pred,_=fixture()
    pred[0]["evaluation_folds"]='["1"]'
    find(run(t,p,r,pred),"prediction_traceability",reason="prediction_owner_or_evaluation_fold_conflict")


def test_wrong_aggregation_policy_is_detected():
    t,p,r,pred,_=fixture()
    t["metric_summary"][0]["aggregation_policy"]="window_level"
    find(run(t,p,r,pred),"denominator_traceability",reason="metric_analysis_name_or_aggregation_policy_conflict")


def test_invalid_reported_denominator():
    for bad in ("2.0","-1","", "NaN"):
        t,p,r,pred,_=fixture()
        t["metric_summary"][0]["reported_denominator"]=bad
        find(run(t,p,r,pred),"denominator_traceability",reason="reported_denominator_invalid")


def test_independently_configured_exclusions_are_valid():
    t,p,r,pred,_=fixture(excluded_participant_record_keys=["p1"])
    valid(t,p,r,pred)
    assert len(pred)==1 and len(t["metric_population"])==2
    assert {row["inclusion_status"] for row in t["metric_population"]}=={"included","excluded"}


def test_changed_exclusion_cannot_silently_reduce_denominator():
    t,p,r,pred,_=fixture()
    t["metric_population"][0]["inclusion_status"]="excluded"
    pred.pop(0)
    t["metric_summary"][0]["reported_denominator"]="1"
    find(run(t,p,r,pred),"population_traceability",reason="population_inclusion_conflicts_with_reference")


def test_modality_specific_acquisition_population():
    t,p,r,pred,_=fixture(("acquisition",),allowed_modalities=["EEG"])
    valid(t,p,r,pred)
    assert len(t["metric_population"])==3 and len(pred)==2


def test_fold_unit_vs_unique_unit_is_explicit():
    reference=ref()
    # Explicitly allowed repeated evaluation of the same participant across folds.
    row=deepcopy(reference["splits"][0])
    row.update(membership_id="repeat",fold="1")
    reference["splits"].append(row)
    for mode,count in (("unique_unit",2),("fold_unit",3)):
        policy=parse_metric_policy(spec(fold_aggregation=mode))
        pops,metrics,pred,_=generate_metric_memberships(reference,policy)
        valid(dict(metric_population=pops,metric_summary=metrics),policy,reference,pred)
        assert len(pops)==count


def test_reference_ignores_corrupted_audited_split():
    t,p,r,pred,_=fixture()
    t["splits"]=[{"participant_record_key":"wrong"}]
    valid(t,p,r,pred)


def test_missing_reference_never_confirms_traceability():
    t,p,r,pred,_=fixture()
    fs=run(t,p,None,pred)
    assert all(f.status==S.UNVERIFIABLE for f in fs)


def test_missing_prediction_artifact_is_unverifiable():
    t,p,r,pred,_=fixture()
    fs=run(t,p,r,None)
    find(fs,"prediction_traceability",S.UNVERIFIABLE,"prediction_membership_artifact_unavailable")
    find(fs,"denominator_traceability",S.UNVERIFIABLE)


def test_present_empty_prediction_artifact_has_missing_memberships():
    t,p,r,pred,_=fixture()
    find(run(t,p,r,[]),"prediction_traceability",reason="expected_prediction_memberships_missing")


def test_empty_metric_manifests_not_applicable():
    t,p,r,pred,_=fixture()
    fs=run(dict(metric_population=[],metric_summary=[]),p,None,None)
    assert len(fs)==1 and fs[0].status==S.NOT_APPLICABLE


def test_prediction_membership_wrong_population():
    t,p,r,pred,_=fixture()
    pred[0]["population_id"]="unknown"
    find(run(t,p,r,pred),"prediction_traceability",reason="prediction_population_or_analysis_conflict")


def test_unknown_metric_policy_is_unverifiable_not_valid():
    t,p,r,pred,_=fixture()
    t["metric_summary"].append(dict(t["metric_summary"][0],metric_id="unknown"))
    find(run(t,p,r,pred),"metric_policy_unavailable",S.UNVERIFIABLE)


def test_multiple_metrics_may_share_one_population():
    t,p,r,pred,_=fixture(metrics=[{"metric_id":"a","metric_name":"one"},
                                  {"metric_id":"b","metric_name":"two"}])
    fs=valid(t,p,r,pred)
    assert len(fs)==5 and len(t["metric_population"])==2 and len(pred)==4


def test_reference_duplicate_unit_in_same_fold_rejected():
    r=ref()
    r["splits"].append(dict(r["splits"][0],membership_id="clone"))
    policy=next(iter(parse_metric_policy(spec()).values()))
    try:
        reconstruct_population(r,policy)
    except ValueError:
        pass
    else:
        raise AssertionError("Duplicate reference evaluation unit ignored")


def test_reference_missing_configured_fold_rejected():
    r=ref()
    r["splits"]=[row for row in r["splits"] if row["fold"]!="1"]
    policy=next(iter(parse_metric_policy(spec()).values()))
    try:
        reconstruct_population(r,policy)
    except ValueError:
        pass
    else:
        raise AssertionError("Missing configured source fold ignored")


def test_ambiguous_population_mapping_rejected():
    cfg=spec()
    cfg["populations"].append(dict(cfg["populations"][0],population_id="other"))
    try:
        parse_metric_policy(cfg)
    except ValueError:
        pass
    else:
        raise AssertionError("Ambiguous population binding accepted")


def test_malformed_tsv_rejected():
    for payload in (b"id\tid\n1\t2\n",b"id\tvalue\n1\n",b"id\tvalue\n1\t2\t3\n"):
        try:
            read_tsv_bytes(payload,{"id","value"})
        except ValueError:
            pass
        else:
            raise AssertionError("Malformed TSV accepted")


def test_input_nonmutation_and_policy_hash():
    t,p,r,pred,_=fixture()
    before=deepcopy((t,r,pred))
    valid(t,p,r,pred)
    assert (t,r,pred)==before
    path=Path(__file__).resolve().parents[1]/"config/metric_policy_v2.json"
    policies,sha=load_metric_policy(path)
    assert len(policies)==7 and sha==hashlib.sha256(path.read_bytes()).hexdigest()


def test_reference_fixture_digests_are_checked_when_available():
    import csv
    import tempfile
    from neurofusion_qa.denominator_v2 import load_metric_reference
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        source=ref()
        hashes={}
        for name,rows in source.items():
            p=root/(name+".tsv")
            with p.open("w",encoding="utf-8",newline="") as h:
                writer=csv.DictWriter(h,fieldnames=list(rows[0]),delimiter="\t")
                writer.writeheader()
                writer.writerows(rows)
            hashes[p.name]=hashlib.sha256(p.read_bytes()).hexdigest()
        meta={"split_manifest_sha256":hashes["splits.tsv"],"source_manifest_hashes":hashes}
        (root/"fixture_metadata.json").write_text(json.dumps(meta))
        _, seen=load_metric_reference(root)
        assert hashes==seen
        meta["split_manifest_sha256"]="different"
        (root/"fixture_metadata.json").write_text(json.dumps(meta))
        try:
            load_metric_reference(root)
        except ValueError:
            pass
        else:
            raise AssertionError("Reference digest mismatch ignored")


def test_prediction_membership_hash_and_schema():
    import csv
    import tempfile
    from neurofusion_qa.denominator_v2 import PRED_FIELDS
    _,_,_,pred,_=fixture()
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"prediction_membership.tsv"
        with path.open("w",encoding="utf-8",newline="") as handle:
            writer=csv.DictWriter(handle,fieldnames=sorted(PRED_FIELDS),delimiter="\t")
            writer.writeheader()
            writer.writerows(pred)
        rows,sha=load_prediction_memberships(path)
        assert rows==pred and sha==hashlib.sha256(path.read_bytes()).hexdigest()
