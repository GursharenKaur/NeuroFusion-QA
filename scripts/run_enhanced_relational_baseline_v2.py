"""Run the canonical-key comparator on unchanged original E2/E3 bundles."""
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


def read(path):
    return json.loads(path.read_bytes())


def command(bundle, candidate, dest, policy_dir, predictions):
    cfg=bundle/"config"
    args=[sys.executable,"-m","neurofusion_qa.relational_baseline_enhanced_v2","--manifest-dir",str(candidate),
          "--schema",str(cfg/"schema.json"),"--join-policy",str(cfg/"join_policy.json"),
          "--pairing-policy",str(policy_dir/"pairing_policy.json"),
          "--split-policy",str(policy_dir/"split_policy.json"),"--metric-policy",str(policy_dir/"metric_policy.json"),
          "--output",str(dest)]
    if predictions is not None:
        args.extend(["--prediction-membership",str(predictions)])
    return args


def verify_frozen_source(frozen_commit):
    """Check original tracked code/policies byte-for-byte, allowing additive files."""
    if subprocess.call(["git", "merge-base", "--is-ancestor", frozen_commit, "HEAD"]):
        raise ValueError("Revision HEAD must descend from the original freeze")
    paths = subprocess.check_output([
        "git", "ls-tree", "-r", "--name-only", frozen_commit, "--",
        "src", "config", "scripts"
    ], text=True).splitlines()
    if not paths:
        raise ValueError("Frozen source inventory is empty")
    subprocess.run(["git", "diff", "--exit-code", frozen_commit, "HEAD", "--", *paths],
                   check=True)


def run(bundle,output,timeout=180,frozen_commit=None):
    bundle,output=bundle.resolve(),output.resolve()
    if output==bundle or bundle in output.parents:
        raise ValueError("Output must be outside the generation bundle")
    path=bundle/"generation_index.json"
    plan=read(path)
    scope=plan.get("scope","E2_clean")
    if plan.get("plan_version")!="1.0" or scope not in ("E2_clean","E3_inventory_C1_C2_C3","E3_C4_C5_C6"):
        raise ValueError("Unsupported generation bundle")
    commit,status=git_info()
    if plan["mode"] == "formal":
        if frozen_commit != "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee" or not commit or status != "":
            raise ValueError("Formal execution requires the original freeze and a clean revision worktree")
        verify_frozen_source(frozen_commit)
    specs=plan["jobs"]
    if len({j["experiment_id"] for j in specs})!=len(specs):
        raise ValueError("Duplicate experiment IDs")
    if scope=="E2_clean" and any(j["corruption_family"]!="clean" for j in specs):
        raise ValueError("Unknown bundle with non-clean E2 jobs")
    def verify_bundle():
        verify_hashes(bundle,plan.get("immutable_hashes",plan.get("config_hashes",{})))
        if scope=="E3_inventory_C1_C2_C3":
            verify_hashes(bundle/"reference",plan["reference_hashes"])
    output.mkdir(parents=True,exist_ok=False)
    jobs=[]
    for spec in specs:
        eid=spec["experiment_id"]
        jobs.append(dict(experiment_id=eid,dataset=spec["dataset"],corruption_family=spec["corruption_family"],
                         condition=spec.get("condition","standard"),execution_status="scheduled",
                         audit_path=str(output/"audits"/eid/"audit.json"),
                         truth_path=str(bundle/spec["directory"]/"truth.json"),truth_sha256=spec.get("truth_sha256")))
    index=dict(index_version="1.0",method="conventional_relational_canonical_v2",scope=scope,mode=plan["mode"],
               git_commit=commit,git_status=status,frozen_code_commit=frozen_commit,generation_index_path=str(path),generation_index_sha256=digest(path),
               jobs=jobs,reference_audit=None)
    ip=output/"jobs_index.json"
    def save():
        tmp=ip.with_suffix(".tmp");write_json(tmp,index);os.replace(tmp,ip)
    save()
    def execute(candidate,dest,policy,predictions):
        dest.mkdir(parents=True)
        args=command(bundle,candidate,dest/"audit.json",policy,predictions)
        write_json(dest/"command.json",args)
        with (dest/"stdout.log").open("wb") as stdout,(dest/"stderr.log").open("wb") as stderr:
            proc=subprocess.run(args,stdout=stdout,stderr=stderr,timeout=timeout,check=False)
        write_json(dest/"execution.json",{"return_code":proc.returncode})
        if proc.returncode or not (dest/"audit.json").is_file():
            raise RuntimeError(f"Baseline exited with {proc.returncode}; see logs")
        return digest(dest/"audit.json")
    blocked=None
    if scope!="E2_clean":
        ref=bundle/("reference" if scope=="E3_inventory_C1_C2_C3" else "pristine")
        dest=output/"reference_audit"
        try:
            verify_bundle()
            sha=execute(ref,dest,bundle/"config",ref/"prediction_membership.tsv" if scope=="E3_C4_C5_C6" else None)
            verify_bundle()
            count=read(dest/"audit.json")["constraint_finding_count"]
            index["reference_audit"]=dict(status="completed",constraint_finding_count=count,audit_sha256=sha,
                                          audit_path=str(dest/"audit.json"))
            print(f"Reference conventional relational findings: {count}",flush=True)
        except Exception as exc:
            blocked=str(exc);index["reference_audit"]=dict(status="failed",reason=blocked)
        save()
    for i,(spec,j) in enumerate(zip(specs,jobs),1):
        case=bundle/spec["directory"]
        start=time.perf_counter()
        try:
            if blocked:
                raise RuntimeError("Reference execution failed: "+blocked)
            if spec["generation_status"]!="completed":
                raise RuntimeError("Generation failed: "+spec.get("failure_reason",""))
            verify_bundle()
            verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Truth artifact digest mismatch")
            policy=case/"audit_inputs" if scope=="E2_clean" else bundle/"config"
            pred=(policy/"prediction_membership.tsv" if scope=="E2_clean" else
                  case/"candidate"/"prediction_membership.tsv" if scope=="E3_C4_C5_C6" else None)
            sha=execute(case/"candidate",Path(j["audit_path"]).parent,policy,pred)
            verify_bundle()
            verify_hashes(case,spec["input_hashes"])
            if digest(case/"truth.json")!=spec["truth_sha256"]:
                raise ValueError("Truth artifact changed")
            j.update(execution_status="completed",audit_sha256=sha)
        except Exception as exc:
            j.update(execution_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        j["elapsed_seconds"]=time.perf_counter()-start
        save()
        print(f"[{i}/{len(jobs)}] {j['experiment_id']}: {j['execution_status']}",flush=True)
    done=sum(j["execution_status"]=="completed" for j in jobs)
    print(json.dumps(dict(scheduled=len(jobs),completed=done,failed=len(jobs)-done,jobs_index=str(ip)),indent=2))
    return int(done!=len(jobs))


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--bundle",required=True,type=Path);p.add_argument("--output-root",required=True,type=Path)
    p.add_argument("--timeout-seconds",default=180,type=int);p.add_argument("--frozen-commit")
    a=p.parse_args()
    if a.timeout_seconds<=0:
        p.error("Timeout must be positive")
    return run(a.bundle,a.output_root,a.timeout_seconds,a.frozen_commit)


if __name__=="__main__":raise SystemExit(main())
