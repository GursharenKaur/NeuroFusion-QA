"""Execute generated inventory E3 jobs and retain all artifacts, including failures."""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import digest, write_json
from run_clean_controls_v2 import git_info, verify_hashes


def audit_command(bundle, candidate, output):
    config=bundle/"config"
    return [sys.executable,"-m","neurofusion_qa.audit_v2","--manifest-dir",str(candidate),
            "--schema",str(config/"schema.json"),"--join-policy",str(config/"join_policy.json"),
            "--pairing-policy",str(config/"pairing_policy.json"),"--pairing-evidence",str(config/"pairing_evidence.json"),
            "--lineage-policy",str(config/"lineage_policy.json"),"--split-policy",str(config/"split_policy.json"),
            "--metric-policy",str(config/"metric_policy.json"),"--families","I1","I2","I3","I4","I5","I6",
            "--output",str(output),"--summary-only"]


def run(bundle,output,timeout,frozen_commit=None):
    bundle,output=bundle.resolve(),output.resolve()
    if bundle==output or bundle in output.parents:
        raise ValueError("Run output must be separate from generated bundle")
    plan_path=bundle/"generation_index.json"
    plan=json.loads(plan_path.read_bytes())
    if plan.get("plan_version")!="1.0" or plan.get("scope")!="E3_inventory_C1_C2_C3":
        raise ValueError("Unsupported generation plan")
    commit,status=git_info()
    if plan["mode"]=="formal" and (not frozen_commit or commit!=frozen_commit or status!=""):
        raise ValueError("Formal execution requires exact frozen commit and clean Git worktree")
    specs=plan["jobs"]
    if len({j["experiment_id"] for j in specs})!=len(specs):
        raise ValueError("Duplicate scheduled IDs")
    output.mkdir(parents=True,exist_ok=False)
    base=output/"reference_audit"
    base.mkdir()
    jobs=[]
    for spec in specs:
        eid=spec["experiment_id"]
        case=bundle/spec["directory"]
        jobs.append({**{k:spec[k] for k in ("experiment_id","experiment_group","dataset","corruption_family")},
                     "truth_path":str(case/"truth.json"),"truth_sha256":spec.get("truth_sha256"),
                     "audit_path":str(output/"audits"/eid/"audit.json"),"execution_status":"scheduled"})
    index={"index_version":"1.0","mode":plan["mode"],"git_commit":commit,"git_status":status,
           "generation_index_sha256":digest(plan_path),"jobs":jobs}
    path=output/"jobs_index.json"
    def save():
        temp=path.with_suffix(".tmp")
        write_json(temp,index)
        os.replace(temp,path)
    save()

    def execute(candidate,result):
        audit=result/"audit.json"
        cmd=audit_command(bundle,candidate,audit)
        write_json(result/"command.json",cmd)
        with (result/"stdout.log").open("wb") as out,(result/"stderr.log").open("wb") as err:
            completed=subprocess.run(cmd,stdout=out,stderr=err,timeout=timeout,check=False)
        if completed.returncode or not audit.is_file():
            raise RuntimeError(f"Audit exit code {completed.returncode}; see logs")
        return digest(audit)

    # Baseline is an observed contextual preflight, not the truth source.
    try:
        verify_hashes(bundle,plan["config_hashes"])
        verify_hashes(bundle/"reference",plan["reference_hashes"])
        sha=execute(bundle/"reference",base)
        verify_hashes(bundle/"reference",plan["reference_hashes"])
        verify_hashes(bundle,plan["config_hashes"])
        report=json.loads((base/"audit.json").read_bytes())
        counts=dict(confirmed_violation_count=report["confirmed_violation_count"],
                    unverifiable_count=report["unverifiable_count"],finding_count=report["finding_count"])
        index["reference_audit"]={"status":"completed","sha256":sha,**counts}
        print("Unmodified reference audit:",json.dumps(counts),flush=True)
        if counts["confirmed_violation_count"]:
            raise ValueError("Reference has confirmed findings; independent review required before attribution")
    except Exception as exc:
        index["reference_audit"]={**index.get("reference_audit",{}),"status":"blocked","reason":str(exc)}
        for j in jobs:
            j.update(execution_status="failed",failure_reason=f"Reference preflight blocked: {exc}")
        save()
        print("Reference preflight blocked; scheduled jobs preserved.")
        return 1
    save()
    for i,(spec,j) in enumerate(zip(specs,jobs),1):
        result=Path(j["audit_path"]).parent
        result.mkdir(parents=True)
        case=bundle/spec["directory"]
        start=time.perf_counter()
        try:
            if spec["generation_status"]!="completed":
                raise ValueError("Generation failed: "+spec.get("failure_reason",""))
            verify_hashes(bundle,plan["config_hashes"])
            verify_hashes(bundle/"reference",plan["reference_hashes"])
            verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Hidden truth changed after generation")
            sha=execute(case/"candidate",result)
            verify_hashes(case,spec["input_hashes"])
            verify_hashes(bundle,plan["config_hashes"])
            verify_hashes(bundle/"reference",plan["reference_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Hidden truth changed during execution")
            j.update(execution_status="completed",audit_sha256=sha)
        except Exception as exc:
            j.update(execution_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        finally:
            j["elapsed_seconds"]=time.perf_counter()-start
            save()
        print(f"[{i}/{len(jobs)}] {j['experiment_id']}: {j['execution_status']}",flush=True)
    done=sum(j["execution_status"]=="completed" for j in jobs)
    print(json.dumps({"scheduled":len(jobs),"completed":done,"failed":len(jobs)-done,"jobs_index":str(path)},indent=2))
    return int(done!=len(jobs))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--bundle",type=Path,required=True)
    p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--timeout-seconds",type=int,default=180)
    p.add_argument("--frozen-commit")
    a=p.parse_args()
    if a.timeout_seconds<=0:
        p.error("Timeout must be positive")
    return run(a.bundle,a.output_root,a.timeout_seconds,a.frozen_commit)


if __name__=="__main__":
    raise SystemExit(main())
