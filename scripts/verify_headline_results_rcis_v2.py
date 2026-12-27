"""Reproduce RCIS numerical evidence without replacing prior experiment outputs."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import time

from neurofusion_qa.clean_controls_v2 import digest, write_json
from neurofusion_qa.evaluation_v2 import evaluate_job_index
from neurofusion_qa.provenance_local_ablation_v2 import build_variants, source_sha, SOURCE_HASHES
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle

try:
    from scripts import evaluate_relational_comparison_v2 as old_baseline
    from scripts import evaluate_enhanced_relational_comparison_v2 as enhanced
    from scripts import run_provenance_ablation_v2 as a2
    from scripts import run_real_eeg_workflow_v2 as eeg
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
except ModuleNotFoundError:
    import evaluate_relational_comparison_v2 as old_baseline
    import evaluate_enhanced_relational_comparison_v2 as enhanced
    import run_provenance_ablation_v2 as a2
    import run_real_eeg_workflow_v2 as eeg
    from run_metric_reference_ablation_v2 import FREEZE, source_guard, read
    from run_clean_controls_v2 import git_info, verify_hashes

ROOT = Path(__file__).resolve().parents[1]
COUNTS = {"E2": 100, "E3A": 120, "E3B": 100, "E5": 33}
BUNDLES = {"E2":"e2_formal_bundle_v2", "E3A":"e3_inventory_formal_bundle_v2",
           "E3B":"e3_analytical_formal_withheld_bundle_v2", "E5":"e5_formal_bundle_v2_retry1"}
RUNS = {"E2":"e2_formal_run_v2", "E3A":"e3_inventory_formal_run_v2",
        "E3B":"e3_analytical_formal_withheld_run_v2", "E5":"e5_formal_run_v2"}
OLD = {"E2":"e4_relational_e2_formal_v2", "E3A":"e4_relational_inventory_formal_v2",
       "E3B":"e4_relational_analytical_formal_v2"}
NEW = {"E2":"rcis_enhanced_e2", "E3A":"rcis_enhanced_e3a", "E3B":"rcis_enhanced_e3b"}
STATUSES = ("confirmed_violation","unverifiable","valid_relationship","not_applicable")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def keyed(rows, key):
    result = {key(r):r for r in rows}
    require(len(result)==len(rows), "Duplicate result identity")
    return result


def equal(a, b, label, ignore=()):
    """Ignore only explicitly named top-level reporting metadata, never measurements."""
    x={k:v for k,v in a.items() if k not in ignore}
    y={k:v for k,v in b.items() if k not in ignore}
    if x!=y:
        differing=sorted(k for k in set(x)|set(y) if k not in x or k not in y or x[k]!=y[k])
        raise ValueError(label + " differs: " + ", ".join(differing))


def binding(path):
    return dict(path=str(Path(path).resolve()), sha256=digest(Path(path)))


def replay_command(out, name, script, args, saved, *, ignore=()):
    path=out/(name+".json")
    cmd=[sys.executable,str(ROOT/"scripts"/script),*map(str,args),"--output",str(path)]
    with (out/(name+".log")).open("x",encoding="utf-8") as log:
        proc=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,text=True)
    require(proc.returncode==0, f"{name} replay failed ({proc.returncode}); inspect {name}.log")
    actual=read(path)
    equal(read(saved),actual,name,ignore)
    return actual, dict(saved=binding(saved),replay=binding(path),script=binding(ROOT/"scripts"/script),
                        ignored_top_level_reporting_metadata=list(ignore),command=cmd)


def baseline_recount(root, out):
    original=old_baseline.evaluate([(root/OLD[k]/"jobs_index.json",root/RUNS[k]/"jobs_index.json") for k in OLD])
    current=enhanced.evaluate([(root/NEW[k]/"jobs_index.json",root/RUNS[k]/"jobs_index.json") for k in NEW])
    equal(current,read(root/"rcis_enhanced_comparison.json"),"Enhanced baseline saved aggregate")
    for label,r in (("original",original),("enhanced",current)):
        require(r["overall"]["scheduled"]==r["overall"]["matched_valid"]==320 and r["overall"]["failed"]==0,
                label+" comparison incomplete")
    a,b=keyed(original["jobs"],lambda r:r["experiment_id"]),keyed(current["jobs"],lambda r:r["experiment_id"])
    require(a.keys()==b.keys(),"Baseline design population mismatch")
    changed=[]
    for k in sorted(a):
        x,y=a[k],b[k]
        for field in ("dataset","family","condition","clean_control","expected_confirmed_positive","evidence_withheld",
                      "mutated_rows","proposed_confirmed_target_rows","proposed_unverifiable_target_rows",
                      "proposed_confirmed_findings","proposed_unverifiable_findings"):
            require(x[field]==y[field],"Frozen proposed result differs between comparators: "+k+"/"+field)
        before,after=x["baseline_target_rows"],y["baseline_target_rows"]
        if before!=after:
            changed.append(dict(experiment_id=k,dataset=x["dataset"],family=x["family"],condition=x["condition"],
                old_target_rows=before,enhanced_target_rows=after,old_alert=before>0,enhanced_alert=after>0))
    original_path=out/"original_relational_recount.json";current_path=out/"enhanced_relational_recount.json"
    write_json(original_path,original);write_json(current_path,current)
    return dict(original=original["overall"],enhanced=current["overall"],
        original_groups=original["groups"],enhanced_groups=current["groups"],
        changed_target_alert_counts_by_family=dict(Counter(x["family"] for x in changed)),
        changed_alert_configuration_counts_by_family=dict(Counter(x["family"] for x in changed if x["old_alert"]!=x["enhanced_alert"])),
        changed_jobs=changed,artifacts=[binding(original_path),binding(current_path),binding(root/"rcis_enhanced_comparison.json")],
        inputs=[binding(root/d/"jobs_index.json") for d in (*OLD.values(),*NEW.values(),*(RUNS[k] for k in OLD))],
        qualification="Comparator target-mutated-row alerts are not independently confirmed identity relationships. Non-target alerts are not automatically false positives.")


def a2_summary(originals, synthetic):
    groups=[]
    for label in sorted({j["benchmark"] for j in originals}):
        rows=[j for j in originals if j["benchmark"]==label]
        groups.append(dict(benchmark=label,scheduled=len(rows),verified=len(rows),failed=0,
            configurations_with_declared_derivative_edges=sum(j["paired_audit_required"] for j in rows),
            paired_audit_reproduced=sum(j.get("original_findings_reproduced",False) for j in rows),
            topology_count_sums={k:sum(j["topology"][k] for j in rows) for k in rows[0]["topology"]}))
    arms={}
    for name in ("full","one_hop"):
        rows=[j[name] for j in synthetic]
        positive=[j[name] for j in synthetic if j["scenario"] in ("shared_source","shared_ancestor")]
        arms[name]=dict(i5_positive_probes=len(positive),
            i5_positive_probes_confirmed=sum(x["i5_status"]=="confirmed_violation" for x in positive),
            i5_positive_probes_unverifiable=sum(x["i5_status"]=="unverifiable" for x in positive),
            i5_status_counts={s:sum(x["i5_status"]==s for x in rows) for s in STATUSES},
            confirmed_i5_overlap_groups=sum(len(x["confirmed_i5_rules"]) for x in rows),
            i4_confirmed_derivative_rows=sum(sum(s=="confirmed_violation" for s in x["i4_derivative_status"].values()) for x in rows),
            i4_upstream_reason_events=sum(len(x["i4_upstream_reason_records"]) for x in rows),
            i4_traversal_limited_events=sum(len(x["i4_traversal_limited_records"]) for x in rows))
    return dict(original_scheduled=len(originals),original_verified=len(originals),original_failed=0,original_groups=groups,
        synthetic_scheduled=len(synthetic),synthetic_verified=len(synthetic),synthetic_failed=0,synthetic_summary=arms,
        synthetic_rows=[{k:j[k] for k in ("depth","scenario","full","one_hop")} for j in synthetic])


def a2_recount(root):
    dest=root/"rcis_ablation_a2_v2";ip=dest/"jobs_index.json";sp=dest/"summary.json"
    index,summary=read(ip),read(sp)
    require(index["mode"]==summary["mode"]=="formal" and index["frozen_commit"]==FREEZE and index["git_status"]==""
            and summary["jobs_index_sha256"]==digest(ip),"A2 provenance binding mismatch")
    _,_,variants=build_variants()
    require(index["original_function_sha256"]==SOURCE_HASHES
        and index["variant_function_sha256"]=={k:source_sha(v) for k,v in variants.items()},"A2 variant source digest mismatch")
    for k,v in variants.items():
        require((dest/f"{k}_one_hop_source.py").read_text(encoding="utf-8")==v,"Saved A2 variant source mismatch")
    require(digest(ROOT/"config/lineage_policy_v2.json")==index["synthetic_lineage_policy_sha256"],"A2 synthetic policy mismatch")
    synth=index["synthetic_jobs"]
    require(len(synth)==24 and set(keyed(synth,lambda j:(j["depth"],j["scenario"])))=={
        (d,s) for d in a2.DEPTHS for s in a2.SCENARIOS},"A2 synthetic schedule mismatch")
    for j in synth:
        require(j["status"]=="verified" and j["experiment_id"]==f"depth{j['depth']}_{j['scenario']}","Incomplete A2 probe")
        case=dest/"synthetic"/j["experiment_id"]
        require(set(j["input_hashes"])=={"candidate.json","split_policy.json","truth.json"} and
                set(j["output_hashes"])=={"full.json","one_hop.json"},"A2 artifact inventory mismatch")
        verify_hashes(case,j["input_hashes"]);verify_hashes(case,j["output_hashes"])
        tables,policy,truth=a2.synthetic_case(j["depth"],j["scenario"])
        require((read(case/"candidate.json"),read(case/"split_policy.json"),read(case/"truth.json"))==
                (tables,policy,truth),"A2 declared synthetic inputs mismatch")
        for arm in ("full","one_hop"):
            report=read(case/(arm+".json"))
            counts=Counter(f["status"] for f in report["findings"])
            require(dict(counts)==report["findings_by_status"] and sum(counts.values())==report["finding_count"]
                and counts["confirmed_violation"]==report["confirmed_violation_count"]
                and counts["unverifiable"]==report["unverifiable_count"],"A2 raw finding summary inconsistent")
            require(a2.scope(report)==j[arm],"A2 saved arm summary differs from raw findings")
            if arm=="full":a2.verify_synthetic(report,truth)
    originals=keyed(index["original_jobs"],lambda j:(j["benchmark"],j["experiment_id"]))
    bindings=keyed(index["input_indexes"],lambda j:j["benchmark"])
    require(set(bindings)==set(COUNTS),"A2 original benchmark binding inventory mismatch")
    seen=set()
    for label in COUNTS:
        bundle=root/BUNDLES[label];old_index=root/RUNS[label]/"jobs_index.json"
        plan,original,meta=a2.original_indexes(label,bundle,old_index,"formal")
        for k in ("generation_index","original_jobs_index"):
            require(meta[k+"_sha256"]==bindings[label][k+"_sha256"],"A2 original index digest mismatch")
        require(len(plan["jobs"])==COUNTS[label],"A2 census schedule mismatch")
        schema=load_schema(bundle/"config/schema.json")
        verify_hashes(bundle,plan.get("immutable_hashes",plan.get("config_hashes")))
        for spec in plan["jobs"]:
            eid=spec["experiment_id"];key=(label,eid);seen.add(key);j=originals[key];o=original[eid]
            require(j["status"]=="verified" and spec["generation_status"]==o["execution_status"]=="completed"
                and j["dataset"]==spec["dataset"] and j["corruption_family"]==spec["corruption_family"],"A2 original census job mismatch")
            case=bundle/spec["directory"];verify_hashes(case,spec["input_hashes"])
            require(digest(case/"truth.json")==spec["truth_sha256"]==o["truth_sha256"]
                    and digest(Path(o["audit_path"]))==o["audit_sha256"],"A2 original truth/audit hash mismatch")
            count=a2.topology(load_manifest_bundle(case/"candidate",schema))
            require(count==j["topology"] and j["paired_audit_required"]==bool(count["declared_derivative_edges"]),
                    "A2 original topology differs")
            require(not j["paired_audit_required"],"Original contains derivative edges; separate paired A2 replay required")
    require(seen==set(originals) and len(seen)==353,"A2 census coverage mismatch")
    calculated=a2_summary(index["original_jobs"],synth)
    equal(summary,calculated,"A2 aggregate",("mode","jobs_index_sha256"))
    return dict(**calculated,artifacts=[binding(ip),binding(sp)],
                qualification="Original benchmark topology census; contribution of traversal measured on synthetic chains only.")


def original_scores(root,out,stratified):
    rows=keyed(stratified["jobs"],lambda j:(j["benchmark"],j["experiment_id"]))
    result={}
    for label,n in COUNTS.items():
        path=root/RUNS[label]/"jobs_index.json";r=evaluate_job_index(path)
        require(r["overall"]["scheduled_jobs"]==r["overall"]["valid_jobs"]==n and r["overall"]["failed_jobs"]==0,
                "Frozen evaluator incomplete: "+label)
        for j in r["jobs"]:
            p=rows[(label,j["experiment_id"])]
            require(j["truth_sha256"]==p["truth_sha256"] and j["audit_sha256"]==p["audit_sha256"] and
                    j["expected_configuration_fault"]==p["expected_positive"] and j["detected_configuration_fault"]==p["any_confirmed"],
                    "Frozen evaluator/stratified disagreement")
            for k in p["localization"]:
                require(p["localization"][k]==j[k],"Frozen evaluator localization disagreement")
        dest=out/(label+"_frozen_evaluation.json");write_json(dest,r)
        result[label]=dict(overall=r["overall"],grouped=r["grouped"],artifact=binding(dest),index=binding(path))
    return result


def check_status(status,stratified):
    rows=keyed([x for x in status["groups"] if x["invariant"]=="ALL" and x["dataset"] is None],lambda x:x["benchmark"])
    totals=keyed(stratified["benchmark_totals"],lambda x:x["benchmark"])
    require(set(rows)==set(totals)==set(COUNTS),"Status benchmark inventory mismatch")
    for label,r in rows.items():
        t=totals[label]
        require({s:r[s] for s in STATUSES}==t["status_counts"] and
                r["applicable_emitted_findings"]==t["applicable_emitted_findings"] and
                r["unverifiable_fraction"]==t["unverifiable_fraction"],"Status totals disagree: "+label)
    p=keyed(status["jobs"],lambda j:(j["benchmark"],j["experiment_id"]))
    q=keyed(stratified["jobs"],lambda j:(j["benchmark"],j["experiment_id"]))
    require(p.keys()==q.keys(),"Status job population differs")
    for key,j in p.items():
        other=q[key]
        require(j["status"]==other["status"]=="verified" and j["audit_sha256"]==other["audit_sha256"]
            and j["truth_sha256"]==other["truth_sha256"],"Status per-job binding differs")
        for inv,c in other["by_invariant"].items():
            require(c=={s:j["by_invariant"][inv][s] for s in STATUSES},"Per-invariant raw status disagreement")
    return list(rows.values())


def eeg_numeric(root):
    plan=read(root/"rcis_real_eeg_workflow_plan_v2.json")
    workflow=root/"rcis_real_eeg_workflow_v2";summary=read(workflow/"summary.json")
    saved=summary["actual_qc_measurements"];rows=[]
    require(set(saved)=={p["record_id"] for p in plan["files"]} and len(saved)==4,"EEG QC population mismatch")
    for spec in plan["files"]:
        rec=saved[spec["record_id"]]
        path=(root/"e4_real_subsets_v2/datasets/ds004504"/spec["path"] if spec["kind"]=="raw"
              else workflow/"published_inputs"/spec["path"])
        require(digest(path)==spec["source_sha256"],"EEG signal digest mismatch")
        qc=workflow/rec["qc_report"]
        require(digest(qc)==rec["qc_sha256"],"QC report digest mismatch")
        actual=eeg.eeg_measure(path)
        report=read(qc)
        require(report["record_id"]==spec["record_id"] and report["input_sha256"]==spec["source_sha256"]
                and actual=={k:rec[k] for k in actual}=={k:report[k] for k in actual},"EEG numeric recount differs")
        require(digest(path)==spec["source_sha256"],"EEG source changed during recount")
        rows.append(dict(record_id=spec["record_id"],participant_id=spec["participant_id"],kind=spec["kind"],
                         **actual,qc_report=binding(qc),signal=binding(path)))
    n=sum(r["total_numeric_samples"] for r in rows);f=sum(r["finite_numeric_samples"] for r in rows)
    return dict(files=len(rows),participants=len(plan["participants"]),total_numeric_samples=n,finite_numeric_samples=f,
                finite_sample_fraction=f/n,rows=rows,qualification="Numeric sample occurrences in four embedded arrays, not participants or model predictions.")


def claims(baselines,status,stratified,a2r,a3,a1,comp,runtime,legacy,numeric,policy):
    """Explicit manuscript-ready counts; never round away the underlying denominator."""
    groups=keyed([g for g in a1["groups"] if g["controlled_incorrect"] is None and
        g["left_available"] is None and g["right_available"] is None],lambda g:(g["level"],g["condition"]))
    require(set(groups)=={(level,c) for level in (0,25,50,75,100) for c in ("original","permuted")},"A1 level/condition inventory mismatch")
    for g in groups.values():
        require(sum(g["status_counts"].values())==g["pair_assessment_occurrences"],"A1 outcome sum mismatch")
    return dict(legacy=dict(original_verified=legacy["original"]["verified"],reproduction_verified=legacy["reproduction"]["verified"],
             exact_score_matches=legacy["comparison"]["score_exact"],families=legacy["original"]["groups"],
             disposition=legacy["disposition"]),
        formal_v2=dict(benchmarks=stratified["benchmark_totals"],by_dataset_family=stratified["by_dataset_family"],
            by_severity=stratified["by_severity"],emitted_status_counts=status),
        conventional_baseline=baselines,
        A1=dict(reviewed_pair_rows=a1["unique_reviewed_pair_rows"],reviewed_endpoint_assertions=a1["unique_reviewed_assertions"],
                groups=list(groups.values()),truth_conditioned=[g for g in a1["groups"] if g["controlled_incorrect"] is not None],
                registry_applicability=a1["dataset_registry_applicability"],
                qualification="Repeated pair-row occurrences; author-led AI-assisted record correspondence, no second independent reviewer or biological identity verification."),
        A2=a2r,A3=a3,canonicalization_policy=policy["groups"],
        real_eeg=dict(numeric=numeric,cases=comp["workflow"]["rows"],timing=runtime["workflow"]),
        external=dict(scheduled=comp["e4_scheduled"],applicable=comp["e4_applicable"],outcomes=comp["external_outcome_counts"],
            scenarios=comp["scenarios"],qualification=comp["interpretation"],timing=runtime["external"]),
        scalability=runtime["E6"])


def check_known_numbers(c):
    """Check conversation's existing headline claims, reporting disagreements honestly."""
    checks=[]
    def check(label,observed,expected):
        checks.append(dict(claim=label,observed=observed,previously_reported=expected,match=observed==expected))
    old,new=c["conventional_baseline"]["original"],c["conventional_baseline"]["enhanced"]
    for label,r,n in (("ordinary",old,160),("same canonicalization",new,200)):
        g=r["injected_faults"]
        check(label+" positive detections",[g["baseline_jobs_with_target_alert"],g["configurations"]],[n,200])
        check(label+" clean false alarms",[r["baseline_clean_false_alarms"],r["clean_controls"]],[0,100])
    g=new["injected_faults"];w=new["evidence_withheld"]
    check("Enhanced/IG target rows",[g["baseline_mutated_row_alerts"],g["proposed_confirmed_mutated_rows"],g["mutated_rows"]],[4232,4232,4232])
    check("Withheld C4 alert/confirm/abstain rows",[w["baseline_mutated_row_alerts"],w["proposed_confirmed_mutated_rows"],w["proposed_unverifiable_mutated_rows"],w["mutated_rows"]],[755,0,755,755])
    check("Configuration alert difference by family",c["conventional_baseline"]["changed_alert_configuration_counts_by_family"],{"C2":40})
    t={r["benchmark"]:r for r in c["formal_v2"]["emitted_status_counts"]}
    for label,n,d in (("E3A",151837,159349),("E3B",167733,172526)):
        check(label+" unverifiable emitted groups",[t[label]["unverifiable"],t[label]["applicable_emitted_findings"]],[n,d])
    for label,n,direct in (("E2",0,0),("E3A",120,2648),("E3B",80,2339),("E5",30,85)):
        r=next(x for x in c["formal_v2"]["benchmarks"] if x["benchmark"]==label)
        check(label+" positive configurations and net edits",[r["expected_positive_configurations"],r["target_localized_positive_configurations"],r["direct_edits"]["net_directly_affected"]],[n,n,direct])
    a=c["A1"];check("Reviewed original pairs and endpoints",[a["reviewed_pair_rows"],a["reviewed_endpoint_assertions"]],[72,140])
    for level,valid,confirmed in ((0,0,0),(25,80,35),(50,312,74),(75,804,106),(100,1440,145)):
        group=next(g for g in a["groups"] if g["level"]==level and g["condition"]=="original")
        perm=next(g for g in a["groups"] if g["level"]==level and g["condition"]=="permuted")
        check(f"A1 {level}% original valid/permuted confirmed",[group["status_counts"]["valid_relationship"],perm["status_counts"]["confirmed_violation"]],[valid,confirmed])
        check(f"A1 {level}% matched assessments",[group["expected_status_matches"],perm["expected_status_matches"]],[1440,1440])
    a=c["A2"];check("A2 original declared chain edges",sum(g["topology_count_sums"]["declared_derivative_edges"] for g in a["original_groups"]),0)
    check("A2 confirmed synthetic positives",[a["synthetic_summary"][k]["i5_positive_probes_confirmed"] for k in ("full","one_hop")],[8,3])
    check("A2 confirmed I5 overlap groups",[a["synthetic_summary"][k]["confirmed_i5_overlap_groups"] for k in ("full","one_hop")],[24,8])
    a=c["A3"]["overall"];check("A3 full/withheld configuration detections",[a[k]["confirmed_positive_configurations"] for k in ("full_reference","reference_withheld")],[50,45])
    check("A3 full-reference original matches",a["full_reference_original_exact_matches"],173)
    check("A3 full/withheld confirmed findings",[a[k]["status_counts"]["confirmed_violation"] for k in ("full_reference","reference_withheld")],[92,69])
    check("A3 withheld unverifiable fraction inputs",[a["reference_withheld"]["status_counts"]["unverifiable"],a["reference_withheld"]["applicable_emitted_findings"]],[2367,2436])
    check("A3 full/withheld localized oracle records",[a[k]["record_localization"]["tp"] for k in ("full_reference","reference_withheld")],[1345,1036])
    check("A3 lost missing-sample rule-context localizations",a["lost_missing_sample_rule_context_localizations"],15)
    check("EEG numeric samples",[c["real_eeg"]["numeric"]["total_numeric_samples"],c["real_eeg"]["numeric"]["finite_numeric_samples"]],[14928300,14928300])
    for name,expected in (("observed",[0,12,7,1]),("hash_claim_conflict",[1,12,6,1]),("split_copy",[4,12,7,1]),
                          ("coordinated_omission",[3,12,4,1]),("coordinated_omission_reference_withheld",[0,15,4,1])):
        r=next(x for x in c["real_eeg"]["cases"] if x["case"]==name)
        check("EEG "+name,[r["status_counts"][k] for k in STATUSES],expected)
    check("External applicable and scheduled",[c["external"]["applicable"],c["external"]["scheduled"]],[16,21])
    check("External localized required-metadata errors",c["external"]["outcomes"]["localized_expected_new_error"],8)
    check("Scalability schedule",c["scalability"]["status_counts"],{"verified":20,"bounded_stop":1,"not_attempted":4})
    check("I1 configurations with changed policy findings",sum(g["changed_canonical_findings"] for g in c["canonicalization_policy"] if g["dataset"] is None),45)
    check("I1 collision groups legacy/alternate",[sum(g[k] for g in c["canonicalization_policy"] if g["dataset"] is None)
        for k in ("legacy_collision_groups","alternate_collision_groups")],[525,0])
    v=c["legacy"];check("Legacy original/reproduction/exact scores",[v["original_verified"],v["reproduction_verified"],v["exact_score_matches"]],[600,600,600])
    for family,r in v["families"].items():
        check("V1 "+family,[r["expected_violation_detection_successes"],r["failure_type_correct_jobs"],r["localization_true_positives"],r["localization_false_positives"],r["affected_key_denominator"]],[100,100,11220,0,11220])
    return checks


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--outputs-root",type=Path,default=Path("outputs"))
    p.add_argument("--output-root",type=Path,required=True)
    args=p.parse_args()
    root=args.outputs_root
    out=args.output_root.resolve()
    commit,status=git_info();source_guard(commit,status,FREEZE)
    # Every source directory is a sibling of the new output directory.
    require(root.resolve() in out.parents and out.parent==root.resolve() and not out.exists(),
            "Choose a new immediate child directory of the existing outputs root")
    require(subprocess.run(["git","check-ignore","-q",str(out)]).returncode==0,
            "The new verification directory must be Git-ignored")
    out.mkdir()
    start=time.perf_counter();steps=[];data={};checks=[]
    def save(status):
        ledger=dict(status=status,frozen_commit=FREEZE,reporting_commit=commit,
            script_sha256=digest(Path(__file__)),steps=steps,previous_headline_checks=checks,
            elapsed_recount_seconds=time.perf_counter()-start,
            interpretation="Read-only numerical verification of saved experimental artifacts. Not a new detector benchmark, biological identity validation, or verification of unprovided manuscript wording.")
        if "claims" in data:ledger["claims"]=data["claims"]
        if "frozen_scores" in data:ledger["frozen_evaluations"]=data["frozen_scores"]
        tmp=out/"ledger.tmp";write_json(tmp,ledger);tmp.replace(out/"ledger.json")
    def step(name,fn):
        print("Verifying "+name+" ...",flush=True)
        try:
            result=fn()
            data[name]=result
            steps.append(dict(name=name,status="verified"))
            if isinstance(result,tuple) and len(result)==2:
                data[name]=result[0];steps[-1]["binding"]=result[1]
            print(name+": verified",flush=True)
        except Exception as exc:
            steps.append(dict(name=name,status="failed",reason=f"{type(exc).__name__}: {exc}"))
            print(name+": FAILED: "+str(exc),flush=True)
        save("in_progress")
    def run_report(name,script,extra,saved,ignore=()):
        return replay_command(out,name,script,extra,root/saved,ignore=ignore)
    def orig_flags(flag,include_bundle):
        return [v for k in COUNTS for v in ([flag,k,root/BUNDLES[k],root/RUNS[k]/"jobs_index.json"] if include_bundle
                                           else [flag,k,root/RUNS[k]/"jobs_index.json"])]
    step("baseline",lambda:baseline_recount(root,out))
    step("assessment_status",lambda:run_report("assessment_status","report_assessment_status_v2.py",
        orig_flags("--index",False),"rcis_status_recount_v2.json"))
    step("stratified",lambda:run_report("stratified","report_stratified_results_rcis_v2.py",
        orig_flags("--input",True)+[v for k in NEW for v in ("--baseline",k,root/NEW[k]/"jobs_index.json")]
        +["--pairing-index",root/"rcis_ablation_a1_v2/execution_index.json",
          "--metric-ablation-index",root/"rcis_ablation_a3_v2/jobs_index.json"],
        "rcis_stratified_results_v2.json",("git_commit","elapsed_recount_seconds")))
    step("frozen_scores",lambda:original_scores(root,out,data["stratified"]))
    step("status_crosscheck",lambda:check_status(data["assessment_status"],data["stratified"]))
    def pairing():
        a=data["stratified"]["A1_reviewed_pairing"]
        saved=root/"rcis_ablation_a1_v2_recount.json"
        equal(a,read(saved),"A1 saved pairing recount",("by_severity_and_evidence",))
        require(a["scheduled_jobs"]==a["verified_jobs"]==20 and a["failed_jobs"]==0,"A1 incomplete")
        return a,dict(saved=binding(saved),source=binding(root/"rcis_ablation_a1_v2/execution_index.json"))
    step("A1",pairing)
    def metric():
        a=data["stratified"]["A3_metric_reference"]
        require(a["scheduled"]==a["verified"]==173 and a["failed"]==0,"A3 incomplete")
        sp=root/"rcis_ablation_a3_v2/summary.json"
        return read(sp),dict(source=binding(root/"rcis_ablation_a3_v2/jobs_index.json"),saved=binding(sp))
    step("A3",metric)
    step("A2",lambda:a2_recount(root))
    step("canonicalization",lambda:run_report("canonicalization","run_canonicalization_sensitivity_rcis_v2.py",
        orig_flags("--input",True)+["--policy",ROOT/"config/canonicalization_preserve_labels_rcis_v2.json"],
        "rcis_canonicalization_sensitivity_v2.json",("git_commit",)))
    step("complementary",lambda:run_report("complementary","report_complementary_coverage_rcis_v2.py",
        ["--materialized-root",root/"e4_real_subsets_v2","--e4-plan",root/"e4_real_file_plan_v2/case_plan.json",
         "--prior-reference-root",root/"e4_real_reference_run_v2","--reference-root",root/"e4_real_reference_run_v2_retry1",
         "--fault-root",root/"e4_real_fault_run_v2","--workflow-plan",root/"rcis_real_eeg_workflow_plan_v2.json",
         "--workflow-root",root/"rcis_real_eeg_workflow_v2"],"rcis_complementary_coverage_v2.json",
        ("git_commit","elapsed_recount_seconds")))
    step("eeg_numeric",lambda:eeg_numeric(root))
    # Use the saved dependency files after reproducing them semantically. Their
    # digests were the ones recorded in the original runtime recount.
    step("runtime",lambda:run_report("runtime","report_runtime_rcis_v2.py",
        ["--e6-root",root/"e6_formal_run_v2","--stratified",root/"rcis_stratified_results_v2.json",
         "--complementary",root/"rcis_complementary_coverage_v2.json","--workflow-root",root/"rcis_real_eeg_workflow_v2"],
        "rcis_runtime_reporting_v2.json",("git_commit","recount_seconds")))
    # The legacy reporter records the supplied root spelling. Reuse exactly the
    # archived root spelling when it points at the requested input roots.
    def legacy():
        saved=root/"rcis_legacy_reconciliation_v2.json";r=read(saved)
        original=Path(r["original"]["root"]);reproduction=Path(r["reproduction"]["root"])
        require(original.resolve()==(root/"canonical_benchmark_20261021").resolve() and
                reproduction.resolve()==(root/"v1_reproduction_20261220").resolve(),"Legacy root binding mismatch")
        return replay_command(out,"legacy","reconcile_legacy_benchmark_rcis_v2.py",
            ["--original-root",original,"--reproduction-root",reproduction,
             "--reproduction-logs",root/"v1_reproduction_logs_20261220"],saved,
             ignore=("reporting_commit","elapsed_recount_seconds"))
    step("legacy",legacy)
    if all(s["status"]=="verified" for s in steps):
        try:
            data["claims"]=claims(data["baseline"],data["status_crosscheck"],data["stratified"],
                data["A2"],data["A3"],data["A1"],data["complementary"],data["runtime"],data["legacy"],
                data["eeg_numeric"],data["canonicalization"])
            checks=check_known_numbers(data["claims"])
        except Exception as exc:
            steps.append(dict(name="claim_extraction",status="failed",reason=f"{type(exc).__name__}: {exc}"))
    verdict="verified" if checks and all(x["match"] for x in checks) and all(s["status"]=="verified" for s in steps) else "requires_review"
    save(verdict)
    summary=dict(status=verdict,verified_stages=sum(s["status"]=="verified" for s in steps),
        failed_stages=[s for s in steps if s["status"]!="verified"],
        headline_claim_checks=len(checks),matching_headline_claims=sum(x["match"] for x in checks),
        mismatched_claims=[x for x in checks if not x["match"]],
        ledger=str(out/"ledger.json"),elapsed_recount_seconds=time.perf_counter()-start)
    print(json.dumps(summary,indent=2))
    return int(verdict!="verified")


if __name__=="__main__":
    raise SystemExit(main())
