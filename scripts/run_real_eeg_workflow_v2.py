"""Real-artifact EEG QC case study; no classifier, historical prediction claim or frozen edits."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from dataclasses import asdict
import importlib.metadata
import json
import math
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import time
from urllib.parse import quote

from neurofusion_qa.clean_controls_v2 import digest, write_json, write_tsv
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle, validate_reference_integrity
from neurofusion_qa.identity_v2 import stable_id
from neurofusion_qa.denominator_v2 import (PRED_FIELDS, audit_denominator_v2, load_metric_policy,
    load_metric_reference, load_prediction_memberships)
from neurofusion_qa.identity_v2 import audit_identity_v2
from neurofusion_qa.cardinality_v2 import audit_cardinality_v2, load_join_policy
from neurofusion_qa.pairing_v2 import audit_pairing_v2, load_identity_evidence, load_pairing_policy
from neurofusion_qa.lineage_v2 import audit_lineage_v2, load_lineage_policy
from neurofusion_qa.split_v2 import audit_split_v2, load_split_policy, load_equivalence_evidence
try:
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from scripts.run_provenance_ablation_v2 import original_indexes, comparable
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
    from scripts.materialize_external_bids_subsets_v2 import tree, git, PINS, annex_details, read_blob, download_file, head_file, verify_materialized, safe_path
except ModuleNotFoundError:
    from run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from run_provenance_ablation_v2 import original_indexes, comparable
    from run_clean_controls_v2 import git_info, verify_hashes
    from materialize_external_bids_subsets_v2 import tree, git, PINS, annex_details, read_blob, download_file, head_file, verify_materialized, safe_path

ACCESSION="ds004504"
VERSION,REV=PINS[ACCESSION]
NS="openneuro:"+ACCESSION
ANALYSIS="rcis_real_eeg_qc"
PID="rcis_real_eeg_qc_derivative_population"
MID="rcis_real_eeg_qc_mean_finite_fraction"
NAME="mean_recording_finite_sample_fraction"
ORIGIN="observed_non_model_eeg_qc_execution"
CAP=512*1024**2
RESERVE=1024**3
FAMILIES=("I1","I2","I3","I4","I5","I6")


def guard():
    commit,status=git_info();source_guard(commit,status,FREEZE)
    return commit


def one(items, description):
    if len(items)!=1:
        raise ValueError(f"Expected one {description}, found {len(items)}")
    return items[0]


def source_obj(repo, entries, path):
    path=safe_path(path)
    mode,kind,oid=entries[path]
    if mode!="120000" or kind!="blob":
        raise ValueError("Expected pinned SHA256E annex file: "+path)
    size=int(git(repo,"cat-file","-s",oid).decode().strip())
    blob=read_blob(repo,oid,size)
    length,sha,key=annex_details(blob)
    return dict(path=path,git_oid=oid,annex_key=key,declared_bytes=length,source_sha256=sha,
                url="https://s3.amazonaws.com/openneuro.org/"+ACCESSION+"/"+quote(path,safe="/"))


def check_binding(row, file, spec, kind):
    if row["git_object_id"]!=spec["git_oid"] or file["git_object_id"]!=spec["git_oid"]:
        raise ValueError("Original manifest Git object mismatch: "+spec["path"])
    if (file["file_path"]!=spec["path"] or file["hash_algorithm"]!="SHA256"
            or file["declared_content_hash"]!=spec["source_sha256"]
            or int(file["declared_size_bytes"])!=spec["declared_bytes"]
            or file["annex_key"]!=spec["annex_key"]):
        raise ValueError("Original manifest annex evidence mismatch: "+spec["path"])
    return dict(**spec,record_id=row["acquisition_id"] if kind=="raw" else row["derivative_id"],
                file_ref_id=file["file_ref_id"],owner=row["participant_record_key"],participant_id=row["participant_id"],kind=kind)


def make_plan(bundle, original_index, repo, e4_root, commit):
    bundle,original_index,repo,e4_root=(Path(x).resolve() for x in (bundle,original_index,repo,e4_root))
    generation,_,index_meta=original_indexes("E3A",bundle,original_index,"formal")
    verify_hashes(bundle,generation["config_hashes"])
    verify_hashes(bundle/"reference",generation["reference_hashes"])
    schema=load_schema(bundle/"config/schema.json")
    tables=load_manifest_bundle(bundle/"reference",schema)
    if validate_reference_integrity(tables,schema):raise ValueError("Original E3A reference has structural findings")
    if git(repo,"rev-parse","HEAD").decode().strip()!=REV or git(repo,"rev-parse",f"refs/tags/{VERSION}^{{commit}}").decode().strip()!=REV:
        raise ValueError("Unexpected ds004504 version/revision")
    entries=tree(repo,REV)
    report_path=e4_root/"materialization_report.json"
    report=read(report_path)
    if report["status"]!="materialized_verified_subsets" or report["content_hashes_verified"] is not True:
        raise ValueError("E4 materialization not verified")
    d=report["datasets"][ACCESSION]
    if (d["version"],d["git_commit"])!=(VERSION,REV):raise ValueError("E4 source pin mismatch")
    selected=sorted(d["participants"])
    if len(selected)!=2 or len(set(selected))!=2:raise ValueError("Expected the pre-existing two E4 participants")
    fidx={r["file_ref_id"]:r for r in tables["file_references"]}
    rows=[]
    for p in selected:
        raw=one([r for r in tables["acquisitions"] if r["dataset_namespace"]==NS and r["dataset_version"]==VERSION
                 and r["participant_id"]==p and r["modality"]=="EEG" and r["task"]=="eyesclosed"],"source EEG record")
        derived=one([r for r in tables["derivatives"] if r["dataset_namespace"]==NS and r["dataset_version"]==VERSION
                     and r["participant_id"]==p and PurePosixPath(r["derivative_path"]).name==PurePosixPath(raw["source_path"]).name],
                    "published derivative with the same participant/task filename (candidate correspondence only)")
        rs=source_obj(repo,entries,raw["source_path"]);ds=source_obj(repo,entries,derived["derivative_path"])
        a=check_binding(raw,fidx[raw["source_file_ref_id"]],rs,"raw")
        b=check_binding(derived,fidx[derived["file_ref_id"]],ds,"published_derivative")
        old=one([r for r in d["files"] if r["path"]==a["path"]],"E4 raw materialization record")
        if (old["materialization_status"]!="verified" or old["output_bytes"]!=rs["declared_bytes"]
            or old["output_sha256"]!=rs["source_sha256"] or old["git_oid"]!=rs["git_oid"]):
            raise ValueError("E4 raw materialization does not match pinned content")
        rp=e4_root/"datasets"/ACCESSION/a["path"]
        verify_materialized(rp,rs)
        a["local_path"]=str(rp)
        rows.extend((a,b))
    if sum(x["declared_bytes"] for x in rows if x["kind"]=="published_derivative")>CAP:
        raise ValueError("Two derivative files exceed the predefined 512 MiB download cap")
    # Use the old E4 cohort, not QC results, to assign evaluation/reference.
    folds=[dict(fold=str(i),evaluation_participant=p,reference_participant=selected[1-i])
           for i,p in enumerate(selected)]
    return dict(design="real_eeg_qc_v2",git_commit=commit,frozen_commit=FREEZE,dataset=ACCESSION,version=VERSION,
                dataset_revision=REV,bundle=str(bundle),original_index=str(original_index),repo=str(repo),e4_root=str(e4_root),
                original_index_bindings=index_meta,reference_hashes=generation["reference_hashes"],
                config_hashes=generation["config_hashes"],materialization_report_sha256=digest(report_path),
                participants=selected,files=rows,folds=folds,
                derivative_download_bytes=sum(x["declared_bytes"] for x in rows if x["kind"]=="published_derivative"),
                historical_lineage="candidate_correspondence_only_no_parent_approval",
                historical_predictions="not_supplied",scope="two pre-existing E4 participants")


def disjoint(output, inputs):
    output=Path(output).resolve()
    for path in inputs:
        root=Path(path).resolve()
        if output==root or output in root.parents or root in output.parents:
            raise ValueError("Output must be separate from the original input roots")


def eeg_measure(path):
    """Read embedded numeric MATLAB EEGLAB data; fail closed on unsupported layouts."""
    import numpy as np
    from scipy.io import loadmat
    d=loadmat(path,simplify_cells=True,variable_names=["EEG","data","nbchan","pnts","trials","srate"])
    eeg=d["EEG"] if "EEG" in d else d
    if not isinstance(eeg,dict):raise ValueError("Unsupported EEGLAB structure")
    dims=[]
    for k in ("nbchan","pnts","trials"):
        v=float(eeg[k])
        if not math.isfinite(v) or v<=0 or int(v)!=v:raise ValueError("Invalid EEG dimensions")
        dims.append(int(v))
    srate=float(eeg["srate"])
    if not math.isfinite(srate) or srate<=0:raise ValueError("Invalid sampling frequency")
    arr=np.asarray(eeg["data"])
    # A string/filename represents external payload; never count it as signal bytes.
    if arr.dtype.kind not in "iuf" or arr.size!=math.prod(dims):
        raise ValueError("Unsupported or non-embedded EEG sample array")
    n=int(arr.size); finite=int(np.count_nonzero(np.isfinite(arr)))
    return dict(channels=dims[0],points_per_trial=dims[1],trials=dims[2],sampling_frequency_hz=srate,
                total_numeric_samples=n,finite_numeric_samples=finite,finite_sample_fraction=finite/n,
                total_trial_duration_seconds=dims[1]*dims[2]/srate)


def scoped_tables(plan,schema):
    base=load_manifest_bundle(Path(plan["bundle"])/"reference",schema)
    selected=set(plan["participants"])
    t={k:[] for k in base}
    t["dataset_registry"]=[r for r in base["dataset_registry"] if r["dataset_namespace"]==NS and r["dataset_version"]==VERSION]
    t["participants"]=[r for r in base["participants"] if r["dataset_namespace"]==NS and r["dataset_version"]==VERSION and r["participant_id"] in selected]
    ids={r["record_id"] for r in plan["files"]}
    t["acquisitions"]=[r for r in base["acquisitions"] if r["acquisition_id"] in ids]
    t["derivatives"]=[r for r in base["derivatives"] if r["derivative_id"] in ids]
    aid={r["acquisition_id"] for r in t["acquisitions"]}
    t["acquisition_files"]=[r for r in base["acquisition_files"] if r["acquisition_id"] in aid]
    fids={r["file_ref_id"] for r in plan["files"]}
    if any(r["file_ref_id"] not in fids for r in t["acquisition_files"]):
        raise ValueError("Unexpected raw companion not covered by the verified cohort")
    t["file_references"]=[r for r in base["file_references"] if r["file_ref_id"] in fids]
    if (len(t["dataset_registry"]),len(t["participants"]),len(t["acquisitions"]),len(t["derivatives"]),len(t["file_references"]))!=(1,2,2,2,4):
        raise ValueError("Unexpected selected inventory counts")
    # Keep all historical lineage claims exactly as in the original manifest.
    if any(r["declared_parent_ids"]!="[]" or r["parent_source_ids"]!="[]" for r in t["derivatives"]):
        raise ValueError("Unexpected historical lineage declarations")
    return t


def add_verified_evidence(t,plan,paths):
    for x in plan["files"]:
        verify_materialized(paths[x["record_id"]],x)
        f=one([r for r in t["file_references"] if r["file_ref_id"]==x["file_ref_id"]],"file reference")
        f.update(verified_content_hash=x["source_sha256"],content_verification_status="verified")
        if x["kind"]=="raw":
            a=one([r for r in t["acquisitions"] if r["acquisition_id"]==x["record_id"]],"raw acquisition")
            a.update(source_hash=x["source_sha256"],source_hash_status="verified")
        else:
            d=one([r for r in t["derivatives"] if r["derivative_id"]==x["record_id"]],"published derivative")
            d.update(derivative_hash=x["source_sha256"],derivative_hash_status="verified")


def new_row(schema,table,**fields):
    columns=schema["tables"][table]["columns"]
    if not set(fields)<=set(columns):raise ValueError("Unknown generated manifest fields")
    return {k:str(fields.get(k,"")) for k in columns}


def add_qc_derivative(t,schema,entry,report_path,out):
    """New explicit lineage from the actual file read; no invented upstream lineage."""
    logical=report_path.relative_to(out).as_posix()
    sha=digest(report_path);rid=stable_id(NS,VERSION,logical);fid=stable_id(NS,VERSION,logical,"local_file")
    reg=t["dataset_registry"][0]["dataset_record_id"]
    cfg=dict(pipeline="deterministic_embedded_eeg_qc",parameters={"statistic":"finite numeric fraction"},
             parent_hashes={entry["record_id"]:[{"file_ref_id":entry["file_ref_id"],"sha256":entry["source_sha256"]}]})
    t["file_references"].append(new_row(schema,"file_references",dataset_namespace=NS,dataset_version=VERSION,
        file_path=logical,file_roles=json.dumps(["new_local_qc_result"]),hash_algorithm="SHA256",
        declared_content_hash=sha,declared_size_bytes=report_path.stat().st_size,declared_hash_status="locally_declared",
        verified_content_hash=sha,content_verification_status="verified",file_ref_id=fid,dataset_record_id=reg))
    t["derivatives"].append(new_row(schema,"derivatives",derivative_id=rid,dataset_namespace=NS,dataset_version=VERSION,
        participant_id=entry["participant_id"],derivative_path=logical,candidate_parent_ids="[]",
        declared_parent_ids=json.dumps([entry["record_id"]]),parent_source_ids=json.dumps([entry["record_id"]]),
        lineage_status="local_execution_declared",processing_configuration=json.dumps(cfg,sort_keys=True),
        pipeline_version="rcis_real_eeg_qc_1.0",derivative_hash=sha,derivative_hash_status="verified",
        dataset_record_id=reg,participant_record_key=entry["owner"],file_ref_id=fid,
        provenance_evidence_status="observed_new_local_execution"))
    return rid


def membership(owner,fold,role,aid="",did=""):
    return dict(membership_id=stable_id(ANALYSIS,fold,role,owner,aid,did),participant_record_key=owner,
                acquisition_id=aid,derivative_id=did,analysis_id=ANALYSIS,fold=fold,split=role,
                analysis_role="qc_evaluation" if role=="evaluation" else "qc_reference",evidence_origin=ORIGIN)


def split_policy():
    return dict(policy_version="1.0",analyses=[dict(analysis_id=ANALYSIS,allowed_scopes=[[NS,VERSION]],
        allowed_folds=["0","1"],context_rule="per_fold",split_roles={"reference":["qc_reference"],"evaluation":["qc_evaluation"]},
        incompatible_splits=[["reference","evaluation"]],subject_independence=True,source_independence=True,
        derivative_independence=True,verified_content_independence=True)])


def metric_policy():
    return dict(policy_version="1.0",populations=[dict(population_id=PID,analysis_id=ANALYSIS,aggregation_level="derivative",
        unit_kind="derivative",selected_split="evaluation",selected_role="qc_evaluation",folds=["0","1"],
        fold_aggregation="unique_unit",aggregation_policy="macro_mean_recording_qc_fraction",
        allowed_modalities=[],excluded_participant_record_keys=[],slots_per_source=0,
        metrics=[dict(metric_id=MID,metric_name=NAME)])])


def planned_reference(t,plan):
    # Separate, immutable selection established from the prior E4 cohort BEFORE
    # measuring signals, independent of observed output logs.
    ref={k:deepcopy(t[k]) for k in ("participants","acquisitions","derivatives")}
    ref["splits"]=[]
    for fold in plan["folds"]:
        for role in ("reference","evaluation"):
            p=fold[role+"_participant"]
            raw=one([r for r in plan["files"] if r["participant_id"]==p and r["kind"]=="raw"],"planned raw")
            der=one([r for r in plan["files"] if r["participant_id"]==p and r["kind"]=="published_derivative"],"planned derivative")
            ref["splits"] += [membership(raw["owner"],fold["fold"],role),
                membership(raw["owner"],fold["fold"],role,aid=raw["record_id"]),
                membership(raw["owner"],fold["fold"],role,did=der["record_id"])]
    return ref


def metric_from_events(events):
    """Only actual executed evaluation derivative results contribute; no auditor-generated membership."""
    chosen=[e for e in events if e["role"]=="evaluation" and e["kind"]=="published_derivative"]
    if not chosen or len({e["record_id"] for e in chosen})!=len(chosen):
        raise ValueError("Expected unique executed evaluation results")
    pop=[]; ledger=[]; values=[]
    for e in chosen:
        uid,owner,fold=e["record_id"],e["owner"],e["fold"]
        v=e["finite_sample_fraction"]
        if not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1:raise ValueError("Invalid observed QC metric")
        values.append(v)
        pop.append(dict(membership_id=stable_id("I6.population",PID,uid),analysis_id=ANALYSIS,
            participant_record_key=owner,sample_id=uid,inclusion_status="included",aggregation_level="derivative",evidence_origin=ORIGIN))
        # Legacy field names are retained for frozen compatibility. These are
        # observed MEASUREMENT contributions, not model predictions.
        ledger.append(dict(prediction_id=stable_id("QC.contribution",MID,uid),metric_id=MID,population_id=PID,
            analysis_id=ANALYSIS,participant_record_key=owner,sample_id=uid,evaluation_folds=json.dumps([fold]),evidence_origin=ORIGIN))
    summary=[dict(metric_id=MID,analysis_id=ANALYSIS,metric_name=NAME,reported_denominator=str(len(values)),
                  aggregation_policy="macro_mean_recording_qc_fraction",evidence_origin=ORIGIN)]
    return pop,summary,ledger,dict(metric=NAME,mean_fraction=sum(values)/len(values),denominator=len(values),
                                    contributing_result_sha256=[e["qc_sha256"] for e in chosen])


def write_bundle(path,t,schema):
    path.mkdir(parents=True,exist_ok=False)
    for k,rows in t.items():write_tsv(path/(k+".tsv"),schema["tables"][k]["columns"],rows)


def positional_controls(t,ledger,events,qc_ids):
    """Synthetic manifest faults only; the actual file/observed logs are unchanged."""
    raw_id=one([e["record_id"] for e in events if e["kind"]=="raw" and e["role"]=="evaluation" and e["fold"]=="0"],"first evaluation raw")
    a=deepcopy(t); row=one([r for r in a["derivatives"] if r["derivative_id"]==qc_ids[raw_id]],"new raw QC result")
    old=row["derivative_hash"];row["derivative_hash"]=("0" if old[0]!="0" else "1")+old[1:]
    b=deepcopy(t);m=one([r for r in b["splits"] if r["fold"]=="0" and r["split"]=="evaluation" and r["acquisition_id"]==raw_id],"actual raw eval membership")
    copyrow={**m,"membership_id":stable_id("QC.injected_copy",m["membership_id"]),"split":"reference","analysis_role":"qc_reference",
             "evidence_origin":"synthetic_corruption_of_observed_membership"}
    b["splits"].append(copyrow)
    c=deepcopy(t);omit=c["metric_population"][0]["sample_id"]
    c["metric_population"]=[r for r in c["metric_population"] if r["sample_id"]!=omit]
    cp=[r for r in ledger if r["sample_id"]!=omit]
    c["metric_summary"][0]["reported_denominator"]=str(len(cp))
    return [("observed",t,ledger,True,{}),("hash_claim_conflict",a,ledger,True,{"expected_rule":"I4.derivative_lineage","record_id":row["derivative_id"]}),
            ("split_copy",b,ledger,True,{"expected_rule":"I5.source_overlap","membership_ids":[m["membership_id"],copyrow["membership_id"]]}),
            ("coordinated_omission",c,cp,True,{"expected_rule":"I6.population_traceability","missing_sample_id":omit}),
            ("coordinated_omission_reference_withheld",c,cp,False,{"expected_status":"unverifiable","invariant":"I6"})]


def check_control(report,truth):
    fs=report["findings"]
    if not truth:return None
    if "expected_status" in truth:
        target=[f for f in fs if f["invariant"]==truth["invariant"]]
        return bool(target) and all(f["status"]==truth["expected_status"] for f in target)
    hits=[f for f in fs if f["rule_id"]==truth["expected_rule"] and f["status"]=="confirmed_violation"]
    if "record_id" in truth:return any(truth["record_id"] in f["record_ids"] for f in hits)
    if "membership_ids" in truth:return any(set(truth["membership_ids"])<=set(f["record_ids"]) for f in hits)
    return any(truth["missing_sample_id"] in f["evidence"].get("missing_sample_ids",[]) for f in hits)


def core_timing(dest,config,schema,refdir):
    tables=load_manifest_bundle(dest/"candidate",schema)
    j,_=load_join_policy(config/"join_policy.json")
    p,_=load_pairing_policy(config/"pairing_policy.json")
    lp,_=load_lineage_policy(config/"lineage_policy.json")
    sp,_=load_split_policy(config/"split_policy.json")
    mp,_=load_metric_policy(config/"metric_policy.json")
    ref=load_metric_reference(refdir)[0] if refdir is not None else None
    pred,_=load_prediction_memberships(dest/"prediction_membership.tsv")
    identity=load_identity_evidence();equiv=load_equivalence_evidence()
    measured={};findings=[]
    for name,call in (("I1",lambda:audit_identity_v2(tables)),("I2",lambda:audit_cardinality_v2(tables,j)),
        ("I3",lambda:audit_pairing_v2(tables,p,identity)),("I4",lambda:audit_lineage_v2(tables,lp)),
        ("I5",lambda:audit_split_v2(tables,sp,equiv,lp)),("I6",lambda:audit_denominator_v2(tables,mp,ref,pred))):
        s=time.perf_counter();rows=call();measured[name]=time.perf_counter()-s;findings.extend(rows)
    return measured,[asdict(f) for f in findings]


def audit_case(out,name,t,ledger,reference,truth,schema,config,refdir):
    dest=out/"audits"/name;dest.mkdir(parents=True)
    write_bundle(dest/"candidate",t,schema)
    write_tsv(dest/"prediction_membership.tsv",sorted(PRED_FIELDS),ledger)
    write_json(dest/"control_truth.json",truth)
    args=[sys.executable,"-m","neurofusion_qa.audit_v2","--manifest-dir",str(dest/"candidate"),"--schema",str(config/"schema.json"),
        "--pairing-policy",str(config/"pairing_policy.json"),"--join-policy",str(config/"join_policy.json"),
        "--lineage-policy",str(config/"lineage_policy.json"),"--split-policy",str(config/"split_policy.json"),
        "--metric-policy",str(config/"metric_policy.json"),"--prediction-membership",str(dest/"prediction_membership.tsv"),
        "--output",str(dest/"audit.json"),"--summary-only"]
    if reference:args += ["--metric-reference-dir",str(refdir)]
    write_json(dest/"command.json",args)
    start=time.perf_counter()
    with (dest/"stdout.log").open("wb") as so,(dest/"stderr.log").open("wb") as se:
        subprocess.run(args,stdout=so,stderr=se,check=True)
    elapsed=time.perf_counter()-start
    report=read(dest/"audit.json")
    # Repeat core calls on the same loaded inputs, outside CLI I/O time.
    # Cross-check with the actual frozen CLI artifact, normalizing only the
    # two set-derived evidence-list fields already handled by the A2 harness.
    timing,core_findings=core_timing(dest,config,schema,refdir if reference else None)
    if comparable(core_findings)!=comparable(report["findings"]):
        raise ValueError("Core timing repeat did not reproduce frozen CLI findings")
    write_json(dest/"core_timing.json",dict(seconds_by_invariant=timing,total_seconds=sum(timing.values()),
                                            matched_cli_findings=True))
    counts={}
    for k in FAMILIES:
        c=Counter(f["status"] for f in report["findings"] if f["invariant"]==k)
        counts[k]={s:c[s] for s in ("confirmed_violation","unverifiable","valid_relationship","not_applicable")}
    return dict(case=name,control=bool(truth),independent_reference_supplied=reference,expected_control=truth,
                expected_control_observed=check_control(report,truth),auditor_wall_seconds=elapsed,
                core_audit_seconds=sum(timing.values()),core_by_invariant=timing,status_counts=counts,
                audit_sha256=digest(dest/"audit.json"),
                artifacts={p.relative_to(dest).as_posix():digest(p) for p in dest.rglob("*") if p.is_file()})


def execute(plan_path,out,confirm_download):
    start=time.perf_counter();commit=guard()
    plan=read(plan_path)
    fresh=make_plan(plan["bundle"],plan["original_index"],plan["repo"],plan["e4_root"],commit)
    if fresh!=plan:raise ValueError("Plan does not match current pinned inputs")
    if not confirm_download:raise ValueError("Explicit --confirm-download required for the two derivative files")
    out=out.resolve();disjoint(out,[plan["bundle"],plan["repo"],plan["e4_root"],Path(plan_path),Path(plan["original_index"]).parent])
    out.mkdir(parents=True,exist_ok=False)
    summary=dict(status="started",design=plan["design"],git_commit=commit,plan_sha256=digest(plan_path),stages_seconds={},cases=[])
    def save():write_json(out/"summary.json",summary)
    save()
    try:
        if shutil.disk_usage(out).free < RESERVE+plan["derivative_download_bytes"]:raise ValueError("Insufficient free storage")
        paths={};retrieval=[];s=time.perf_counter()
        for x in plan["files"]:
            if x["kind"]=="raw":
                p=Path(x["local_path"]);verify_materialized(p,x);detail=dict(reused=True)
            else:
                p=out/"published_inputs"/x["path"];p.parent.mkdir(parents=True,exist_ok=True)
                head=head_file(x,90); detail=download_file(x,p,90);detail["head"]=head;verify_materialized(p,x)
            paths[x["record_id"]]=p
            retrieval.append(dict(**x,local_verified_path=str(p),materialization=detail))
            write_json(out/"verified_files.json",retrieval)
        summary["stages_seconds"]["retrieve_and_verify"]=time.perf_counter()-s;save()
        config=out/"config";config.mkdir()
        for name in ("schema.json","join_policy.json","pairing_policy.json","lineage_policy.json"):
            shutil.copyfile(Path(plan["bundle"])/"config"/name,config/name)
        write_json(config/"split_policy.json",split_policy());write_json(config/"metric_policy.json",metric_policy())
        schema=load_schema(config/"schema.json"); t=scoped_tables(plan,schema);add_verified_evidence(t,plan,paths)
        ref=planned_reference(t,plan);refdir=out/"independent_reference";write_bundle(refdir,ref,schema)
        summary["reference_hashes"]={p.name:digest(p) for p in refdir.iterdir()}
        summary["config_hashes"]={p.name:digest(p) for p in config.iterdir()}
        write_json(out/"declared_execution_plan.json",plan["folds"])
        s=time.perf_counter();measurements={};qc_ids={}
        for x in plan["files"]:
            p=paths[x["record_id"]];measurement=eeg_measure(p)
            verify_materialized(p,x)
            name=x["participant_id"]+"_"+x["kind"]+"_qc.json"
            dest=out/"qc_results"/name;dest.parent.mkdir(exist_ok=True)
            write_json(dest,dict(record_id=x["record_id"],input_sha256=x["source_sha256"],source=x["path"],**measurement))
            qc_ids[x["record_id"]]=add_qc_derivative(t,schema,x,dest,out)
            measurements[x["record_id"]]=dict(**measurement,qc_report=dest.relative_to(out).as_posix(),qc_sha256=digest(dest))
        summary["stages_seconds"]["signal_qc"]=time.perf_counter()-s
        s=time.perf_counter();events=[];fold_results=[]
        for fold in plan["folds"]:
            # Actual separate fold/role computations from saved QC reports.
            for role in ("reference","evaluation"):
                p=fold[role+"_participant"]
                files=[x for x in plan["files"] if x["participant_id"]==p]
                owner=files[0]["owner"];t["splits"].append(membership(owner,fold["fold"],role))
                actual_role_events=[]
                for x in files:
                    obs=measurements[x["record_id"]];saved=read(out/obs["qc_report"])
                    if digest(out/obs["qc_report"])!=obs["qc_sha256"] or saved["input_sha256"]!=x["source_sha256"]:raise ValueError("QC output binding mismatch")
                    event=dict(record_id=x["record_id"],kind=x["kind"],owner=owner,participant_id=p,fold=fold["fold"],
                               role=role,qc_report=obs["qc_report"],qc_sha256=obs["qc_sha256"],
                               **{k:saved[k] for k in obs if k not in ("qc_report","qc_sha256")})
                    events.append(event);actual_role_events.append(event)
                    t["splits"].append(membership(owner,fold["fold"],role,aid=x["record_id"] if x["kind"]=="raw" else "",
                                                   did=x["record_id"] if x["kind"]!="raw" else ""))
                    t["splits"].append(membership(owner,fold["fold"],role,did=qc_ids[x["record_id"]]))
                derived=one([e for e in actual_role_events if e["kind"]=="published_derivative"],"observed role QC record")
                raw=one([e for e in actual_role_events if e["kind"]=="raw"],"observed role raw QC record")
                fold_results.append(dict(fold=fold["fold"],role=role,participant_id=p,
                    raw_finite_sample_fraction=raw["finite_sample_fraction"],
                    published_derivative_finite_sample_fraction=derived["finite_sample_fraction"],
                    source_qc_report_sha256=[raw["qc_sha256"],derived["qc_sha256"]]))
        write_json(out/"observed_fold_results.json",fold_results)
        write_json(out/"observed_execution_events.json",events)
        pop,ms,ledger,value=metric_from_events(events);t["metric_population"]=pop;t["metric_summary"]=ms
        write_json(out/"observed_metric_value.json",value)
        if validate_reference_integrity(t,schema):raise ValueError("Observed workflow manifest structural findings")
        summary["stages_seconds"]["execution_and_manifest_construction"]=time.perf_counter()-s
        summary["metric"]=value;summary["actual_qc_measurements"]=measurements
        summary["manifest_row_counts"]={k:len(v) for k,v in t.items()}
        summary["legacy_prediction_schema_adapter"]="actual non-model metric contributions; no predictions"
        summary["environment"]={k:importlib.metadata.version(k) for k in ("numpy","scipy")}
        summary["python_version"]=sys.version;save()
        for name,cand,contrib,ref_on,truth in positional_controls(t,ledger,events,qc_ids):
            result=audit_case(out,name,cand,contrib,ref_on,truth,schema,config,refdir)
            summary["cases"].append(result)
            if name=="observed": summary["observed_workflow_elapsed_seconds_including_timing_repeat"]=time.perf_counter()-start
            save()
            print(name,result["status_counts"],flush=True)
        for x in plan["files"]:verify_materialized(paths[x["record_id"]],x)
        verify_hashes(refdir,summary["reference_hashes"]);verify_hashes(config,summary["config_hashes"])
        if make_plan(plan["bundle"],plan["original_index"],plan["repo"],plan["e4_root"],commit)!=plan:
            raise ValueError("Original input artifact changed")
        summary["observed_artifact_hashes"]={p.relative_to(out).as_posix():digest(p)
            for p in [out/"verified_files.json",out/"declared_execution_plan.json",
                      out/"observed_execution_events.json",out/"observed_fold_results.json",
                      out/"observed_metric_value.json",*sorted((out/"qc_results").glob("*.json"))]}
        summary["status"]="completed" if all(c["expected_control_observed"] is not False for c in summary["cases"]) else "completed_control_expectation_mismatch"
    except Exception as exc:
        summary["status"]="failed";summary["reason"]=f"{type(exc).__name__}: {exc}"
    finally:
        summary["end_to_end_seconds"]=time.perf_counter()-start;save()
    print(json.dumps({k:v for k,v in summary.items() if k not in ("cases","actual_qc_measurements")},indent=2))
    return int(summary["status"]!="completed")


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("plan")
    for key in ("bundle","original-index","dataset-repo","e4-root","output"):a.add_argument("--"+key,required=True,type=Path)
    b=sub.add_parser("run");b.add_argument("--plan",type=Path,required=True);b.add_argument("--output-root",type=Path,required=True);b.add_argument("--confirm-download",action="store_true")
    args=p.parse_args()
    if args.mode=="plan":
        plan=make_plan(args.bundle,args.original_index,args.dataset_repo,args.e4_root,guard())
        if args.output.exists():raise ValueError("Choose a new plan file")
        disjoint(args.output,[args.bundle,args.dataset_repo,args.e4_root,args.original_index.parent])
        write_json(args.output,plan)
        print(json.dumps({k:plan[k] for k in ("participants","derivative_download_bytes","folds","historical_lineage","historical_predictions")},indent=2))
        return 0
    return execute(args.plan,args.output_root,args.confirm_download)


if __name__=="__main__":
    raise SystemExit(main())
