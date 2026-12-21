"""Execute external tool smoke tests; preserve output and return codes verbatim.

Never infer a scientific detection from a process exit code or a grouping change.
"""
from __future__ import annotations
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from create_external_bids_probe_v2 import snapshot,write_json


def execute(args,dest,timeout):
    dest.mkdir(parents=True,exist_ok=False)
    write_json(dest/"command.json",args)
    started=time.perf_counter()
    row=dict(status="execution_error",return_code=None)
    try:
        with (dest/"stdout.log").open("wb") as out,(dest/"stderr.log").open("wb") as err:
            result=subprocess.run(args,stdout=out,stderr=err,timeout=timeout,check=False)
        row.update(status="command_returned",return_code=result.returncode)
    except Exception as exc:
        row["error"]=f"{type(exc).__name__}: {exc}"
    row["elapsed_seconds"]=time.perf_counter()-started
    row["output_files"]=sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    write_json(dest/"execution.json",row)
    return row


def run(bundle,output,validator,cubids,timeout):
    bundle,output=bundle.resolve(),output.resolve()
    if output==bundle or bundle in output.parents:
        raise ValueError("Run output must be separate from source")
    plan=json.loads((bundle/"probe_index.json").read_bytes())
    if plan.get("scope")!="external_tool_smoke_only" or plan.get("synthetic") is not True:
        raise ValueError("Only the synthetic smoke bundle is supported")
    output.mkdir(parents=True,exist_ok=False)
    index=dict(scope="external_tool_smoke_only",validator_executable=validator,cubids_executable=cubids,executions=[])
    ip=output/"execution_index.json"
    def save():
        tmp=ip.with_suffix(".tmp");write_json(tmp,index);os.replace(tmp,ip)
    def version(exe,name):
        return execute([exe,"--version"],output/"versions"/name,timeout)
    index["versions"]={"bids_validator":version(validator,"bids_validator"),"cubids":version(cubids,"cubids")}
    save()
    for case in plan["cases"]:
        name=case["case_id"]
        if name not in ("clean","missing_task_name","echo_time_heterogeneity"):
            raise ValueError("Unexpected smoke case")
        source=bundle/name
        expected=case["file_sha256"]
        for method in ("bids_validator","cubids_validate","cubids_group"):
            dest=output/"runs"/name/method
            row=dict(case_id=name,method=method,status="scheduled")
            try:
                if snapshot(source)!=expected:
                    raise ValueError("Synthetic input changed")
                # Separate disposable working copy for every method, so a tool
                # that adds helper files cannot alter another tool's input.
                working=output/"working"/name/method
                shutil.copytree(source,working)
                if method=="bids_validator":
                    args=[validator,str(working),"--json","--outfile",str(dest/"report.json")]
                elif method=="cubids_validate":
                    args=[cubids,"validate",str(working),str(dest/"validation"),"--local-validator","--n-cpus","1"]
                else:
                    args=[cubids,"group",str(working),str(dest/"grouping")]
                row.update(execute(args,dest,timeout))
                row["working_tree_changed"]=snapshot(working)!=expected
                if snapshot(source)!=expected:
                    raise RuntimeError("Source probe changed")
            except Exception as exc:
                row.update(status="execution_error",error=f"{type(exc).__name__}: {exc}")
                dest.mkdir(parents=True,exist_ok=True)
                write_json(dest/"runner_error.json",row)
            index["executions"].append(row);save()
            print(name,method,row["status"],row.get("return_code"),flush=True)
    print("Saved raw execution index:",ip)
    return int(any(x["status"]=="execution_error" for x in index["executions"]))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",type=Path,required=True)
    p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--validator",default="bids-validator")
    p.add_argument("--cubids",default="cubids")
    p.add_argument("--timeout-seconds",type=int,default=300)
    a=p.parse_args()
    if a.timeout_seconds<=0:
        p.error("Timeout must be positive")
    return run(a.bundle,a.output_root,a.validator,a.cubids,a.timeout_seconds)


if __name__=="__main__":
    raise SystemExit(main())
