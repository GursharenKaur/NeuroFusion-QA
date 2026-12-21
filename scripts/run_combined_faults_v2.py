"""Run E5 with frozen auditor/evaluator and a separately committed harness."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import neurofusion_qa.audit_v2
from neurofusion_qa.clean_controls_v2 import digest, write_json
from generate_combined_faults_v2 import FREEZE
from run_clean_controls_v2 import git_info, run

PROTECTED = ["src", "config", "scripts/run_clean_controls_v2.py", "scripts/evaluate_v2_benchmark.py"]
CONFIG_MAP = {"schema.json":"manifest_schema_v2.json","protocol.json":"benchmark_protocol_v2.json",
              "join_policy.json":"join_policy_v2.json","lineage_policy.json":"lineage_policy_v2.json"}


def verify_freeze(harness_commit):
    commit,status=git_info()
    if commit!=harness_commit or status!="":
        raise ValueError("Formal E5 requires a clean, explicitly committed harness")
    tag=subprocess.check_output(["git","rev-list","-n","1","identityguard-v2-evaluation-freeze-20261221"],text=True).strip()
    if tag!=FREEZE:
        raise ValueError("Original evaluation freeze tag does not match expected commit")
    subprocess.run(["git","diff","--exit-code",FREEZE,commit,"--",*PROTECTED],check=True)
    root=Path(subprocess.check_output(["git","rev-parse","--show-toplevel"],text=True).strip()).resolve()
    if Path(neurofusion_qa.audit_v2.__file__).resolve()!=root/"src/neurofusion_qa/audit_v2.py":
        raise ValueError("Imported auditor is not from the verified repository")
    return commit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle",type=Path,required=True)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--timeout-seconds",type=int,default=180)
    parser.add_argument("--frozen-commit",help="E5 harness commit (not replacement auditor freeze)")
    args=parser.parse_args()
    if args.timeout_seconds<=0:
        parser.error("Timeout must be positive")
    plan_path=args.bundle/"generation_index.json"
    plan=json.loads(plan_path.read_bytes())
    if plan.get("experiment")!="E5" or plan.get("auditor_freeze")!=FREEZE:
        raise ValueError("Not an E5 bundle bound to the original auditor")
    if plan["mode"]=="formal":
        verify_freeze(args.frozen_commit)
        for name,original in CONFIG_MAP.items():
            if digest(args.bundle/"config"/name)!=digest(Path("config")/original):
                raise ValueError("Bundle configuration differs from frozen configuration")
    result=run(args.bundle,args.output_root,timeout=args.timeout_seconds,frozen_commit=args.frozen_commit)
    write_json(args.output_root/"e5_provenance.json",dict(auditor_freeze=FREEZE,
                 harness_commit=git_info()[0],generation_index_sha256=digest(plan_path),
                 jobs_index_sha256=digest(args.output_root/"jobs_index.json"),
                 mode=plan["mode"],protected_paths=PROTECTED,
                 freeze_verified=plan["mode"]=="formal"))
    return int(result["failed"]>0)


if __name__=="__main__":
    raise SystemExit(main())
