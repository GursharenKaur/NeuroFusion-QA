"""Recount formal experiments by dataset, corruption, severity and actual edits.

The original oracle is unchanged. Direct changed/inserted/deleted row
occurrences, generator target units and invariant/rule localization are separate.
E5 edit-time coordinates are replayed from a pristine constructed fixture.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
import math
from pathlib import Path
import time

from neurofusion_qa.clean_controls_v2 import build_control, digest, write_json
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle
from neurofusion_qa.denominator_v2 import load_prediction_memberships
from neurofusion_qa.evaluation_v2 import evaluate_configuration
try:
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard, read, project_truth, transitions, summarize as a3_summarize
    from scripts.run_provenance_ablation_v2 import original_indexes
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
    from scripts.report_assessment_status_v2 import report_counts, STATUSES
    from scripts.evaluate_enhanced_relational_comparison_v2 import row_units
    from scripts.summarize_reviewed_pairing_coverage_v2 import summarize as pairing_recount
except ModuleNotFoundError:
    from run_metric_reference_ablation_v2 import FREEZE, source_guard, read, project_truth, transitions, summarize as a3_summarize
    from run_provenance_ablation_v2 import original_indexes
    from run_clean_controls_v2 import git_info, verify_hashes
    from report_assessment_status_v2 import report_counts, STATUSES
    from evaluate_enhanced_relational_comparison_v2 import row_units
    from summarize_reviewed_pairing_coverage_v2 import summarize as pairing_recount

LABELS = {"E2", "E3A", "E3B", "E5"}
BASE_LABELS = LABELS - {"E5"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bound(path, sha):
    require(bool(sha) and digest(Path(path)) == sha, "Artifact digest mismatch: " + str(path))
    return read(path)


def ratio(n, d):
    return n/d if d else None


def replay(pristine, mutations, candidate):
    """Replay in order using occurrence tokens, not IDs or edit-time coordinates.

    An occurrence can be touched repeatedly. Net modified existing records,
    surviving insertions and deleted originals are mutually exclusive. A
    reverted or subsequently removed insertion is counted as touched, not net.
    Returned candidate coordinates exclude absent/deleted records.
    """
    require(set(pristine) == set(candidate), "Pristine/candidate table inventory mismatch")
    current = {t: [(("original", i), dict(row)) for i, row in enumerate(rows)] for t,rows in pristine.items()}
    touched = defaultdict(set); operations = Counter()
    for number, m in enumerate(mutations):
        table = m["table"]
        require(table in current, "Mutation table not in pristine input")
        rows = current[table]
        fields = set(m) & {"row", "row_index"}
        require(len(fields) == 1, "Ambiguous mutation coordinate")
        layout = next(iter(fields)); i = m[layout]
        require(type(i) is int and 0 <= i <= len(rows), "Invalid edit-time row position")
        old, new = m["before"], m["after"]
        if "field" in m:
            require(layout == "row" and i < len(rows), "Invalid E5 field edit")
            tok, row = rows[i]; field = m["field"]
            require(field in row and row[field] == old and old != new, "Field edit before value mismatch/no-op")
            require(isinstance(new, str), "Field edit must preserve TSV string representation")
            rows[i] = (tok, {**row, field:new}); kind = "modify"
        elif old is None:
            require(isinstance(new, dict) and i == len(rows), "Unexpected non-append insertion")
            if layout == "row_index":
                require(m.get("operation") in ("insert", "insert_duplicate"), "Invalid insertion operation")
                src = m["source_row_index"]
                require(type(src) is int and 0 <= src < len(rows), "Invalid source row coordinate")
                if m["operation"] == "insert_duplicate":
                    require(rows[src][1] == new, "Duplicate differs from its source")
            tok = ("inserted", number)
            rows.insert(i,(tok,dict(new))); kind = "insert"
        elif new is None:
            require(layout == "row" and i < len(rows) and rows[i][1] == old, "Deletion before row mismatch")
            tok,_ = rows.pop(i); kind = "delete"
        else:
            require(layout == "row_index" and m.get("operation")=="modify" and i < len(rows)
                    and rows[i][1] == old and old != new and isinstance(new,dict) and old.keys()==new.keys(), "Modification before row mismatch/no-op")
            tok = rows[i][0];rows[i]=(tok,dict(new));kind="modify"
        touched[table].add(tok);operations[kind]+=1
    by_table = {}; locations = set()
    for t, rows in current.items():
        require([row for _,row in rows] == candidate[t], "Replayed candidate differs: " + t)
        survivors = {tok for tok,_ in rows}
        modified = {tok for tok,row in rows if tok[0]=="original" and row!=pristine[t][tok[1]]}
        inserted = {tok for tok,_ in rows if tok[0]=="inserted"}
        deleted = {("original",i) for i in range(len(pristine[t]))} - survivors
        require(modified|inserted|deleted <= touched[t], "Unlogged net row change")
        locations.update((t,i) for i,(tok,_) in enumerate(rows) if tok in modified|inserted)
        by_table[t] = dict(original_rows=len(pristine[t]),candidate_rows=len(rows),modified_existing=len(modified),
                           inserted=len(inserted),deleted=len(deleted),distinct_touched=len(touched[t]),
                           net_directly_affected=len(modified|inserted|deleted))
    total = {k:sum(x[k] for x in by_table.values()) for k in
             ("modified_existing","inserted","deleted","distinct_touched","net_directly_affected")}
    return dict(**total, mutation_operations=len(mutations), operation_counts=dict(operations),
                by_table=by_table, candidate_coordinates=sorted(locations))


def with_predictions(tables, path):
    rows,_ = load_prediction_memberships(path)
    return {**tables, "prediction_membership":rows}


def inputs_for(label,bundle,plan,schema):
    hashes = plan.get("immutable_hashes",plan.get("config_hashes"))
    require(bool(hashes),"Missing immutable bundle hashes")
    verify_hashes(bundle,hashes)
    if label == "E3A":
        verify_hashes(bundle/"reference",plan["reference_hashes"])
        return load_manifest_bundle(bundle/"reference",schema)
    if label == "E3B":
        return with_predictions(load_manifest_bundle(bundle/"pristine",schema),bundle/"pristine/prediction_membership.tsv")
    return None


def pristine_for(label,case,schema,spec,common):
    if common is not None:
        return common
    fixture = build_control(spec["participant_count"],spec["profile"],spec["seed"],schema)
    require(fixture["fingerprint"] == spec["semantic_fingerprint"], "Synthetic reference fingerprint differs")
    # Reconstructed from the frozen clean-control constructor, without auditor
    # or mutation-generator calls. Validate independently retained selection.
    for t in ("participants","acquisitions","derivatives","splits"):
        from neurofusion_qa.manifest_v2 import load_table
        saved = load_table(case/"reference"/(t+".tsv"),schema["tables"][t]["columns"])
        require(saved == fixture["tables"][t],"Synthetic pristine reference mismatch: "+t)
    return {**fixture["tables"],"prediction_membership":fixture["predictions"]}


def candidate_for(label,case,schema):
    t = load_manifest_bundle(case/"candidate",schema)
    if label != "E3A":
        folder = case/"candidate" if label=="E3B" else case/"audit_inputs"
        t = with_predictions(t,folder/"prediction_membership.tsv")
    return t


def severity_metadata(label,truth,edits):
    family, variant = truth["corruption_family"], truth.get("variant")
    requested, actual, n, k = (truth.get(x) for x in ("requested_severity","actual_severity","eligible_count","actual_affected_count"))
    if family == "clean":
        require(edits["net_directly_affected"]==0 and not truth["mutations"],"Clean control changed records")
        return dict(severity_kind="clean",target_unit="none",requested_severity=requested,actual_severity=actual,
                    eligible_units=n,affected_target_units=0,absolute_denominator_error=None)
    if label == "E5":
        require(requested is None and actual is None and k is None,"Combined fault has no common numeric severity")
        return dict(severity_kind="fixed_combination",target_unit="heterogeneous_direct_rows",requested_severity=None,
                    actual_severity=None,eligible_units=None,affected_target_units=None,absolute_denominator_error=None)
    require(type(n) is int and n>0 and type(k) is int and k>0 and isinstance(actual,(int,float)) and math.isclose(actual,k/n,rel_tol=1e-12),
            "Generator severity/affected count inconsistent")
    ids=truth["target_ids"]
    require(len(ids)==len(set(ids)),"Repeated generator target ID")
    if truth.get("severity_kind")=="absolute_denominator_error_fraction":
        require(family=="C6" and variant in ("count_offset","window_count_as_participants") and len(ids)==1
                and len(truth["mutations"])==1 and edits["net_directly_affected"]==1,"Denominator error must be one edited summary row")
        m=truth["mutations"][0]
        require(m["table"]=="metric_summary" and int(m["before"]["reported_denominator"])==n
                and abs(int(m["after"]["reported_denominator"])-n)==k,"Absolute denominator error mismatch")
        return dict(severity_kind="absolute_denominator_error_fraction",target_unit="denominator_count_difference",
                    requested_severity=requested,actual_severity=actual,eligible_units=n,affected_target_units=None,absolute_denominator_error=k)
    require(len(ids)==k and k<=n,"Generator target count mismatch")
    unit = {"C1":"participant_record","C2":"participant_record",
            "C3":"derivative_record" if variant=="duplicate_derivative" else "acquisition_record",
            "C4":"pair_row","C5":"held_out_membership",
            "C6":"prediction_membership" if variant=="duplicate_prediction" else "population_membership"}[family]
    return dict(severity_kind="affected_units",target_unit=unit,requested_severity=requested,actual_severity=actual,
                eligible_units=n,affected_target_units=k,absolute_denominator_error=None)


def baseline_map(label,baseline_path,original_path,originals):
    b,orig=read(baseline_path),read(original_path)
    require(b["method"]=="conventional_relational_canonical_v2" and b["mode"]=="formal" and b["git_status"]==""
            and b["frozen_code_commit"]==orig["git_commit"] and b["generation_index_sha256"]==orig["generation_index_sha256"],
            "Enhanced baseline is not matched to frozen formal run: "+label)
    rows={j["experiment_id"]:j for j in b["jobs"]}
    require(len(rows)==len(b["jobs"]) and set(rows)==set(originals),"Enhanced baseline schedule mismatch")
    return rows


def baseline_score(b,old,truth,locations):
    require(b["execution_status"]=="completed" and b["truth_sha256"]==old["truth_sha256"],"Incomplete or mismatched baseline job")
    for k in ("experiment_id","dataset","corruption_family"):
        require(b[k]==truth[k],"Baseline job identity mismatch")
    require(bound(b["truth_path"],b["truth_sha256"])==truth,"Baseline truth mismatch")
    r=bound(b["audit_path"],b["audit_sha256"])
    require(r["method"]=="conventional_relational_canonical_v2" and r["constraint_finding_count"]==len(r["findings"]),"Invalid baseline report")
    targets=set(map(tuple,locations)); alerts=row_units(r["findings"])
    return dict(alerted_rows=len(alerts),target_alert_rows=len(alerts&targets),
                additional_alert_rows=len(alerts-targets),alert_configuration=bool(r["findings"]),audit_sha256=b["audit_sha256"])


def inspect_job(label,bundle,plan,schema,common,spec,old,baseline):
    require(spec["generation_status"]=="completed" and old["execution_status"]=="completed","Original job incomplete")
    for k in ("experiment_id","experiment_group","dataset","corruption_family"):
        require(old[k]==spec[k],"Original job identity mismatch: "+k)
    case=bundle/spec["directory"];truth_path=case/"truth.json"
    require(Path(old["truth_path"]).resolve()==truth_path.resolve() and old["truth_sha256"]==spec["truth_sha256"],"Truth path/digest binding mismatch")
    require(bool(spec["input_hashes"]),"Missing input hashes")
    verify_hashes(case,spec["input_hashes"])
    t=bound(truth_path,spec["truth_sha256"])
    for k in ("experiment_id","experiment_group","dataset","corruption_family"):
        require(t[k]==spec[k],"Truth identity mismatch: "+k)
    require(t["input_hashes"]==spec["input_hashes"],"Truth candidate hash inventory mismatch")
    a=bound(old["audit_path"],old["audit_sha256"])
    by_inv=report_counts(a); scores=evaluate_configuration(t,a)
    e=replay(pristine_for(label,case,schema,spec,common),t["mutations"],candidate_for(label,case,schema))
    sev=severity_metadata(label,t,e)
    targets=set(map(tuple,e["candidate_coordinates"]))
    confirmed=row_units([f for f in a["findings"] if f["status"]=="confirmed_violation"])
    unknown=row_units([f for f in a["findings"] if f["status"]=="unverifiable"])
    result=dict(dataset=t["dataset"],family=t["corruption_family"],variant=t.get("variant") or ("clean" if t["clean_control"] else t["corruption_family"]),
        condition=t.get("evidence_condition","standard"),dataset_version=t.get("dataset_version"),seed=t["seed"],
        **sev, direct_edits=e, expected_positive=scores["expected_configuration_fault"],any_confirmed=scores["detected_configuration_fault"],
        target_detected=scores["record_localization"]["tp"]>0,clean_control=scores["clean_control"],
        localization={k:scores[k] for k in ("record_localization","rule_localization","confirmed_finding_sets","invariant_classification")},
        status_counts={s:scores["status_counts"].get(s,0) for s in STATUSES},
        by_invariant={i:{s:c[s] for s in STATUSES} for i,c in by_inv.items()},
        target_candidate_rows=len(targets),confirmed_target_rows=len(targets&confirmed),unverifiable_target_rows=len(targets&unknown),
        both_confirmed_and_unverifiable_target_rows=len(targets&confirmed&unknown),
        baseline=None,truth_path=str(truth_path),original_audit_path=str(Path(old["audit_path"]).resolve()),truth_sha256=spec["truth_sha256"],audit_sha256=old["audit_sha256"])
    if baseline is not None:
        result["baseline"]=baseline_score(baseline,old,t,e["candidate_coordinates"])
    verify_hashes(case,spec["input_hashes"])
    require(digest(truth_path)==spec["truth_sha256"] and digest(Path(old["audit_path"]))==old["audit_sha256"],"Original artifact changed during recount")
    return result


def span(values):
    vals=[v for v in values if v is not None]
    return dict(defined_configurations=len(vals),minimum=min(vals) if vals else None,maximum=max(vals) if vals else None,sum=sum(vals) if vals else None)


def summarize(rows):
    good=[r for r in rows if r["status"]=="verified"]
    positive=[r for r in good if r["expected_positive"]]
    clean=[r for r in good if r["clean_control"]]
    counts={s:sum(r["status_counts"][s] for r in good) for s in STATUSES}
    applicable=sum(counts.values())-counts["not_applicable"]
    direct={k:sum(r["direct_edits"][k] for r in good) for k in
            ("modified_existing","inserted","deleted","net_directly_affected","distinct_touched","mutation_operations")}
    tables=sorted({t for r in good for t in r["direct_edits"]["by_table"]})
    by_table={t:{k:sum(r["direct_edits"]["by_table"].get(t,{}).get(k,0) for r in good) for k in
        ("modified_existing","inserted","deleted","net_directly_affected","distinct_touched")} for t in tables}
    loc={}
    for name in ("record_localization","rule_localization","confirmed_finding_sets","invariant_classification"):
        z={k:sum(r["localization"][name][k] for r in good) for k in ("tp","fp","fn")}
        loc[name]=dict(**z,precision=ratio(z["tp"],z["tp"]+z["fp"]),recall=ratio(z["tp"],z["tp"]+z["fn"]),
                       exact_configurations=sum(r["localization"][name]["exact_match"] for r in good))
    units=defaultdict(list)
    for row in good:units[(row["severity_kind"],row["target_unit"])].append(row)
    native=[dict(severity_kind=k[0],target_unit=k[1],configurations=len(v),affected_target_units=span([r["affected_target_units"] for r in v]),
        eligible_units=span([r["eligible_units"] for r in v]),absolute_denominator_error=span([r["absolute_denominator_error"] for r in v]),
        actual_severity_min=min((r["actual_severity"] for r in v if r["actual_severity"] is not None),default=None),
        actual_severity_max=max((r["actual_severity"] for r in v if r["actual_severity"] is not None),default=None)) for k,v in sorted(units.items())]
    base=[r for r in good if r["baseline"] is not None]
    return dict(scheduled=len(rows),verified=len(good),failed=len(rows)-len(good),expected_positive_configurations=len(positive),
        any_confirmed_positive_configurations=sum(r["any_confirmed"] for r in positive),
        target_localized_positive_configurations=sum(r["target_detected"] for r in positive),
        clean_configurations=len(clean),clean_false_alarm_configurations=sum(r["any_confirmed"] for r in clean),
        expected_nonpositive_configurations=len(good)-len(positive),nonpositive_with_confirmed=sum(r["any_confirmed"] for r in good if not r["expected_positive"]),
        direct_edits=direct,by_table=by_table,native_severity_units=native,
        target_candidate_rows=sum(r["target_candidate_rows"] for r in good),
        confirmed_target_rows=sum(r["confirmed_target_rows"] for r in good),
        unverifiable_target_rows=sum(r["unverifiable_target_rows"] for r in good),
        both_confirmed_and_unverifiable_target_rows=sum(r["both_confirmed_and_unverifiable_target_rows"] for r in good),
        status_counts=counts,applicable_emitted_findings=applicable,unverifiable_fraction=ratio(counts["unverifiable"],applicable),
        by_invariant={i:{s:sum(r["by_invariant"][i][s] for r in good) for s in STATUSES} for i in ("I1","I2","I3","I4","I5","I6")},
        localization=loc,enhanced_baseline=dict(evaluated_configurations=len(base),target_candidate_rows=sum(r["target_candidate_rows"] for r in base),
          target_alert_rows=sum(r["baseline"]["target_alert_rows"] for r in base),target_alert_configurations=sum(r["baseline"]["target_alert_rows"]>0 for r in base),
          clean_alert_configurations=sum(r["clean_control"] and r["baseline"]["alert_configuration"] for r in base)) if base else None)


def grouped(jobs,fields):
    groups=defaultdict(list)
    for row in jobs:groups[tuple(row.get(k) for k in fields)].append(row)
    return [dict(**dict(zip(fields,key)),**summarize(rows)) for key,rows in sorted(groups.items(),key=lambda x:str(x[0]))]


def pairing_strata(index_path):
    r=pairing_recount(index_path)
    require(r["scheduled_jobs"]==20 and r["verified_jobs"]+r["failed_jobs"]==20,"A1 schedule mismatch")
    groups=defaultdict(list)
    for j in r["per_job_conditions"]:
        groups[(j["dataset"],j["corruption_family"],j["requested_severity"],j["condition"],j["level"])].append(j)
    summaries=[]
    for key,rows in sorted(groups.items()):
        counts={which:{s:sum(j["correct_incorrect"][which]["status_counts"][s] for j in rows) for s in STATUSES} for which in ("correct","incorrect")}
        affected=sum(j["actual_affected_pairs"] for j in rows); n=sum(j["eligible_pairs"] for j in rows)
        require(sum(counts["incorrect"].values())==affected and sum(counts["correct"].values())+affected==n,"A1 severity/assessment mismatch")
        summaries.append(dict(dataset=key[0],family=key[1],requested_severity=key[2],condition=key[3],evidence_level=key[4],
            configurations=len(rows),eligible_pair_occurrences=n,actual_affected_pair_occurrences=affected,
            actual_corruption_fraction=ratio(affected,n),correct_status_counts=counts["correct"],incorrect_status_counts=counts["incorrect"],
            decided_fraction=ratio(sum(c["confirmed_violation"]+c["valid_relationship"] for c in counts.values()),n-sum(c["not_applicable"] for c in counts.values()))))
    return dict(**r,by_severity_and_evidence=summaries)


def metric_strata(index_path, original):
    """Match both saved I6 ablation arms to the original directly affected rows."""
    index=read(index_path)
    require(index["mode"]=="formal" and index["experiment"]=="A3_I6_independent_reference"
            and index["frozen_commit"]==FREEZE and index["git_status"]=="","Unexpected A3 experiment")
    expected={(j["benchmark"],j["experiment_id"]):j for j in original
              if j["benchmark"] in ("E2","E5") or (j["benchmark"]=="E3B" and j["family"]=="C6")}
    jobs={(j["benchmark"],j["experiment_id"]):j for j in index["jobs"]}
    require(len(expected)==173 and len(jobs)==len(index["jobs"]) and jobs.keys()==expected.keys(),"Unmatched A3 scheduled configurations")
    for binding in index["input_indexes"]:
        for field in ("generation_index","original_jobs_index"):
            require(digest(Path(binding[field+"_path"]))==binding[field+"_sha256"],"A3 original index mismatch")
    summary_path=index_path.parent/"summary.json"
    summary=read(summary_path)
    require(summary["jobs_index_sha256"]==digest(index_path),"A3 summary/index binding mismatch")
    require({k:summary[k] for k in ("overall","groups","e3b_strata")}==a3_summarize(index["jobs"]),"A3 summary recount mismatch")
    groups=defaultdict(list);errors=[]; verified=0
    for key,j in jobs.items():
        parent=expected[key]
        group=(parent["benchmark"],parent["dataset"],parent["family"],parent.get("variant"),parent.get("requested_severity"),parent.get("severity_kind"),parent.get("target_unit"))
        entry=dict(j)
        try:
            require(j["status"]=="verified" and parent["status"]=="verified","A3 or parent not verified")
            require(j["dataset"]==parent["dataset"] and j["corruption_family"]==parent["family"],"A3 grouping mismatch")
            dest=index_path.parent/"audits"/j["benchmark"]/j["experiment_id"]
            require(Path(j["output_directory"]).resolve()==dest.resolve(),"A3 output path mismatch")
            verify_hashes(dest,j["output_artifact_hashes"])
            result=read(dest/"comparison.json")
            require(result==j["result"] and result["truth_sha256"]==parent["truth_sha256"]
                    and result["original_audit_sha256"]==parent["audit_sha256"],"A3 comparison/original binding mismatch")
            truth=bound(parent["truth_path"],parent["truth_sha256"])
            a=read(dest/"full_reference.json");b=read(dest/"reference_withheld.json")
            require(evaluate_configuration(project_truth(truth),a)==result["full_reference"] and
                    evaluate_configuration(project_truth(truth,withheld=True),b)==result["reference_withheld"] and
                    transitions(a,b)==result["transitions"],"A3 raw arm scores disagree with saved comparison")
            verified+=1
        except Exception as exc:
            entry.update(status="failed",reason=f"{type(exc).__name__}: {exc}")
            errors.append(dict(benchmark=key[0],experiment_id=key[1],reason=entry["reason"]))
        groups[group].append((entry,parent))
    rows=[]
    for key,pairs in sorted(groups.items(),key=lambda x:str(x[0])):
        valid=[parent for j,parent in pairs if j["status"]=="verified"]
        rows.append(dict(benchmark=key[0],dataset=key[1],family=key[2],variant=key[3],requested_severity=key[4],
            severity_kind=key[5],target_unit=key[6],directly_affected_record_occurrences=sum(r["direct_edits"]["net_directly_affected"] for r in valid),
            affected_target_units=span([r["affected_target_units"] for r in valid]),absolute_denominator_error=span([r["absolute_denominator_error"] for r in valid]),
            **a3_summarize([j for j,_ in pairs])["overall"]))
    return dict(index_sha256=digest(index_path),scheduled=len(jobs),verified=verified,failed=len(errors),errors=errors,by_severity=rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",action="append",nargs=3,required=True,metavar=("BENCHMARK","BUNDLE","JOBS_INDEX"))
    p.add_argument("--baseline",action="append",nargs=2,required=True,metavar=("BENCHMARK","BASELINE_INDEX"))
    p.add_argument("--pairing-index",type=Path,required=True);p.add_argument("--metric-ablation-index",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    args=p.parse_args()
    require({x[0] for x in args.input}==LABELS and len(args.input)==4,"Supply each formal benchmark once")
    require({x[0] for x in args.baseline}==BASE_LABELS and len(args.baseline)==3,"Supply each matched enhanced baseline once")
    out=args.output.resolve()
    inputs=[Path(v).resolve() for x in args.input for v in (x[1],str(Path(x[2]).parent))]
    inputs.extend(Path(x[1]).resolve().parent for x in args.baseline);inputs.append(args.pairing_index.resolve().parent);inputs.append(args.metric_ablation_index.resolve().parent)
    require(not out.exists() and all(r!=out and r not in out.parents for r in inputs),"Choose a new output outside original artifacts")
    commit,status=git_info();source_guard(commit,status,FREEZE);started=time.perf_counter()
    base_paths={label:Path(path).resolve() for label,path in args.baseline}
    jobs=[];bindings=[]
    for label,b,i in args.input:
        bundle,index=Path(b).resolve(),Path(i).resolve()
        plan,old,meta=original_indexes(label,bundle,index,"formal")
        bindings.append(meta);schema=load_schema(bundle/"config/schema.json")
        common=inputs_for(label,bundle,plan,schema)
        baselines=baseline_map(label,base_paths[label],index,old) if label in BASE_LABELS else None
        if baselines is not None:meta.update(baseline_index_path=str(base_paths[label]),baseline_index_sha256=digest(base_paths[label]))
        for spec in plan["jobs"]:
            eid=spec["experiment_id"]
            r=dict(benchmark=label,experiment_id=eid,dataset=spec["dataset"],family=spec["corruption_family"],
                   variant=spec.get("variant",spec.get("requested_variant")),condition=spec.get("condition","standard"),
                   requested_severity=spec.get("requested_severity"),status="failed")
            try:
                r.update(inspect_job(label,bundle,plan,schema,common,spec,old[eid],baselines[eid] if baselines is not None else None),status="verified")
            except Exception as exc:r["reason"]=f"{type(exc).__name__}: {exc}"
            jobs.append(r)
        inputs_for(label,bundle,plan,schema)
        for name in ("generation_index","original_jobs_index","baseline_index"):
            if name+"_path" in meta:require(digest(Path(meta[name+"_path"]))==meta[name+"_sha256"],"Index changed during recount")
        print(label,Counter(r["status"] for r in jobs if r["benchmark"]==label),flush=True)
    a1=pairing_strata(args.pairing_index.resolve())
    require(digest(args.pairing_index)==a1["original_execution_index_sha256"],"Pairing index changed during recount")
    a3=metric_strata(args.metric_ablation_index.resolve(),jobs)
    overall=grouped(jobs,["benchmark"])
    report=dict(frozen_commit=FREEZE,git_commit=commit,scheduled=len(jobs),verified=sum(j["status"]=="verified" for j in jobs),
        failed=sum(j["status"]!="verified" for j in jobs),benchmark_totals=overall,
        by_dataset_family=grouped(jobs,["benchmark","dataset","family","condition"]),
        by_severity=grouped(jobs,["benchmark","dataset","family","condition","variant","requested_severity","severity_kind","target_unit"]),
        jobs=jobs,index_bindings=bindings,A1_reviewed_pairing=a1,A3_metric_reference=a3,elapsed_recount_seconds=time.perf_counter()-started,
        interpretation="Counts are row occurrences within repeated configurations, not unique people. Native generator target units, absolute denominator error, directly edited records, emitted finding groups and oracle localization units are distinct. A1 repeated pair assessments are separate. E4/real EEG workflow and A2 retain their separate designs/reports. A3 paired-arm counts are separate from original configurations.")
    write_json(out,report)
    print(json.dumps({k:report[k] for k in ("scheduled","verified","failed","elapsed_recount_seconds")},indent=2))
    return int(report["failed"]!=0 or a1["failed_jobs"]!=0 or a3["failed"]!=0)


if __name__=="__main__":
    raise SystemExit(main())
