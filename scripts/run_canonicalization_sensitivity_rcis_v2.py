"""Compare a predeclared canonicalization policy against saved formal I1 reports.

No mutation, new ground truth, replacement audit or automatic selection of a
favorable policy. A policy-dependent change is not a false positive/negative.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
import subprocess

from neurofusion_qa.canonical_policy_rcis_v2 import (CANONICAL_RULES, LEGACY, CanonicalPolicy,
    audit_identity_with_policy, load_policy)
from neurofusion_qa.clean_controls_v2 import digest, write_json
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle
from neurofusion_qa import identity_v2, canonical_policy_rcis_v2

try:
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard, canonical, read
    from scripts.run_provenance_ablation_v2 import original_indexes
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
except ModuleNotFoundError:
    from run_metric_reference_ablation_v2 import FREEZE, source_guard, canonical, read
    from run_provenance_ablation_v2 import original_indexes
    from run_clean_controls_v2 import git_info, verify_hashes

LABELS = {"E2","E3A","E3B","E5"}


def ordered_findings(rows):
    return sorted(canonical(r) for r in rows)


def serialize(findings):
    return [asdict(f) for f in findings]


def compare(tables, original, alternate):
    """Actual saved I1 equivalence is a precondition for sensitivity results."""
    if "I1" not in original["families_executed"]:
        raise ValueError("Saved report did not execute I1")
    saved = [f for f in original["findings"] if f["invariant"]=="I1"]
    first = serialize(audit_identity_with_policy(tables, CanonicalPolicy(LEGACY, ())))
    second = serialize(audit_identity_with_policy(tables, alternate))
    if ordered_findings(saved) != ordered_findings(first):
        raise ValueError("Legacy I1 does not reproduce exact saved findings")
    if ordered_findings([f for f in first if f["rule_id"] not in CANONICAL_RULES]) != ordered_findings(
            [f for f in second if f["rule_id"] not in CANONICAL_RULES]):
        raise ValueError("Alternate changed non-canonical I1 findings")
    def details(rows):
        canonical_rows = [f for f in rows if f["rule_id"] in CANONICAL_RULES]
        collisions = [f for f in canonical_rows if f["rule_id"]=="I1.canonicalization_collision"]
        return dict(collision_groups=len(collisions), collision_participant_rows=len({i for f in collisions for i in f["row_indices"]}),
                    invalid_canonical_groups=sum(f["rule_id"]=="I1.invalid_canonical_identifier" for f in canonical_rows),
                    canonical_findings=canonical_rows, i1_status_counts=dict(Counter(f["status"] for f in rows)))
    return dict(legacy_reproduced=True, noncanonical_unchanged=True, legacy=details(first),
                alternate=details(second), canonical_findings_changed=ordered_findings(
                    [f for f in first if f["rule_id"] in CANONICAL_RULES]) != ordered_findings(
                    [f for f in second if f["rule_id"] in CANONICAL_RULES]))


def inspect_job(bundle, plan, spec, old, alternate):
    case=bundle/spec["directory"]
    if spec["generation_status"]!="completed" or old["execution_status"]!="completed":
        raise ValueError("Original job incomplete")
    for k in ("experiment_id","experiment_group","dataset","corruption_family"):
        if old[k]!=spec[k]: raise ValueError("Original job identity mismatch: "+k)
    truth=case/"truth.json"
    if Path(old["truth_path"]).resolve()!=truth.resolve():
        raise ValueError("Original truth path mismatch")
    hashes=plan.get("immutable_hashes",plan.get("config_hashes"))
    if not hashes or not spec.get("input_hashes"):raise ValueError("Missing immutable inputs")
    audit=Path(old["audit_path"])
    def verify():
        verify_hashes(bundle,hashes); verify_hashes(case,spec["input_hashes"])
        if digest(truth)!=spec["truth_sha256"] or digest(truth)!=old["truth_sha256"]:
            raise ValueError("Truth hash mismatch")
        if digest(audit)!=old["audit_sha256"]:raise ValueError("Original audit hash mismatch")
    verify()
    t=load_manifest_bundle(case/"candidate",load_schema(bundle/"config/schema.json"))
    row=compare(t,read(audit),alternate)
    verify()
    return dict(**row,original_audit_sha256=old["audit_sha256"],truth_sha256=old["truth_sha256"])


def summarize(jobs):
    groups=defaultdict(Counter)
    for row in jobs:
        for key in ((row["benchmark"],None,None,None),
                    (row["benchmark"],row["dataset"],row["family"],row["requested_severity"])):
            c=groups[key];c["scheduled"]+=1
            if row["status"]!="verified":
                c["failed"]+=1;continue
            c["verified"]+=1;c["changed_canonical_findings"]+=int(row["canonical_findings_changed"])
            for policy in ("legacy","alternate"):
                for metric in ("collision_groups","collision_participant_rows","invalid_canonical_groups"):
                    c[policy+"_"+metric]+=row[policy][metric]
    fields=("scheduled","verified","failed","changed_canonical_findings",
            "legacy_collision_groups","legacy_collision_participant_rows","legacy_invalid_canonical_groups",
            "alternate_collision_groups","alternate_collision_participant_rows","alternate_invalid_canonical_groups")
    return [dict(benchmark=k[0],dataset=k[1],family=k[2],requested_severity=k[3],**{field:v[field] for field in fields})
            for k,v in sorted(groups.items(),key=lambda x:str(x[0]))]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",action="append",nargs=3,metavar=("BENCHMARK","BUNDLE","JOBS_INDEX"),required=True)
    p.add_argument("--policy",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if {i[0] for i in a.input}!=LABELS or len(a.input)!=4:raise ValueError("Provide each of E2,E3A,E3B,E5 once")
    commit,status=git_info();source_guard(commit,status,FREEZE)
    repo=Path(identity_v2.__file__).resolve().parent
    expected=Path(subprocess.check_output(["git","rev-parse","--show-toplevel"],text=True).strip()).resolve()/"src/neurofusion_qa"
    if repo!=expected or repo!=Path(canonical_policy_rcis_v2.__file__).resolve().parent:
        raise ValueError("Imported adapter and frozen identity source must share the repository package")
    alt,sha=load_policy(a.policy)
    out=a.output.resolve()
    roots=[Path(x).resolve() for _, b, i in a.input for x in (b,Path(i).parent)]
    if out.exists() or any(out==r or r in out.parents for r in roots):
        raise ValueError("Choose unused output outside original artifact roots")
    jobs=[];bindings=[]
    for label,bundle,index in a.input:
        bundle,index=Path(bundle).resolve(),Path(index).resolve()
        plan,originals,meta=original_indexes(label,bundle,index,"formal")
        bindings.append(meta)
        for spec in plan["jobs"]:
            row=dict(benchmark=label,experiment_id=spec["experiment_id"],dataset=spec["dataset"],
                     family=spec["corruption_family"],requested_severity=spec.get("requested_severity"))
            try:
                row.update(inspect_job(bundle,plan,spec,originals[spec["experiment_id"]],alt),status="verified")
            except Exception as exc:
                row.update(status="failed",reason=f"{type(exc).__name__}: {exc}")
            jobs.append(row)
        print(f"{label}: {sum(r['benchmark']==label and r['status']=='verified' for r in jobs)} verified",flush=True)
    if digest(a.policy)!=sha:raise ValueError("Alternate policy changed during evaluation")
    for meta in bindings:
        for name in ("generation_index","original_jobs_index"):
            if digest(Path(meta[name+"_path"]))!=meta[name+"_sha256"]:raise ValueError("Original index changed during evaluation")
    summary=dict(assessment_unit="configuration; participant row occurrences across repeated configurations, not distinct people",
        interpretation="Policy-dependent differences, not relabelled detection accuracy or biological equivalence",
        frozen_commit=FREEZE,git_commit=commit,alternate_policy_sha256=sha,alternate_policy=read(a.policy),
        index_bindings=bindings,scheduled=len(jobs),verified=sum(r["status"]=="verified" for r in jobs),
        failed=sum(r["status"]!="verified" for r in jobs),groups=summarize(jobs),jobs=jobs)
    write_json(out,summary)
    print(canonical({k:v for k,v in summary.items() if k not in ("jobs","groups","index_bindings","alternate_policy")}))
    return int(summary["failed"]!=0)


if __name__=="__main__":
    raise SystemExit(main())
