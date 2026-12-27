"""Verify and separate recorded core, worker, construction, and workflow times.

No new benchmark measurements are performed; recount wall time is not an audit
runtime. E6 subprocess time does not include its once-per-size fixture build.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
import math
from pathlib import Path
import statistics
import subprocess
import time

from neurofusion_qa.clean_controls_v2 import digest, write_json
from neurofusion_qa.manifest_v2 import load_schema
try:
    from scripts import run_scalability_v2 as e6
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
except ModuleNotFoundError:
    import run_scalability_v2 as e6
    from run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from run_clean_controls_v2 import git_info, verify_hashes

TARGETS=(100,1000,10000,100000,1000000)
BUILD_PHASES=("construct_seconds","structural_validation_seconds","export_and_constructor_hash_seconds","additional_hash_verification_seconds")
AUDIT_PHASES=("pre_input_hash_seconds","candidate_load_seconds","policy_reference_load_and_internal_hash_seconds",
             "core_audit_seconds","findings_serialization_seconds","post_input_hash_seconds")


def require(condition,message):
    if not condition:raise ValueError(message)


def number(value, name, *, positive=False):
    require(type(value) in (int,float) and math.isfinite(value) and (value>0 if positive else value>=0),"Invalid measurement: "+name)
    return value


def stats(values):
    vals=[number(v,"summary input") for v in values]
    if not vals:return dict(n=0,median=None,min=None,max=None,q1=None,q3=None)
    q=statistics.quantiles(vals,n=4,method="inclusive") if len(vals)>1 else (None,None,None)
    return dict(n=len(vals),median=statistics.median(vals),min=min(vals),max=max(vals),q1=q[0],q3=q[2])


def timing(m,phases,worker_elapsed):
    elapsed=number(worker_elapsed,"worker elapsed")
    parts={k:number(m[k],k) for k in phases}
    total=sum(parts.values())
    require(total<=elapsed+0.005,"Measured internal phases exceed enclosing worker time")
    return dict(**parts,worker_wall_seconds=elapsed,measured_phase_sum_seconds=total,
                unallocated_worker_seconds=elapsed-total)


def table_count(path):
    with path.open(encoding="utf-8-sig",newline="") as handle:
        rows=csv.reader(handle,delimiter="\t")
        header=next(rows);require(bool(header) and len(header)==len(set(header)),"Invalid TSV header")
        n=0
        for row in rows:
            require(len(row)==len(header),"Malformed TSV row: "+str(path));n+=1
    return n


def verify_build(root,build,schema):
    target=build["target_records"]
    require(build["status"]=="completed","Fixture build not completed")
    path=root/"builds"/str(target)/"build.json"
    m=read(path);require(m==build["measurement"],"Saved fixture build/index mismatch")
    n=e6.participant_count(target)
    require(m["target_records"]==target and m["participants"]==n and m["actual_records"]==e6.row_count(n),"Unexpected E6 fixture shape")
    case=root/"fixtures"/str(target)
    e6.verify_inputs(case,m["input_hashes"])
    counts={k:table_count(case/"candidate"/(k+".tsv")) for k in schema["tables"]}
    require(counts==m["candidate_table_rows"] and sum(counts.values())==m["actual_records"],"E6 candidate row census mismatch")
    require(table_count(case/"audit_inputs/prediction_membership.tsv")==m["prediction_membership_rows"],"E6 contribution ledger row count mismatch")
    require(sum((case/k).stat().st_size for k in m["input_hashes"])==m["input_bytes"],"E6 input byte count mismatch")
    return dict(target_records=target,actual_records=m["actual_records"],participants=n,input_bytes=m["input_bytes"],
                prediction_membership_rows=m["prediction_membership_rows"],peak_process_rss_bytes=m["peak_process_rss_bytes"],
                build_sha256=digest(path),**timing(m,BUILD_PHASES,build["elapsed_seconds"]))


def raw_findings(path,m,n):
    require(path.stat().st_size==m["findings_bytes"] and e6.sha(path)==m["findings_sha256"],"E6 finding byte digest mismatch")
    states=Counter();rules=Counter()
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            row=json.loads(line);states[row["status"]]+=1;rules[row["rule_id"]]+=1
            require(row["invariant"] in e6.FAMILIES and row["rule_id"].startswith(row["invariant"]+"."),"Unknown finding family/rule")
    expected={"I3.cross_modal_pairing":n,"I4.source_integrity":2*n,"I4.derivative_lineage":n,
              "I5.context_assessment":3,"I6.population_traceability":4,"I6.prediction_traceability":4,"I6.denominator_traceability":4}
    require(dict(states)==m["status_counts"]=={"valid_relationship":4*n+15} and dict(rules)==m["rule_counts"]==expected,
            "Raw E6 findings disagree with expected clean workload")
    return sum(states.values())


def verify_worker(root,job,b):
    d=root/"runs"/str(job["target_records"])/str(job["repetition"]);path=d/"measurement.json"
    m=read(path)
    require(m==job["measurement"] and m["status"]=="completed" and m["actual_records"]==b["actual_records"]
            and m["families_executed"]==list(e6.FAMILIES),"E6 worker/index or workload mismatch")
    count=raw_findings(d/"findings.jsonl",m,b["participants"])
    times=timing(m,AUDIT_PHASES,job["elapsed_seconds"])
    core=number(m["core_audit_seconds"],"core",positive=True)
    require(set(m["family_seconds"])==set(e6.FAMILIES) and sum(number(t,"family") for t in m["family_seconds"].values())<=core+0.005,
            "Family intervals exceed core time")
    require(math.isclose(m["records_per_core_second"],b["actual_records"]/core,rel_tol=1e-10),"E6 throughput mismatch")
    rss=number(m["peak_process_rss_bytes"],"peak RSS",positive=True);core_rss=number(m["peak_process_rss_through_core_bytes"],"core RSS",positive=True)
    require(core_rss<=rss,"E6 through-core process peak exceeds total peak")
    return dict(target_records=job["target_records"],repetition=job["repetition"],status="verified",actual_records=b["actual_records"],
                **times,core_cpu_seconds=number(m["core_cpu_seconds"],"CPU time"),
                family_seconds=m["family_seconds"],peak_process_rss_bytes=rss,peak_process_rss_through_core_bytes=core_rss,
                records_per_core_second=m["records_per_core_second"],finding_count=count,measurement_sha256=digest(path),
                findings_sha256=m["findings_sha256"],build_plus_one_worker_seconds=b["worker_wall_seconds"]+times["worker_wall_seconds"])


def scalability(root, *, check_source=True):
    ip=root/"execution_index.json";sp=root/"summary.json";index=read(ip);original=read(sp)
    require(index["mode"]=="formal" and index["status"]=="finished" and index["auditor_freeze"]==FREEZE
            and index["device"]=="CPU" and index["seed"]==e6.SEED and index["profile"]==e6.PROFILE,"Unexpected E6 formal input")
    inventory={(j["target_records"],j["repetition"]):j for j in index["jobs"]}
    require(len(inventory)==len(index["jobs"]) and set(inventory)=={(t,r) for t in TARGETS for r in range(1,6)},"E6 schedule mismatch")
    require(original==dict(mode=index["mode"],rows=e6.aggregate(index["jobs"]),status=index["status"]),"Saved E6 aggregation mismatch")
    if check_source:
        subprocess.run(["git","merge-base","--is-ancestor",index["harness_commit"],"HEAD"],check=True)
        subprocess.run(["git","diff","--exit-code",index["harness_commit"],"HEAD","--","scripts/run_scalability_v2.py"],check=True)
        e6.verify_inputs(e6.CONFIG,index["config_sha256"])
    schema=load_schema(e6.CONFIG/"manifest_schema_v2.json")
    builds={b["target_records"]:b for b in index["builds"]}
    require(len(builds)==len(index["builds"]) and set(builds)<=set(TARGETS),"Duplicate or unplanned E6 build")
    verified_builds={t:verify_build(root,b,schema) for t,b in builds.items() if b["status"]=="completed"}
    stages=[]
    for (target,rep),j in sorted(inventory.items()):
        if j["status"]=="completed":
            require(target in verified_builds,"Completed E6 repetition missing build")
            stages.append(verify_worker(root,j,verified_builds[target]))
        else:
            stages.append(dict(target_records=target,repetition=rep,status=j["status"],reason=j.get("reason"),
                               elapsed_seconds=j.get("elapsed_seconds"),measurement=j.get("measurement")))
    groups=[]
    for t in TARGETS:
        all_rows=[j for j in stages if j["target_records"]==t];good=[j for j in all_rows if j["status"]=="verified"]
        b=verified_builds.get(t)
        groups.append(dict(target_records=t,actual_records=b["actual_records"] if b else None,
            planned_actual_records=e6.row_count(e6.participant_count(t)),scheduled=5,verified=len(good),
            status_counts=dict(Counter(j["status"] for j in all_rows)),build=b,
            metrics={k:stats([j[k] for j in good]) for k in (*AUDIT_PHASES,"worker_wall_seconds","measured_phase_sum_seconds",
                     "build_plus_one_worker_seconds","core_cpu_seconds","peak_process_rss_bytes","peak_process_rss_through_core_bytes",
                     "records_per_core_second")},
            build_plus_completed_worker_sum_seconds=(b["worker_wall_seconds"]+sum(j["worker_wall_seconds"] for j in good)) if b else None))
    for t,b in verified_builds.items():e6.verify_inputs(root/"fixtures"/str(t),builds[t]["measurement"]["input_hashes"])
    return dict(index_sha256=digest(ip),original_summary_sha256=digest(sp),environment={k:index[k] for k in
          ("harness_commit","device","platform","python","logical_cpus","initial_memory","limits","seed","profile")},
          scheduled=len(stages),verified=sum(j["status"]=="verified" for j in stages),status_counts=dict(Counter(j["status"] for j in stages)),
          groups=groups,jobs=stages,builds=index["builds"],
          interpretation="Worker wall includes startup, load, input hashing, core I1-I6, serialization and monitor. One fixture build plus one worker is a sum of separately timed processes, not an independent measured wall interval. Nonattempted and bounded jobs are not timings.")


def original_job_times(stratified):
    r=read(stratified)
    require(r["frozen_commit"]==FREEZE and r["scheduled"]==353 and r["verified"]==353 and r["failed"]==0,"Previous stratified recount incomplete")
    parent={(j["benchmark"],j["experiment_id"]):j for j in r["jobs"]}
    rows=[];groups=[]
    for b in r["index_bindings"]:
        path=Path(b["original_jobs_index_path"])
        require(digest(path)==b["original_jobs_index_sha256"],"Original job index digest mismatch")
        original=read(path);label=b["benchmark"]
        per=[]
        for j in original["jobs"]:
            key=(label,j["experiment_id"]);p=parent[key]
            require(j["execution_status"]=="completed" and j["audit_sha256"]==p["audit_sha256"] and j["truth_sha256"]==p["truth_sha256"],
                    "Original timing job does not match verified report")
            per.append(dict(benchmark=label,experiment_id=j["experiment_id"],elapsed_seconds=number(j["elapsed_seconds"],"original job elapsed"),
                    timing_scope="job wall time: input verification, auditor subprocess and output; core not separately measured"))
            rows.append(per[-1])
        groups.append(dict(benchmark=label,completed=len(per),elapsed_seconds=stats([j["elapsed_seconds"] for j in per])))
    require(len(rows)==353 and {(j["benchmark"],j["experiment_id"]) for j in rows}==set(parent),"Original job timing coverage mismatch")
    return dict(stratified_report_sha256=digest(stratified),groups=groups,jobs=rows)


def external_and_workflow(complementary,workflow):
    comp=read(complementary)
    require(comp["status"]=="verified" and comp["frozen_commit"]==FREEZE and comp["shared_eeg_cohort"] is True,"Complementary report incomplete")
    for item in comp["e4"]["bindings"]+comp["workflow"]["binding"]:
        require(digest(Path(item["path"]))==item["sha256"],"Complementary report input digest mismatch")
    summary_path=workflow/"summary.json";summary=read(summary_path)
    require(any(Path(x["path"]).resolve()==summary_path.resolve() and x["sha256"]==digest(summary_path) for x in comp["workflow"]["binding"]),
            "Workflow timing summary not matched to verified complementary report")
    require(summary["status"]=="completed" and len(summary["cases"])==5,"Workflow timing report incomplete")
    known={r["case"]:r for r in comp["workflow"]["rows"]};rows=[]
    for case in summary["cases"]:
        name=case["case"];dest=workflow/"audits"/name
        verify_hashes(dest,case["artifacts"])
        ct=read(dest/"core_timing.json")
        core=number(case["core_audit_seconds"],"core timing",positive=True);wall=number(case["auditor_wall_seconds"],"CLI wall",positive=True)
        require(ct["matched_cli_findings"] is True and ct["total_seconds"]==core and ct["seconds_by_invariant"]==case["core_by_invariant"]
                and math.isclose(sum(ct["seconds_by_invariant"].values()),core,rel_tol=1e-10)
                and known[name]["audit_sha256"]==case["audit_sha256"] and known[name]["core_audit_seconds"]==core
                and known[name]["auditor_wall_seconds"]==wall,"Workflow timing/artifact binding mismatch")
        rows.append(dict(case=name,independent_reference_supplied=case["independent_reference_supplied"],
                         cli_wall_seconds=wall,core_repeat_seconds=core,core_by_invariant=case["core_by_invariant"]))
    phase={k:number(summary["stages_seconds"][k],k) for k in ("retrieve_and_verify","signal_qc","execution_and_manifest_construction")}
    observed=number(summary["observed_workflow_elapsed_seconds_including_timing_repeat"],"observed workflow wall",positive=True)
    all_cases=number(summary["end_to_end_seconds"],"all workflow cases wall",positive=True)
    require(observed<=all_cases and sum(phase.values())<=observed+0.005,"Workflow timing containment mismatch")
    ext=[]
    # Match recorded per-run times to the original execution index rows,
    # not to the time spent preparing the complementary recount.
    reference=read(Path(comp["e4"]["bindings"][2]["path"]));fault=read(Path(comp["e4"]["bindings"][3]["path"]))
    originals={(j["case_id"],j["method"]):j for idx in (reference,fault) for j in idx["jobs"]}
    for r in comp["e4"]["rows"]:
        if r["applicability"]!="applicable":continue
        j=originals[r["case_id"],r["method"]]
        require(j["status"]=="completed" and r["elapsed_seconds"]==j["elapsed_seconds"] and r["tool_seconds"]==j["tool_seconds"],"E4 timing source mismatch")
        tool=number(j["tool_seconds"],"external invocation");wall=number(j["elapsed_seconds"],"external worker")
        require(tool<=wall+0.005,"External invocation exceeds elapsed time")
        ext.append(dict(case_id=r["case_id"],dataset=r["dataset"],method=r["method"],tool_seconds=tool,elapsed_seconds=wall,
                     non_tool_seconds=wall-tool))
    require(len(ext)==16,"Unexpected applicable external timing cohort")
    groups=[]
    for method in sorted({r["method"] for r in ext}):
        group=[r for r in ext if r["method"]==method]
        groups.append(dict(method=method,tool_seconds=stats([r["tool_seconds"] for r in group]),
                           elapsed_seconds=stats([r["elapsed_seconds"] for r in group])))
    return dict(complementary_summary_sha256=digest(complementary),workflow_summary_sha256=digest(summary_path),
        external=dict(groups=groups,jobs=ext,qualification="Tool invocation vs E4 per-job elapsed through parsing, excluding final cleanup. Original reference errors remain; not a direct speed ranking against all-family auditor."),
        workflow=dict(stages_seconds=phase,observed_end_to_end_seconds_including_core_repeat=observed,
                      all_five_cases_elapsed_seconds=all_cases,cases=rows,
                      qualification="Core is a separate timed repeat after CLI, not a nested interval inside CLI wall. Observed total includes acquisition retrieval/verification; all-case total includes extra controls and final checks."))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ("e6-root","stratified","complementary","workflow-root","output"):p.add_argument("--"+key,type=Path,required=True)
    a=p.parse_args();commit,status=git_info();source_guard(commit,status,FREEZE)
    out=a.output.resolve()
    roots=[a.e6_root.resolve(),a.workflow_root.resolve()]
    require(not out.exists() and all(r!=out and r not in out.parents for r in roots) and out not in (a.stratified.resolve(),a.complementary.resolve()),
            "Output must be new and separate from inputs")
    start=time.perf_counter()
    e=scalability(a.e6_root.resolve())
    original=original_job_times(a.stratified.resolve())
    w=external_and_workflow(a.complementary.resolve(),a.workflow_root.resolve())
    report=dict(status="verified",frozen_commit=FREEZE,git_commit=commit,E6=e,original_jobs=original,**w,
                recount_seconds=time.perf_counter()-start)
    write_json(out,report)
    print(json.dumps(dict(status=report["status"],e6_scheduled=e["scheduled"],e6_verified=e["verified"],
          e6_status_counts=e["status_counts"],original_job_timings=len(original["jobs"]),workflow_cases=len(w["workflow"]["cases"]),
          external_timings=len(w["external"]["jobs"]),recount_seconds=report["recount_seconds"]),indent=2))
    return 0


if __name__=="__main__":raise SystemExit(main())
