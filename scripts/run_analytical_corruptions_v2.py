"""Execute C4-C6 candidate audits; truth is never an auditor input."""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import digest,write_json
from run_clean_controls_v2 import git_info,verify_hashes


def command(bundle,candidate,output,condition):
    cfg=bundle/"config"
    args=[sys.executable,"-m","neurofusion_qa.audit_v2","--manifest-dir",str(candidate),
          "--schema",str(cfg/"schema.json"),"--join-policy",str(cfg/"join_policy.json"),
          "--pairing-policy",str(cfg/"pairing_policy.json"),"--lineage-policy",str(cfg/"lineage_policy.json"),
          "--split-policy",str(cfg/"split_policy.json"),"--metric-policy",str(cfg/"metric_policy.json"),
          "--metric-reference-dir",str(bundle/"metric_reference"),
          "--prediction-membership",str(candidate/"prediction_membership.tsv"),
          "--families","I1","I2","I3","I4","I5","I6","--output",str(output),"--summary-only"]
    if condition!="withheld":args+=["--pairing-evidence",str(cfg/"pairing_evidence.json")]
    if condition=="reviewed":args+=["--pairing-review",str(cfg/"pairing_review.json")]
    return args


def run(bundle,output,timeout,frozen_commit=None):
    bundle,output=bundle.resolve(),output.resolve()
    if output==bundle or bundle in output.parents:raise ValueError("Run directory must be separate")
    plan_path=bundle/"generation_index.json";plan=json.loads(plan_path.read_bytes())
    if plan.get("plan_version")!="1.0" or plan.get("scope")!="E3_C4_C5_C6":
        raise ValueError("Unsupported plan")
    commit,status=git_info()
    if plan["mode"]=="formal" and (not frozen_commit or commit!=frozen_commit or status!=""):
        raise ValueError("Formal execution requires frozen Git commit and clean worktree")
    specs=plan["jobs"]
    if len({j["experiment_id"] for j in specs})!=len(specs):raise ValueError("Duplicate experiment ID")
    output.mkdir(parents=True,exist_ok=False)
    jobs=[]
    for j in specs:
        case=bundle/j["directory"];dest=output/"audits"/j["experiment_id"]
        jobs.append({**{k:j[k] for k in ("experiment_id","experiment_group","dataset","corruption_family","condition")},
                     "truth_path":str(case/"truth.json"),"truth_sha256":j.get("truth_sha256"),
                     "audit_path":str(dest/"audit.json"),"execution_status":"scheduled"})
    index=dict(index_version="1.0",mode=plan["mode"],git_commit=commit,git_status=status,
               generation_index_sha256=digest(plan_path),jobs=jobs,reference_audits={})
    path=output/"jobs_index.json"
    def save():
        temp=path.with_suffix(".tmp");write_json(temp,index);os.replace(temp,path)
    save()
    def execute(candidate,dest,condition):
        dest.mkdir(parents=True);audit=dest/"audit.json"
        args=command(bundle,candidate,audit,condition);write_json(dest/"command.json",args)
        with (dest/"stdout.log").open("wb") as out,(dest/"stderr.log").open("wb") as err:
            proc=subprocess.run(args,stdout=out,stderr=err,timeout=timeout,check=False)
        write_json(dest/"execution.json",{"return_code":proc.returncode})
        if proc.returncode or not audit.is_file():raise RuntimeError(f"Audit exit code {proc.returncode}")
        return digest(audit)
    blocked={}
    for condition in sorted({j["condition"] for j in jobs}):
        dest=output/"reference_audit"/condition
        try:
            verify_hashes(bundle,plan["immutable_hashes"])
            sha=execute(bundle/"pristine",dest,condition)
            verify_hashes(bundle,plan["immutable_hashes"])
            report=json.loads((dest/"audit.json").read_bytes())
            counts={k:report[k] for k in ("confirmed_violation_count","unverifiable_count","finding_count")}
            index["reference_audits"][condition]={"status":"completed","sha256":sha,**counts}
            print("Reference",condition,json.dumps(counts),flush=True)
            if counts["confirmed_violation_count"]:raise ValueError("Unmodified reference has confirmed findings")
        except Exception as exc:
            blocked[condition]=str(exc);index["reference_audits"][condition]={
                **index["reference_audits"].get(condition,{}),"status":"blocked","reason":str(exc)}
        save()
    for i,(spec,j) in enumerate(zip(specs,jobs),1):
        case=bundle/spec["directory"];dest=Path(j["audit_path"]).parent;start=time.perf_counter()
        try:
            if j["condition"] in blocked:raise ValueError("Reference preflight blocked: "+blocked[j["condition"]])
            if spec["generation_status"]!="completed":raise ValueError("Generation failed: "+spec.get("failure_reason",""))
            verify_hashes(bundle,plan["immutable_hashes"]);verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:raise ValueError("Ground truth changed")
            sha=execute(case/"candidate",dest,j["condition"])
            verify_hashes(bundle,plan["immutable_hashes"]);verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:raise ValueError("Ground truth changed")
            j.update(execution_status="completed",audit_sha256=sha)
        except Exception as exc:j.update(execution_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        finally:j["elapsed_seconds"]=time.perf_counter()-start;save()
        print(f"[{i}/{len(jobs)}] {j['experiment_id']}: {j['execution_status']}",flush=True)
    done=sum(j["execution_status"]=="completed" for j in jobs)
    print(json.dumps(dict(scheduled=len(jobs),completed=done,failed=len(jobs)-done,jobs_index=str(path)),indent=2))
    return int(done!=len(jobs))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--bundle",type=Path,required=True);p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--timeout-seconds",type=int,default=180);p.add_argument("--frozen-commit")
    a=p.parse_args()
    if a.timeout_seconds<=0:p.error("Timeout must be positive")
    return run(a.bundle,a.output_root,a.timeout_seconds,a.frozen_commit)


if __name__=="__main__":raise SystemExit(main())
