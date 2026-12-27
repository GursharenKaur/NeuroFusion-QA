"""A2: pinned one-hop intervention, preregistered chain probes and original topology census."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from neurofusion_qa import lineage_v2 as lineage, split_v2 as split
from neurofusion_qa.clean_controls_v2 import digest, write_json
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle
from neurofusion_qa.provenance_local_ablation_v2 import build_variants, source_sha, SOURCE_HASHES
from neurofusion_qa.evaluation_v2 import evaluate_configuration

try:
    from scripts.run_metric_reference_ablation_v2 import (FREEZE, E5_HARNESS, FORMAL_COUNTS, canonical,
        check_plan, source_guard, read)
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
except ModuleNotFoundError:
    from run_metric_reference_ablation_v2 import (FREEZE, E5_HARNESS, FORMAL_COUNTS, canonical,
        check_plan, source_guard, read)
    from run_clean_controls_v2 import git_info, verify_hashes

SCENARIOS = ("independent_source", "shared_source", "shared_ancestor", "withheld_independent",
             "withheld_shared", "upstream_hash_conflict")
DEPTHS = (1, 2, 3, 4)
STATUSES = ("confirmed_violation", "unverifiable", "valid_relationship", "not_applicable")
ANALYSIS = "A2_source_derivative_independence"
TRUNCATED = "upstream_derivative_traversal_not_performed"
UPSTREAM = "upstream_derivative_lineage_unverified"


def synthetic_case(depth, scenario):
    """Declare the true chain first, then withhold or contradict a root claim."""
    if depth not in DEPTHS or scenario not in SCENARIOS:
        raise ValueError("Unknown predeclared synthetic probe")
    ns, version, owner = "synthetic:A2", "1", "A2-person"
    scoped = dict(dataset_namespace=ns, dataset_version=version, participant_record_key=owner)
    tables = dict(participants=[dict(dataset_namespace=ns, dataset_version=version,
                                     version_record_key=owner, participant_id="sub-a2")],
                  participant_equivalence=[], acquisitions=[], derivatives=[], acquisition_files=[],
                  file_references=[], splits=[])
    files = {}
    def asset(id_, path):
        h = hashlib.sha256(("synthetic A2 artifact " + id_).encode()).hexdigest()
        row = dict(file_ref_id=id_, file_path=path, dataset_namespace=ns, dataset_version=version,
                   hash_algorithm="SHA256", declared_content_hash=h, verified_content_hash=h,
                   content_verification_status="verified")
        tables["file_references"].append(row)
        files[id_] = row
        return row
    for aid in ("a1", "a2"):
        f = asset("raw-"+aid, f"sub-a2/eeg/{aid}.set")
        tables["acquisitions"].append(dict(**scoped, acquisition_id=aid, modality="EEG",
               source_file_ref_id=f["file_ref_id"], source_path=f["file_path"],
               source_hash=f["verified_content_hash"], source_hash_status="verified"))
        tables["acquisition_files"].append(dict(acquisition_id=aid, file_ref_id=f["file_ref_id"], file_role="anchor"))
    true_root = "a1" if scenario in ("shared_source", "shared_ancestor", "withheld_shared") else "a2"
    parent, parent_ref = true_root, "raw-"+true_root
    for i in range(1, depth+1):
        did = f"d{i}"
        f = asset("out-"+did, f"derivatives/{did}.npy")
        config = dict(pipeline="synthetic_A2", parameters={"stage": i},
                      parent_hashes={parent: [{"file_ref_id": parent_ref,
                                      "sha256": files[parent_ref]["declared_content_hash"]}]})
        tables["derivatives"].append(dict(**scoped, derivative_id=did, file_ref_id=f["file_ref_id"],
            derivative_path=f["file_path"], derivative_hash=f["verified_content_hash"],
            declared_parent_ids=json.dumps([parent]), parent_source_ids=json.dumps([parent]),
            candidate_parent_ids="[]", processing_configuration=json.dumps(config), pipeline_version="1.0"))
        parent, parent_ref = did, f["file_ref_id"]
    edits = []
    root = tables["derivatives"][0]
    def edit(field, value):
        edits.append(dict(table="derivatives", row_index=0, field=field, before=root[field], after=value))
        root[field] = value
    if scenario.startswith("withheld"):
        edit("declared_parent_ids", "[]")
        edit("parent_source_ids", "[]")
        edit("candidate_parent_ids", json.dumps([true_root]))
        cfg = json.loads(root["processing_configuration"]); cfg["parent_hashes"] = {}
        edit("processing_configuration", json.dumps(cfg))
    if scenario == "upstream_hash_conflict":
        cfg = json.loads(root["processing_configuration"])
        cfg["parent_hashes"][true_root][0]["sha256"] = hashlib.sha256(b"incorrect synthetic hash claim").hexdigest()
        edit("processing_configuration", json.dumps(cfg))
    for mid, role, aid, did in (("m_train", "train", "" if scenario=="shared_ancestor" else "a1",
                                "d1" if scenario=="shared_ancestor" else ""),
                               ("m_test", "test", "", f"d{depth}")):
        tables["splits"].append(dict(membership_id=mid, participant_record_key=owner,
            analysis_id=ANALYSIS, fold="0", split=role, analysis_role="training" if role=="train" else "evaluation",
            acquisition_id=aid, derivative_id=did, evidence_origin="synthetic_A2"))
    # Explicit source/derivative independence policy, not subject independence:
    # both source records intentionally belong to the same synthetic participant.
    policy = dict(policy_version="1.0", analyses=[dict(analysis_id=ANALYSIS, allowed_scopes=[],
        allowed_folds=["0"], context_rule="per_fold", split_roles={"train":["training"], "test":["evaluation"]},
        incompatible_splits=[["train","test"]], subject_independence=False, source_independence=True,
        derivative_independence=True, verified_content_independence=False)])
    expected_i4 = {f"d{i}": ("unverifiable" if scenario.startswith("withheld") else
        ("confirmed_violation" if i==1 else "unverifiable") if scenario=="upstream_hash_conflict"
        else "valid_relationship") for i in range(1,depth+1)}
    expected_rules = []
    if scenario in ("shared_source", "shared_ancestor"):
        expected_rules = ["I5.source_overlap", "I5.source_signal_reference_overlap"]
    if scenario == "shared_ancestor":
        expected_rules += ["I5.derivative_overlap", "I5.logical_derivative_output_overlap"]
    expected_i5 = "confirmed_violation" if expected_rules else "unverifiable" if scenario.startswith("withheld") else "valid_relationship"
    truth = dict(depth=depth, scenario=scenario, underlying_source_relation=
                 "shared" if true_root=="a1" else "independent", true_root=true_root,
                 expected_full_i4_derivative_status=expected_i4, expected_full_i5_status=expected_i5,
                 expected_full_confirmed_i5_rules=sorted(expected_rules), edits=edits)
    return tables, policy, truth


def finding_report(findings):
    rows = json.loads(canonical([asdict(f) for f in findings]))
    counts = Counter(f["status"] for f in rows)
    return dict(families_executed=["I4","I5"], findings=rows, finding_count=len(rows),
                confirmed_violation_count=counts["confirmed_violation"], unverifiable_count=counts["unverifiable"],
                findings_by_status=dict(counts))


def audit(tables, lp, sp, variant=None):
    i4, i5 = variant if variant else (lineage.audit_lineage_v2, split.audit_split_v2)
    start=time.perf_counter()
    findings = i4(tables, lp) + i5(tables, sp, split.load_equivalence_evidence(), lp)
    elapsed = time.perf_counter()-start
    return finding_report(findings), elapsed


def scope(r):
    deriv = {f["record_ids"][0]: f for f in r["findings"] if f["rule_id"]=="I4.derivative_lineage"}
    i5 = [f for f in r["findings"] if f["invariant"]=="I5"]
    positives = [f for f in i5 if f["status"]=="confirmed_violation"]
    status = next((s for s in STATUSES if any(f["status"]==s for f in i5)), None)
    return dict(i4_derivative_status={k:v["status"] for k,v in deriv.items()}, i5_status=status,
                confirmed_i5_rules=sorted(f["rule_id"] for f in positives),
                confirmed_i5_localizations=[dict(rule_id=f["rule_id"], record_ids=f["record_ids"],
                                                row_indices=f["row_indices"]) for f in positives],
                i4_upstream_reason_records=sorted(k for k,v in deriv.items() if UPSTREAM in v["evidence"]["unverifiable_reasons"]),
                i4_traversal_limited_records=sorted(k for k,v in deriv.items() if TRUNCATED in v["evidence"]["unverifiable_reasons"]),
                i5_traversal_limited_memberships=sorted({rid for f in i5 if TRUNCATED in f["evidence"].get("unverifiable_reasons",[]) for rid in f["record_ids"]}),
                status_counts={s:r["findings_by_status"].get(s,0) for s in STATUSES})


def verify_synthetic(full, truth):
    a=scope(full)
    if any(f["status"]!="valid_relationship" for f in full["findings"] if f["rule_id"]=="I4.source_integrity"):
        raise ValueError("Synthetic source controls are not valid")
    if a["i4_derivative_status"] != truth["expected_full_i4_derivative_status"]:
        raise ValueError("Full I4 disagrees with declared synthetic truth")
    if a["i5_status"] != truth["expected_full_i5_status"] or a["confirmed_i5_rules"] != truth["expected_full_confirmed_i5_rules"]:
        raise ValueError("Full I5 disagrees with declared synthetic truth")
    if any(x["record_ids"] != ["m_train","m_test"] or x["row_indices"] != [0,1] for x in a["confirmed_i5_localizations"]):
        raise ValueError("I5 overlap did not localize both prescribed memberships")


def topology(tables):
    """Census uniquely resolved declared derivative-to-derivative edges only."""
    ai=lineage._id_index(tables["acquisitions"],"acquisition_id")
    di=lineage._id_index(tables["derivatives"],"derivative_id")
    graph={did:[] for did,hit in di.items() if len(hit)==1}
    i5_graph={did:[] for did in graph}
    malformed, unresolved, candidate_only, conflicting=0,0,0,0
    for did in graph:
        row=tables["derivatives"][di[did][0]]
        try:
            a=lineage._list_ids(row["declared_parent_ids"]); b=lineage._list_ids(row["parent_source_ids"])
            conflict=bool(a and b and set(a)!=set(b))
            conflicting+=int(conflict)
            parents=set(a or b)
        except (ValueError,TypeError):
            malformed+=1;continue
        if not parents:
            try:
                candidate_only+=int(bool(lineage._list_ids(row.get("candidate_parent_ids",""))))
            except (ValueError,TypeError):
                pass  # malformed candidate claims never create declared graph edges
        for p in parents:
            if len(ai.get(p,[]))+len(di.get(p,[]))!=1: unresolved+=1
            elif p in graph:
                graph[did].append(p)  # I4 still inspects declared edges when aliases conflict
                if not conflict: i5_graph[did].append(p)
    parent_children={d for d,p in graph.items() if p}
    cycle_nodes={n for c in lineage._cyclic_components(graph) for n in c}
    memberships=[r for r in tables["splits"] if i5_graph.get(r["derivative_id"])]
    return dict(derivative_rows=len(tables["derivatives"]), unique_derivatives=len(graph),
                declared_derivative_edges=sum(len(p) for p in graph.values()),
                derivative_rows_with_derivative_parent=len(parent_children), cyclic_derivative_nodes=len(cycle_nodes),
                split_memberships_requiring_ancestry=len(memberships), candidate_only_rows=candidate_only,
                malformed_parent_rows=malformed, conflicting_parent_rows=conflicting, unresolved_declared_parent_ids=unresolved,
                i5_declared_derivative_edges=sum(len(p) for p in i5_graph.values()))


def original_indexes(label,bundle,index_path,mode):
    if label!="E3A":
        return check_plan(label,bundle,index_path,mode)
    gp=bundle/"generation_index.json"; p,o=read(gp),read(index_path)
    if p.get("plan_version")!="1.0" or o.get("index_version")!="1.0" or p.get("scope")!="E3_inventory_C1_C2_C3":
        raise ValueError("Incorrect E3A index contract")
    if p["mode"]!=mode or o["mode"]!=mode or digest(gp)!=o["generation_index_sha256"]:
        raise ValueError("E3A generation/index binding mismatch")
    specs=p["jobs"]; originals={j["experiment_id"]:j for j in o["jobs"]}
    if not specs or len(originals)!=len(o["jobs"]) or len(specs)!=len(originals) or {j["experiment_id"] for j in specs}!=set(originals):
        raise ValueError("E3A inventory mismatch")
    if mode=="formal" and (o.get("git_commit")!=FREEZE or o.get("git_status")!="" or
                         Counter(j["corruption_family"] for j in specs)!={"C1":40,"C2":40,"C3":40}):
        raise ValueError("Unexpected E3A formal design or execution commit")
    return p,originals,dict(benchmark=label,generation_index_path=str(gp),generation_index_sha256=digest(gp),
                             original_jobs_index_path=str(index_path),original_jobs_index_sha256=digest(index_path))


def comparable(findings):
    # The frozen I4 source iterates digest sets; these two evidence lists are
    # unordered by definition and can differ in order across Python processes.
    rows=json.loads(canonical(findings))
    for f in rows:
        for name in ("shared_signal_digests","shared_derivative_digests"):
            if name in f["evidence"]: f["evidence"][name]=sorted(f["evidence"][name])
    return sorted(map(canonical,rows))


def census_job(label,bundle,plan,spec,original,variants,dest):
    case=bundle/spec["directory"]
    if spec["generation_status"]!="completed" or original["execution_status"]!="completed":
        raise ValueError("Original job incomplete")
    for k in ("experiment_id","experiment_group","dataset","corruption_family"):
        if original[k]!=spec[k]: raise ValueError("Original job identity mismatch: "+k)
    if Path(original["truth_path"]).resolve()!=(case/"truth.json").resolve():
        raise ValueError("Truth path mismatch")
    hashes=plan.get("immutable_hashes",plan.get("config_hashes"))
    if not hashes or not spec.get("input_hashes"): raise ValueError("Missing immutable hashes")
    def verify():
        verify_hashes(bundle,hashes);verify_hashes(case,spec["input_hashes"])
        if digest(case/"truth.json")!=spec["truth_sha256"] or spec["truth_sha256"]!=original["truth_sha256"]:
            raise ValueError("Original truth hash mismatch")
        if digest(Path(original["audit_path"]))!=original["audit_sha256"]: raise ValueError("Original audit hash mismatch")
    verify()
    t=load_manifest_bundle(case/"candidate",load_schema(bundle/"config/schema.json"))
    count=topology(t)
    result=dict(topology=count, paired_audit_required=bool(count["declared_derivative_edges"]))
    # Frozen functions are identical for graphs without derivative-to-derivative
    # edges by construction. Audit every applicable prior case, not a selected
    # subset based on detections. Original no-edge cases remain a census only.
    if result["paired_audit_required"]:
        lp,lph=lineage.load_lineage_policy(bundle/"config/lineage_policy.json")
        sp,sph=split.load_split_policy((case/"audit_inputs" if label in ("E2","E5") else bundle/"config")/"split_policy.json")
        full,ft=audit(t,lp,sp); old=read(original["audit_path"])
        if (old["lineage_policy_sha256"]!=lph or old["split_policy_sha256"]!=sph
            or old.get("equivalence_evidence_sha256") is not None or old.get("equivalence_review_sha256") is not None):
            raise ValueError("Unexpected original policy/equivalence inputs")
        if not {"I4","I5"}<=set(old["families_executed"]) or comparable(full["findings"])!=comparable([f for f in old["findings"] if f["invariant"] in ("I4","I5")]):
            raise ValueError("Full I4/I5 did not reproduce saved findings (except unordered digest lists)")
        local,lt=audit(t,lp,sp,variants)
        truth=read(case/"truth.json")
        truth.update(families_required=["I4","I5"], expected_findings=[f for f in truth["expected_findings"] if f["invariant"] in ("I4","I5")],
                     unverifiable_expected_complete=False)
        if truth.get("negative_units") is not None:
            truth["negative_units"]=[r for r in truth["negative_units"] if r["invariant"] in ("I4","I5")]
        result.update(original_findings_reproduced=True,full_scores=evaluate_configuration(truth,full),
                      one_hop_scores=evaluate_configuration(truth,local),core_seconds=dict(full=ft,one_hop=lt))
        dest.mkdir(parents=True)
        write_json(dest/"full.json",full);write_json(dest/"one_hop.json",local)
        result["artifact_hashes"]={p.name:digest(p) for p in dest.iterdir()}
    verify()
    return result


def run(inputs,out,mode,frozen_commit):
    commit,status=git_info()
    if mode=="formal":
        source_guard(commit,status,frozen_commit)
        root=Path(subprocess.check_output(["git","rev-parse","--show-toplevel"],text=True).strip()).resolve()
        for mod in (lineage,split):
            if Path(mod.__file__).resolve()!=root/"src/neurofusion_qa"/(mod.__name__.split(".")[-1]+".py"):
                raise ValueError("I4/I5 source imported outside the verified repository")
        if sorted(x[0] for x in inputs)!=["E2","E3A","E3B","E5"]:
            raise ValueError("Formal census requires the four original benchmark inputs")
    if len(set(x[0] for x in inputs))!=len(inputs): raise ValueError("Duplicate benchmark input")
    i4,i5,sources=build_variants()
    variants=(i4,i5)
    out=out.resolve(); plans=[]; jobs=[]; work=[]
    for label,bundle,index_path in inputs:
        bundle,index_path=Path(bundle).resolve(),Path(index_path).resolve()
        if out==bundle or bundle in out.parents or out==index_path.parent or index_path.parent in out.parents:
            raise ValueError("Output must be separate from original artifacts")
        p,originals,meta=original_indexes(label,bundle,index_path,mode);plans.append(meta)
        for spec in p["jobs"]:
            eid=spec["experiment_id"]
            if Path(eid).name!=eid or eid in ("",".",".."): raise ValueError("Unsafe experiment ID")
            j=dict(benchmark=label,dataset=spec["dataset"],corruption_family=spec["corruption_family"],experiment_id=eid,status="scheduled")
            jobs.append(j);work.append((label,bundle,p,spec,originals[eid],j))
    out.mkdir(parents=True,exist_ok=False)
    for key,src in sources.items():
        (out/f"{key}_one_hop_source.py").write_text(src,encoding="utf-8",newline="\n")
    meta=dict(mode=mode,git_commit=commit,git_status=status,frozen_commit=frozen_commit,python_version=platform.python_version(),
              original_function_sha256=SOURCE_HASHES,variant_function_sha256={k:source_sha(v) for k,v in sources.items()},
              input_indexes=plans,original_jobs=jobs,synthetic_jobs=[])
    def save():
        temp=out/"jobs_index.tmp";write_json(temp,meta);os.replace(temp,out/"jobs_index.json")
    lp,lp_sha=lineage.load_lineage_policy(Path("config/lineage_policy_v2.json"))
    meta["synthetic_lineage_policy_sha256"]=lp_sha
    # Save the complete declared synthetic design BEFORE auditing any probe.
    for depth in DEPTHS:
        for name in SCENARIOS:
            eid=f"depth{depth}_{name}"; t,p,truth=synthetic_case(depth,name)
            dest=out/"synthetic"/eid;dest.mkdir(parents=True)
            write_json(dest/"candidate.json",t);write_json(dest/"split_policy.json",p);write_json(dest/"truth.json",truth)
            meta["synthetic_jobs"].append(dict(experiment_id=eid,depth=depth,scenario=name,status="scheduled",
                input_hashes={x.name:digest(x) for x in dest.iterdir()}))
    save()
    for j in meta["synthetic_jobs"]:
        dest=out/"synthetic"/j["experiment_id"]
        try:
            verify_hashes(dest,j["input_hashes"])
            t,p=read(dest/"candidate.json"),split.parse_split_policy(read(dest/"split_policy.json"))
            full,ft=audit(t,lp,p);local,lt=audit(t,lp,p,variants)
            verify_synthetic(full,read(dest/"truth.json"))
            verify_hashes(dest,j["input_hashes"])
            write_json(dest/"full.json",full);write_json(dest/"one_hop.json",local)
            j.update(status="verified",full=scope(full),one_hop=scope(local),core_seconds=dict(full=ft,one_hop=lt),
                     output_hashes={x:digest(dest/x) for x in ("full.json","one_hop.json")})
        except Exception as exc:
            j.update(status="failed",reason=f"{type(exc).__name__}: {exc}")
        save()
    for i,(label,bundle,p,spec,original,j) in enumerate(work,1):
        try:
            res=census_job(label,bundle,p,spec,original,variants,out/"matched"/label/j["experiment_id"])
            j.update(status="verified",**res)
        except Exception as exc:
            j.update(status="failed",reason=f"{type(exc).__name__}: {exc}")
        save()
        print(f"[{i}/{len(work)}] {j['experiment_id']}: {j['status']}",flush=True)
    for info in plans:
        for key in ("generation_index","original_jobs_index"):
            if digest(Path(info[key+"_path"]))!=info[key+"_sha256"]: raise ValueError("Original index changed")
    groups=[]
    for label in sorted({j["benchmark"] for j in jobs}):
        group=[j for j in jobs if j["benchmark"]==label];ok=[j for j in group if j["status"]=="verified"]
        groups.append(dict(benchmark=label,scheduled=len(group),verified=len(ok),failed=len(group)-len(ok),
                           configurations_with_declared_derivative_edges=sum(j["paired_audit_required"] for j in ok),
                           paired_audit_reproduced=sum(j.get("original_findings_reproduced",False) for j in ok),
                           topology_count_sums={k:sum(j["topology"][k] for j in ok) for k in
                                               (ok[0]["topology"] if ok else [])}))
    synth=meta["synthetic_jobs"]; good=[j for j in synth if j["status"]=="verified"]
    synthetic_summary={}
    for name in ("full","one_hop"):
        arm=[j[name] for j in good]
        expected_positive=[j[name] for j in good if j["scenario"] in ("shared_source","shared_ancestor")]
        synthetic_summary[name]=dict(
            i5_positive_probes=len(expected_positive),
            i5_positive_probes_confirmed=sum(x["i5_status"]=="confirmed_violation" for x in expected_positive),
            i5_positive_probes_unverifiable=sum(x["i5_status"]=="unverifiable" for x in expected_positive),
            i5_status_counts={s:sum(x["i5_status"]==s for x in arm) for s in STATUSES},
            confirmed_i5_overlap_groups=sum(len(x["confirmed_i5_rules"]) for x in arm),
            i4_confirmed_derivative_rows=sum(sum(s=="confirmed_violation" for s in x["i4_derivative_status"].values()) for x in arm),
            i4_upstream_reason_events=sum(len(x["i4_upstream_reason_records"]) for x in arm),
            i4_traversal_limited_events=sum(len(x["i4_traversal_limited_records"]) for x in arm))
    summary=dict(mode=mode,original_scheduled=len(jobs),original_verified=sum(j["status"]=="verified" for j in jobs),
                 original_failed=sum(j["status"]!="verified" for j in jobs),original_groups=groups,
                 synthetic_scheduled=len(synth),synthetic_verified=len(good),synthetic_failed=len(synth)-len(good),
                 synthetic_summary=synthetic_summary,
                 synthetic_rows=[{k:j[k] for k in ("depth","scenario","full","one_hop")} for j in good],
                 jobs_index_sha256=digest(out/"jobs_index.json"))
    write_json(out/"summary.json",summary)
    print(json.dumps({k:v for k,v in summary.items() if k!="synthetic_rows"},indent=2))
    return int(summary["original_failed"]!=0 or summary["synthetic_failed"]!=0)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",nargs=3,action="append",required=True,metavar=("BENCHMARK","BUNDLE","ORIGINAL_INDEX"))
    p.add_argument("--output-root",type=Path,required=True)
    p.add_argument("--mode",choices=("development","formal"),required=True)
    p.add_argument("--frozen-commit")
    a=p.parse_args()
    return run(a.input,a.output_root,a.mode,a.frozen_commit)


if __name__=="__main__":
    raise SystemExit(main())
