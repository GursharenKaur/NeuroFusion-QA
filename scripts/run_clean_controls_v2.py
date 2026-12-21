"""Execute isolated E2 jobs. Hidden truth is never passed to the auditor."""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from neurofusion_qa.clean_controls_v2 import digest, write_json


def git_info():
    try:
        rev=subprocess.check_output(["git","rev-parse","HEAD"],text=True,stderr=subprocess.DEVNULL).strip()
        status=subprocess.check_output(["git","status","--porcelain"],text=True).strip()
        return rev,status
    except (OSError, subprocess.CalledProcessError):
        return None,None


def verify_hashes(root, hashes):
    for rel, sha in hashes.items():
        path=root/rel
        if not path.is_file() or digest(path)!=sha:
            raise ValueError(f"Missing or modified input artifact: {rel}")


def command(bundle, case, audit_path):
    inputs=case/"audit_inputs"
    return [sys.executable,"-m","neurofusion_qa.audit_v2",
            "--manifest-dir",str(case/"candidate"),"--schema",str(bundle/"config/schema.json"),
            "--join-policy",str(bundle/"config/join_policy.json"),
            "--lineage-policy",str(bundle/"config/lineage_policy.json"),
            "--pairing-policy",str(inputs/"pairing_policy.json"),
            "--pairing-evidence",str(inputs/"pairing_evidence.json"),
            "--pairing-review",str(inputs/"pairing_review.json"),
            "--split-policy",str(inputs/"split_policy.json"),
            "--metric-policy",str(inputs/"metric_policy.json"),
            "--metric-reference-dir",str(case/"reference"),
            "--prediction-membership",str(inputs/"prediction_membership.tsv"),
            "--families","I1","I2","I3","I4","I5","I6",
            "--output",str(audit_path),"--summary-only"]


def run(bundle, output, *, timeout=180, frozen_commit=None):
    bundle, output=Path(bundle).resolve(),Path(output).resolve()
    plan_path=bundle/"generation_index.json"
    plan=json.loads(plan_path.read_bytes())
    if plan.get("plan_version")!="1.0" or plan.get("mode") not in ("development","formal"):
        raise ValueError("Unsupported E2 generation plan")
    if output==bundle or bundle in output.parents:
        raise ValueError("Execution output must be separate from the generated input bundle")
    specs=plan["jobs"]
    ids=[j["experiment_id"] for j in specs]
    if not ids or len(ids)!=len(set(ids)):
        raise ValueError("Empty or duplicate execution IDs")
    commit,status=git_info()
    if plan["mode"]=="formal" and (not frozen_commit or commit!=frozen_commit or status!= ""):
        raise ValueError("Formal execution requires exact frozen commit and clean Git worktree")
    output.mkdir(parents=True,exist_ok=False)
    jobs=[]
    for spec in specs:
        eid=spec["experiment_id"]
        case=bundle/spec["directory"]
        result=output/"audits"/eid
        jobs.append({**{k:spec[k] for k in ("experiment_id","experiment_group","dataset","corruption_family")},
                     "truth_path":str(case/"truth.json"),"truth_sha256":spec.get("truth_sha256"),
                     "audit_path":str(result/"audit.json"),"execution_status":"scheduled"})
    index={"index_version":"1.0","mode":plan["mode"],"git_commit":commit,"git_status":status,
           "generation_index_sha256":digest(plan_path),"jobs":jobs}
    path=output/"jobs_index.json"
    def save():
        temp=path.with_suffix(".tmp")
        write_json(temp,index)
        os.replace(temp,path)
    save()
    for i,(spec,job) in enumerate(zip(specs,jobs),1):
        case=bundle/spec["directory"]
        result=Path(job["audit_path"]).parent
        result.mkdir(parents=True)
        audit_path=Path(job["audit_path"])
        start=time.perf_counter()
        try:
            if spec["generation_status"]!="completed":
                raise ValueError("Generation not completed: "+spec.get("failure_reason",""))
            verify_hashes(bundle,plan["config_hashes"])
            verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Hidden truth bytes changed after generation")
            cmd=command(bundle,case,audit_path)
            write_json(result/"command.json",cmd)
            with (result/"stdout.log").open("wb") as out,(result/"stderr.log").open("wb") as err:
                # The child only receives candidate/policy/evidence/prediction paths.
                completed=subprocess.run(cmd,stdout=out,stderr=err,timeout=timeout,check=False)
            job["return_code"]=completed.returncode
            verify_hashes(bundle,plan["config_hashes"])
            verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Hidden truth changed during execution")
            if completed.returncode or not audit_path.is_file():
                raise RuntimeError(f"Audit exit code {completed.returncode}; inspect logs")
            job.update(execution_status="completed",audit_sha256=digest(audit_path))
        except Exception as exc:
            job.update(execution_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        finally:
            job["elapsed_seconds"]=time.perf_counter()-start
            save()
        print(f"[{i}/{len(jobs)}] {job['experiment_id']}: {job['execution_status']}",flush=True)
    result={"scheduled":len(jobs),"completed":sum(j["execution_status"]=="completed" for j in jobs),
            "failed":sum(j["execution_status"]!="completed" for j in jobs),"jobs_index":str(path)}
    print(json.dumps(result,indent=2))
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--timeout-seconds",type=int,default=180)
    parser.add_argument("--frozen-commit")
    a=parser.parse_args()
    if a.timeout_seconds<=0:
        parser.error("Timeout must be positive")
    result=run(a.bundle,a.output_root,timeout=a.timeout_seconds,frozen_commit=a.frozen_commit)
    return int(result["failed"]>0)


if __name__=="__main__":
    raise SystemExit(main())
