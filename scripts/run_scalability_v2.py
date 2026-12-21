"""E6 CPU scalability, with fresh subprocesses and explicit resource limits.

The frozen audit functions are called directly, with the same inputs and family
order as audit_v2. Construction, loading, core audit and serialization stay separate.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import time

from neurofusion_qa.clean_controls_v2 import build_control, write_control, write_json
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle, validate_reference_integrity
from neurofusion_qa.identity_v2 import audit_identity_v2
from neurofusion_qa.cardinality_v2 import audit_cardinality_v2, load_join_policy
from neurofusion_qa.pairing_v2 import audit_pairing_v2, load_pairing_policy, load_identity_evidence
from neurofusion_qa.lineage_v2 import audit_lineage_v2, load_lineage_policy
from neurofusion_qa.split_v2 import audit_split_v2, load_split_policy, load_equivalence_evidence
from neurofusion_qa.denominator_v2 import (
    audit_denominator_v2, load_metric_policy, load_metric_reference, load_prediction_memberships,
)

ROOT = Path(__file__).resolve().parents[1]
FREEZE = "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee"
FAMILIES = ("I1","I2","I3","I4","I5","I6")
SEED = 20270104
PROFILE = "balanced_multimodal"
MIB = 1024**2
CONFIG = ROOT/"config"


def sha(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda:f.read(MIB),b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path, data):
    tmp=path.with_suffix(".tmp")
    write_json(tmp,data)
    os.replace(tmp,path)


def participant_count(target):
    # Constructor yields 29 rows per participant plus registry and 4 metric summaries.
    # Half-up nearest feasible graph; minimum six participants per constructor.
    return max(6,(target-5+14)//29)


def row_count(n):
    return 29*n+5


def windows_memory(pid=None):
    import ctypes as C
    from ctypes import wintypes as W
    class Global(C.Structure):
        _fields_=[("length",W.DWORD),("load",W.DWORD)]+[(k,C.c_ulonglong) for k in
            ("total","avail","total_page","avail_page","total_virtual","avail_virtual","extended")]
    class Process(C.Structure):
        _fields_=[("cb",W.DWORD),("faults",W.DWORD)]+[(k,C.c_size_t) for k in
            ("peak","rss","quota_peak_paged","quota_paged","quota_peak_nonpaged","quota_nonpaged",
             "pagefile","peak_pagefile")]
    kernel=C.WinDLL("kernel32",use_last_error=True)
    psapi=C.WinDLL("psapi",use_last_error=True)
    kernel.GlobalMemoryStatusEx.argtypes=[C.POINTER(Global)]
    kernel.GlobalMemoryStatusEx.restype=W.BOOL
    kernel.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD]
    kernel.OpenProcess.restype=W.HANDLE
    kernel.CloseHandle.argtypes=[W.HANDLE]
    kernel.CloseHandle.restype=W.BOOL
    psapi.GetProcessMemoryInfo.argtypes=[W.HANDLE,C.POINTER(Process),W.DWORD]
    psapi.GetProcessMemoryInfo.restype=W.BOOL
    mem=Global(); mem.length=C.sizeof(mem)
    if not kernel.GlobalMemoryStatusEx(C.byref(mem)):
        raise OSError(C.get_last_error(),"GlobalMemoryStatusEx")
    out={"available_bytes":int(mem.avail),"total_bytes":int(mem.total)}
    if pid is not None:
        handle=kernel.OpenProcess(0x0400|0x0010,False,pid)
        if handle:
            try:
                proc=Process(); proc.cb=C.sizeof(proc)
                if psapi.GetProcessMemoryInfo(handle,C.byref(proc),proc.cb):
                    out.update(rss_bytes=int(proc.rss),peak_rss_bytes=int(proc.peak))
            finally:
                kernel.CloseHandle(handle)
    return out


def linux_memory(pid=None):
    def fields(path):
        result={}
        for line in Path(path).read_text().splitlines():
            if ":" in line:
                k,v=line.split(":",1)
                parts=v.split()
                if len(parts)>=2 and parts[1]=="kB" and parts[0].isdigit():
                    result[k]=int(parts[0])*1024
        return result
    mem=fields("/proc/meminfo")
    out={"available_bytes":mem["MemAvailable"],"total_bytes":mem["MemTotal"]}
    if pid is not None:
        try:
            proc=fields(f"/proc/{pid}/status")
            if "VmRSS" in proc:
                out.update(rss_bytes=proc["VmRSS"],peak_rss_bytes=proc["VmHWM"])
        except FileNotFoundError:
            pass
    return out


def memory(pid=None):
    if sys.platform=="win32":
        return windows_memory(pid)
    if sys.platform.startswith("linux"):
        return linux_memory(pid)
    raise RuntimeError("E6 resource monitoring supports Windows and Linux")


def verify_freeze(commit):
    def git(*args):
        return subprocess.check_output(["git",*args],cwd=ROOT,text=True).strip()
    if not commit or git("rev-parse","HEAD")!=commit or git("status","--porcelain"):
        raise ValueError("Formal run requires exact clean harness commit")
    if git("rev-list","-n","1","identityguard-v2-evaluation-freeze-20261221")!=FREEZE:
        raise ValueError("Original freeze tag mismatch")
    subprocess.run(["git","diff","--exit-code",FREEZE,commit,"--","src","config",
                    "scripts/evaluate_v2_benchmark.py"],cwd=ROOT,check=True)
    import neurofusion_qa.audit_v2 as audit
    if Path(audit.__file__).resolve()!=ROOT/"src/neurofusion_qa/audit_v2.py":
        raise ValueError("Auditor imported from wrong repository")
    return commit


def verify_inputs(case, hashes):
    for rel,want in hashes.items():
        if sha(case/rel)!=want:
            raise ValueError("Artifact hash mismatch: "+rel)


def build_worker(target, case, result):
    n=participant_count(target)
    schema=load_schema(CONFIG/"manifest_schema_v2.json")
    t=time.perf_counter()
    control=build_control(n,PROFILE,SEED,schema)
    construct=time.perf_counter()-t
    counts={k:len(v) for k,v in control["tables"].items()}
    if sum(counts.values())!=row_count(n):
        raise ValueError("Unexpected constructor row count")
    t=time.perf_counter()
    issues=validate_reference_integrity(control["tables"],schema)
    structural=time.perf_counter()-t
    if issues:
        raise ValueError("Synthetic fixture failed structural validation")
    t=time.perf_counter()
    hashes,_=write_control(case,control,schema,n=n,profile=PROFILE,seed=SEED,
                           experiment_id=f"E6_target_{target}",mode="development")
    export=time.perf_counter()-t
    t=time.perf_counter()
    verify_inputs(case,hashes)
    verify=time.perf_counter()-t
    mem=memory(os.getpid())
    if "peak_rss_bytes" not in mem:
        raise RuntimeError("Peak RSS measurement unavailable")
    write_json(result,dict(target_records=target,actual_records=sum(counts.values()),participants=n,
        candidate_table_rows=counts,prediction_membership_rows=len(control["predictions"]),
        input_bytes=sum((case/k).stat().st_size for k in hashes),input_hashes=hashes,
        construct_seconds=construct,structural_validation_seconds=structural,
        export_and_constructor_hash_seconds=export,additional_hash_verification_seconds=verify,
        peak_process_rss_bytes=mem["peak_rss_bytes"],fingerprint=control["fingerprint"]))


def audit_worker(case, result, build_report):
    # None of the hidden truth, expected observations or mutation facts are read.
    b=json.loads(build_report.read_bytes())
    t=time.perf_counter()
    verify_inputs(case,b["input_hashes"])
    prehash=time.perf_counter()-t
    t=time.perf_counter()
    schema=load_schema(CONFIG/"manifest_schema_v2.json")
    tables=load_manifest_bundle(case/"candidate",schema)
    load_seconds=time.perf_counter()-t
    if sum(map(len,tables.values()))!=b["actual_records"]:
        raise ValueError("Unexpected loaded row count")
    t=time.perf_counter()
    inputs=case/"audit_inputs"
    join,_=load_join_policy(CONFIG/"join_policy_v2.json")
    pairing,_=load_pairing_policy(inputs/"pairing_policy.json")
    evidence=load_identity_evidence(inputs/"pairing_evidence.json",inputs/"pairing_review.json")
    lineage,_=load_lineage_policy(CONFIG/"lineage_policy_v2.json")
    split,_=load_split_policy(inputs/"split_policy.json")
    equivalence=load_equivalence_evidence(None,None)
    metric,_=load_metric_policy(inputs/"metric_policy.json")
    reference,_=load_metric_reference(case/"reference")
    predictions,_=load_prediction_memberships(inputs/"prediction_membership.tsv")
    policy_seconds=time.perf_counter()-t
    calls=(
        lambda:audit_identity_v2(tables),
        lambda:audit_cardinality_v2(tables,join),
        lambda:audit_pairing_v2(tables,pairing,evidence),
        lambda:audit_lineage_v2(tables,lineage),
        lambda:audit_split_v2(tables,split,equivalence,lineage),
        lambda:audit_denominator_v2(tables,metric,reference,predictions),
    )
    findings=[]
    family_seconds={}
    start_cpu=time.process_time()
    start=time.perf_counter()
    for family,call in zip(FAMILIES,calls):
        t=time.perf_counter()
        findings.extend(call())
        family_seconds[family]=time.perf_counter()-t
    core=time.perf_counter()-start
    cpu=time.process_time()-start_cpu
    core_peak=memory(os.getpid()).get("peak_rss_bytes")
    if core_peak is None:
        raise RuntimeError("Peak RSS measurement unavailable")
    # JSONL retains every finding without CLI's huge second full copy. Outside core.
    t=time.perf_counter()
    statuses=Counter()
    rule_counts=Counter()
    fpath=result.parent/"findings.jsonl"
    with fpath.open("w",encoding="utf-8",newline="\n") as f:
        for item in findings:
            f.write(json.dumps(asdict(item),sort_keys=True,ensure_ascii=False)+"\n")
            statuses[item.status.value]+=1
            rule_counts[item.rule_id]+=1
    serialize=time.perf_counter()-t
    t=time.perf_counter()
    verify_inputs(case,b["input_hashes"])
    posthash=time.perf_counter()-t
    # Clean fixture acceptance is independent of the measured timings.
    n=b["participants"]
    expected_rules={"I3.cross_modal_pairing":n,"I4.source_integrity":2*n,
                    "I4.derivative_lineage":n,"I5.context_assessment":3,
                    "I6.population_traceability":4,"I6.prediction_traceability":4,
                    "I6.denominator_traceability":4}
    status=("completed" if dict(statuses)=={"valid_relationship":4*n+15}
            and dict(rule_counts)==expected_rules else "unexpected_audit_status")
    peak=memory(os.getpid()).get("peak_rss_bytes")
    if peak is None:
        raise RuntimeError("Peak RSS measurement unavailable")
    write_json(result,dict(status=status,actual_records=b["actual_records"],families_executed=list(FAMILIES),
        candidate_load_seconds=load_seconds,policy_reference_load_and_internal_hash_seconds=policy_seconds,
        pre_input_hash_seconds=prehash,post_input_hash_seconds=posthash,core_audit_seconds=core,
        core_cpu_seconds=cpu,family_seconds=family_seconds,findings_serialization_seconds=serialize,
        peak_process_rss_through_core_bytes=core_peak,peak_process_rss_bytes=peak,
        status_counts=dict(statuses),rule_counts=dict(rule_counts),findings_sha256=sha(fpath),
        findings_bytes=fpath.stat().st_size,records_per_core_second=b["actual_records"]/core))


def bounded_call(args, folder, timeout, reserve, max_rss):
    folder.mkdir(parents=True,exist_ok=True)
    cmd=[sys.executable,str(Path(__file__).resolve()),*map(str,args)]
    write_json(folder/"command.json",cmd)
    before=memory()
    outcome={"available_before_bytes":before["available_bytes"],"elapsed_seconds":0}
    if before["available_bytes"]<reserve+256*MIB:
        return dict(outcome,status="blocked",reason="available_memory_below_start_threshold")
    start=time.perf_counter()
    minimum=before["available_bytes"]
    sampled_peak=0
    reason=None
    with (folder/"stdout.log").open("wb") as out,(folder/"stderr.log").open("wb") as err:
        child=subprocess.Popen(cmd,cwd=ROOT,stdout=out,stderr=err)
        try:
            while child.poll() is None:
                mem=memory(child.pid)
                minimum=min(minimum,mem["available_bytes"])
                sampled_peak=max(sampled_peak,mem.get("peak_rss_bytes",0))
                if mem["available_bytes"]<reserve:
                    reason="system_memory_reserve_reached"
                elif sampled_peak>max_rss:
                    reason="process_peak_rss_limit_reached"
                elif time.perf_counter()-start>timeout:
                    reason="timeout"
                if reason:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill(); child.wait()
                    break
                time.sleep(.10)
        except BaseException:
            if child.poll() is None:
                child.kill(); child.wait()
            raise
    outcome.update(elapsed_seconds=time.perf_counter()-start,return_code=child.returncode,
                   min_sampled_available_bytes=minimum,max_sampled_peak_rss_bytes=sampled_peak)
    if reason:
        return dict(outcome,status="bounded_stop",reason=reason)
    if child.returncode!=0:
        return dict(outcome,status="failed",reason="nonzero_subprocess_exit")
    return dict(outcome,status="completed")


def aggregate(jobs):
    rows=[]
    for target in sorted({j["target_records"] for j in jobs}):
        group=[j for j in jobs if j["target_records"]==target]
        done=[j for j in group if j["status"]=="completed"]
        r=dict(target_records=target,planned=len(group),completed=len(done),
               status_counts=dict(Counter(j["status"] for j in group)))
        if done:
            r["actual_records"]=done[0]["measurement"]["actual_records"]
            for key in ("core_audit_seconds","core_cpu_seconds","candidate_load_seconds",
                        "policy_reference_load_and_internal_hash_seconds","findings_serialization_seconds",
                        "peak_process_rss_through_core_bytes","peak_process_rss_bytes","records_per_core_second"):
                values=[j["measurement"][key] for j in done]
                r[key]={"median":statistics.median(values),"min":min(values),"max":max(values),
                        "q1":statistics.quantiles(values,n=4,method="inclusive")[0] if len(values)>1 else None,
                        "q3":statistics.quantiles(values,n=4,method="inclusive")[2] if len(values)>1 else None}
            r["family_seconds_median"]={f:statistics.median(j["measurement"]["family_seconds"][f] for j in done)
                                        for f in FAMILIES}
        rows.append(r)
    return rows


def run(output, mode, commit, max_target, timeout, reserve_mib, max_rss_mib, disk_reserve_gib=5):
    output=Path(output).resolve()
    protocol=json.loads((CONFIG/"benchmark_protocol_v2.json").read_bytes())["E6"]
    targets=protocol["target_manifest_record_counts"] if mode=="formal" else [100,1000]
    repetitions=protocol["minimum_repetitions"] if mode=="formal" else 2
    if mode=="formal":
        verify_freeze(commit)
    reserve,max_rss=reserve_mib*MIB,max_rss_mib*MIB
    output.mkdir(parents=True,exist_ok=False)
    jobs=[dict(target_records=t,repetition=i,status="scheduled") for t in targets for i in range(1,repetitions+1)]
    index=dict(mode=mode,auditor_freeze=FREEZE,harness_commit=commit,device="CPU",platform=platform.platform(),
               python=sys.version,logical_cpus=os.cpu_count(),initial_memory=memory(),
               limits=dict(max_target=max_target,timeout_seconds=timeout,system_reserve_mib=reserve_mib,
                           process_peak_rss_mib=max_rss_mib,disk_reserve_gib=disk_reserve_gib),
               config_sha256={p.name:sha(p) for p in CONFIG.glob("*") if p.is_file()},
               seed=SEED,profile=PROFILE,jobs=jobs,builds=[],status="running")
    def save():
        atomic_json(output/"execution_index.json",index)
        atomic_json(output/"summary.json",dict(mode=mode,rows=aggregate(jobs),status=index["status"]))
    save()
    previous_stop=False
    try:
        for target in targets:
            group=[j for j in jobs if j["target_records"]==target]
            reason=("predeclared_max_target" if target>max_target else
                    "smaller_size_resource_or_execution_failure" if previous_stop else
                    "disk_reserve" if shutil.disk_usage(output).free<disk_reserve_gib*1024**3 else None)
            if reason:
                for j in group:
                    j.update(status="not_attempted",reason=reason)
                save(); continue
            case=output/"fixtures"/str(target)
            folder=output/"builds"/str(target)
            folder.mkdir(parents=True)
            result=folder/"build.json"
            build=bounded_call(["_build",target,case,result],folder,timeout,reserve,max_rss)
            build["target_records"]=target
            if build["status"]=="completed" and result.is_file():
                build["measurement"]=json.loads(result.read_bytes())
            else:
                if build["status"]=="completed":
                    build.update(status="failed",reason="missing_build_report")
                previous_stop=True
            index["builds"].append(build)
            save()
            if previous_stop:
                for j in group:
                    j.update(status="not_attempted",reason="fixture_build_not_completed")
                save(); continue
            for j in group:
                if shutil.disk_usage(output).free<disk_reserve_gib*1024**3:
                    j.update(status="not_attempted",reason="disk_reserve"); previous_stop=True; save(); continue
                if previous_stop:
                    j.update(status="not_attempted",reason="earlier_repetition_resource_or_execution_failure"); save(); continue
                folder=output/"runs"/str(target)/str(j["repetition"])
                result_a=folder/"measurement.json"
                execution=bounded_call(["_audit",case,result_a,result],folder,timeout,reserve,max_rss)
                j.update(execution)
                if j["status"]=="completed" and result_a.is_file():
                    m=json.loads(result_a.read_bytes())
                    j.update(measurement=m,status=m["status"])
                elif j["status"]=="completed":
                    j.update(status="failed",reason="missing_measurement")
                if j["status"]!="completed":
                    previous_stop=True
                save()
                print(f"E6 target={target} repetition={j['repetition']} {j['status']}",flush=True)
        if mode=="formal":
            verify_freeze(commit)
        if any(sha(CONFIG/name)!=digest for name,digest in index["config_sha256"].items()):
            raise ValueError("Configuration changed during execution")
        index["status"]="finished"
    except BaseException as exc:
        index.update(status="interrupted_or_failed",error=f"{type(exc).__name__}: {exc}")
        raise
    finally:
        save()
    print(json.dumps({"mode":mode,"status":index["status"],"rows":aggregate(jobs)},indent=2))


def main():
    # Worker roles are private to this harness and do not receive hidden truth.
    if len(sys.argv)>1 and sys.argv[1]=="_build":
        build_worker(int(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]))
        return
    if len(sys.argv)>1 and sys.argv[1]=="_audit":
        audit_worker(Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]))
        return
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--mode",choices=["development","formal"],default="development")
    p.add_argument("--frozen-commit")
    p.add_argument("--max-target",type=int,default=100000)
    p.add_argument("--timeout-seconds",type=int,default=900)
    p.add_argument("--reserve-mib",type=int,default=768)
    p.add_argument("--max-rss-mib",type=int,default=1536)
    p.add_argument("--disk-reserve-gib",type=float,default=5)
    a=p.parse_args()
    if min(a.max_target,a.timeout_seconds,a.reserve_mib,a.max_rss_mib,a.disk_reserve_gib)<=0:
        p.error("All limits must be positive")
    run(a.output_root,a.mode,a.frozen_commit,a.max_target,a.timeout_seconds,a.reserve_mib,a.max_rss_mib,a.disk_reserve_gib)


if __name__=="__main__":
    main()
