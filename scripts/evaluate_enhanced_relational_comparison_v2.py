"""Compare matched baseline and proposed audits at the mutation-row level.

A target row is a changed or inserted row in generator truth, not the set of
all affected rows. Additional alerts are retained; do not call them false positives.
"""
from __future__ import annotations
import argparse
import json
from collections import Counter,defaultdict
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import digest,write_json


def read(path):
    return json.loads(Path(path).read_bytes())


def bound(path,sha):
    if not sha or digest(Path(path))!=sha:
        raise ValueError("Artifact digest mismatch: "+str(path))
    return read(path)


def job_map(index):
    result={j["experiment_id"]:j for j in index["jobs"]}
    if len(result)!=len(index["jobs"]):
        raise ValueError("Duplicate job IDs")
    return result


def row_units(findings):
    units=set()
    for f in findings:
        for i in f["row_indices"]:
            if not isinstance(i,int) or i<0:
                raise ValueError("Invalid localized row index")
            units.add((f["table"],i))
    return units


def evaluate(pairs):
    records=[];seen=set();reference=[];modes=set()
    for baseline_path,ig_path in pairs:
        baseline,ig=read(baseline_path),read(ig_path)
        if baseline.get("method")!="conventional_relational_canonical_v2":
            raise ValueError("Not a baseline index")
        if baseline["mode"]!=ig["mode"] or baseline["generation_index_sha256"]!=ig["generation_index_sha256"]:
            raise ValueError("Not matched generation bundles")
        if baseline["mode"]=="formal" and (baseline.get("frozen_code_commit")!=ig["git_commit"] or baseline.get("git_status")!=""):
            raise ValueError("Enhanced comparison requires the original frozen audit commit and clean revision")
        modes.add(baseline["mode"])
        if len(modes)>1:
            raise ValueError("Do not pool development and formal configurations")
        bm,im=job_map(baseline),job_map(ig)
        if set(bm)!=set(im):
            raise ValueError("Baseline and proposed scheduled populations differ")
        reference.append(dict(scope=baseline["scope"],mode=baseline["mode"],baseline_reference=baseline["reference_audit"],
                              baseline_commit=baseline["git_commit"],proposed_commit=ig["git_commit"]))
        for eid,b in bm.items():
            if eid in seen:
                raise ValueError("Duplicate ID across comparison bundles")
            seen.add(eid)
            a=im[eid]
            r=dict(experiment_id=eid,dataset=b["dataset"],family=b["corruption_family"],
                   condition=b["condition"],mode=baseline["mode"],baseline_status=b["execution_status"],
                   proposed_status=a["execution_status"],status="failed")
            try:
                if b["truth_sha256"]!=a["truth_sha256"]:
                    raise ValueError("Ground truth indexes disagree")
                truth=bound(b["truth_path"],b["truth_sha256"])
                if truth["experiment_id"]!=eid or truth["dataset"]!=b["dataset"] or truth["corruption_family"]!=b["corruption_family"]:
                    raise ValueError("Truth identity mismatch")
                expected=truth["expected_findings"]
                r["clean_control"]=truth["clean_control"]
                r["expected_confirmed_positive"]=any(x["status"]=="confirmed_violation" for x in expected)
                r["evidence_withheld"] = truth.get("evidence_condition")=="withheld"
                targets={(x["table"],x["row_index"]) for x in truth.get("mutations",[])}
                r["mutated_rows"]=len(targets)
                r["requested_severity"]=truth.get("requested_severity")
                r["dataset_version"]=truth.get("dataset_version")
                r["actual_affected_count"]=truth.get("actual_affected_count")
                r["eligible_count"]=truth.get("eligible_count")
                r["actual_severity"]=truth.get("actual_severity")
                r["severity_kind"]=truth.get("severity_kind")
                r["truth_sha256"]=b["truth_sha256"]
                if b["execution_status"]!="completed" or a["execution_status"]!="completed":
                    raise ValueError("One or both methods did not complete")
                br=bound(b["audit_path"],b["audit_sha256"]); ar=bound(a["audit_path"],a["audit_sha256"])
                if br["method"]!="conventional_relational_canonical_v2" or br["constraint_finding_count"]!=len(br["findings"]):
                    raise ValueError("Invalid baseline report")
                cf=[f for f in ar["findings"] if f["status"]=="confirmed_violation"]
                uf=[f for f in ar["findings"] if f["status"]=="unverifiable"]
                if ar["confirmed_violation_count"]!=len(cf) or ar["unverifiable_count"]!=len(uf):
                    raise ValueError("Invalid proposed report counts")
                bu,cu,uu=row_units(br["findings"]),row_units(cf),row_units(uf)
                r.update(status="valid", baseline_findings=len(br["findings"]),proposed_confirmed_findings=len(cf),
                         proposed_unverifiable_findings=len(uf),baseline_target_rows=len(targets&bu),
                         proposed_confirmed_target_rows=len(targets&cu),proposed_unverifiable_target_rows=len(targets&uu),
                         baseline_additional_alert_rows=len(bu-targets),proposed_additional_confirmed_rows=len(cu-targets),
                         baseline_rules=dict(Counter(f["rule_id"] for f in br["findings"])),
                         baseline_checks=br["checks"])
            except Exception as exc:
                r["reason"]=f"{type(exc).__name__}: {exc}"
            records.append(r)
    def summarise(rows):
        valid=[r for r in rows if r["status"]=="valid"]
        clean=[r for r in valid if r["clean_control"]]
        faulty=[r for r in valid if not r["clean_control"] and not r["evidence_withheld"]]
        withheld=[r for r in valid if r["evidence_withheld"]]
        def scores(group):
            n=sum(r["mutated_rows"] for r in group)
            bh=sum(r["baseline_target_rows"] for r in group)
            ch=sum(r["proposed_confirmed_target_rows"] for r in group)
            uh=sum(r["proposed_unverifiable_target_rows"] for r in group)
            return dict(configurations=len(group),mutated_rows=n,
                        baseline_jobs_with_target_alert=sum(r["baseline_target_rows"]>0 for r in group),
                        proposed_jobs_with_confirmed_target_alert=sum(r["proposed_confirmed_target_rows"]>0 for r in group),
                        baseline_mutated_row_alerts=bh,proposed_confirmed_mutated_rows=ch,proposed_unverifiable_mutated_rows=uh,
                        baseline_mutated_row_alert_coverage=bh/n if n else None,
                        proposed_confirmed_mutated_row_coverage=ch/n if n else None,
                        proposed_unverifiable_mutated_row_coverage=uh/n if n else None)
        bfa=sum(r["baseline_findings"]>0 for r in clean)
        pfa=sum(r["proposed_confirmed_findings"]>0 for r in clean)
        return dict(scheduled=len(rows),matched_valid=len(valid),failed=len(rows)-len(valid),
                    baseline_execution_failures=sum(r["baseline_status"]!="completed" for r in rows),
                    proposed_execution_failures=sum(r["proposed_status"]!="completed" for r in rows),
                    clean_controls=len(clean),baseline_clean_false_alarms=bfa,
                    proposed_clean_false_alarms=pfa,
                    baseline_clean_false_alarm_rate=bfa/len(clean) if clean else None,
                    proposed_clean_false_alarm_rate=pfa/len(clean) if clean else None,
                    injected_faults=scores(faulty),evidence_withheld=scores(withheld))
    by_group=defaultdict(list); by_severity=defaultdict(list)
    for r in records:
        by_group[(r["mode"],r["dataset"],r["family"],r["condition"])].append(r)
        by_severity[(r["mode"],r["dataset"],r["family"],r["condition"],r.get("requested_severity"))].append(r)
    return dict(overall=summarise(records),groups=[dict(mode=k[0],dataset=k[1],family=k[2],condition=k[3],**summarise(v)) for k,v in sorted(by_group.items())],
                by_severity=[dict(mode=k[0],dataset=k[1],family=k[2],condition=k[3],requested_severity=k[4],**summarise(v))
                             for k,v in sorted(by_severity.items(), key=lambda kv: str(kv[0]))],
                reference_audits=reference,jobs=records,method="conventional_relational_canonical_v2",
                interpretation="Target-mutated-row alert coverage is not full localisation precision/recall. Candidate relational inconsistency is not independently confirmed biological mismatch. Non-target alerts are not automatically false positives.")


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--pair",nargs=2,action="append",required=True,type=Path,metavar=("BASELINE_INDEX","IDENTITYGUARD_INDEX"))
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    if a.output.exists():
        raise FileExistsError("Use a new output file")
    result=evaluate(a.pair)
    write_json(a.output,result)
    print(json.dumps({"overall":result["overall"],"groups":result["groups"]},indent=2))
    return int(result["overall"]["failed"]>0)


if __name__=="__main__":raise SystemExit(main())
