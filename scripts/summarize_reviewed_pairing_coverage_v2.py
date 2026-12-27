"""Recompute reviewed-pairing evidence-availability results from saved hash-bound reports."""
from __future__ import annotations
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from neurofusion_qa.clean_controls_v2 import digest, write_json
try:
    from scripts.run_reviewed_pairing_coverage_v2 import LEVELS, SEVERITIES, SEEDS, expected_status
except ModuleNotFoundError:
    from run_reviewed_pairing_coverage_v2 import LEVELS, SEVERITIES, SEEDS, expected_status

STATUSES=("valid_relationship","confirmed_violation","unverifiable","not_applicable")


def inspect_rows(artifact, condition, level, cohort, ids, expected_wrong_count):
    if artifact["condition"]!=condition or artifact["requested_availability_percent"]!=level:
        raise ValueError("Condition binding mismatch")
    rows=artifact["pair_assessments"]
    if len(rows)!=len(cohort) or {r["row_index"] for r in rows}!=set(cohort) or len({r["pair_id"] for r in rows})!=len(rows):
        raise ValueError("Reviewed pair population mismatch")
    available=artifact["supplied_assertion_ids"]
    if (len(set(available))!=len(available) or not set(available)<=set(ids)
        or artifact["supplied_assertions"]!=len(available) or artifact["total_reviewed_cohort_assertions"]!=len(ids)
        or len(available)!=len(ids)*level//100):
        raise ValueError("Assertion mask count or membership mismatch")
    if sum(r["controlled_incorrect"] for r in rows)!=expected_wrong_count:
        raise ValueError("Actual mutated reviewed-pair count mismatch")
    counts=Counter()
    for row in rows:
        if any(type(row[key]) is not bool for key in ("controlled_incorrect","left_available","right_available")):
            raise ValueError("Invalid Boolean pairing assessment")
        exp=expected_status(row["controlled_incorrect"],row["left_available"],row["right_available"])
        if row["expected"]!=exp or row["observed"] not in STATUSES:
            raise ValueError("Unexpected assessment status contract")
        counts[row["observed"]]+=1
    if dict(artifact["observed_counts"])!={s:counts[s] for s in STATUSES} or artifact["correct_statuses"]!=sum(r["expected"]==r["observed"] for r in rows):
        raise ValueError("Saved report counts disagree with pair rows")
    return rows


def summarize(index_path):
    index_path=Path(index_path);index=json.loads(index_path.read_bytes())
    if index.get("design")!="reviewed_C4_coverage_v2" or index["levels"]!=list(LEVELS) or index["severities"]!=list(SEVERITIES) or index["seeds"]!=list(SEEDS):
        raise ValueError("Unexpected design")
    if len(index["jobs"])!=len(SEVERITIES)*len(SEEDS) or {(j["requested_severity"],j["seed"]) for j in index["jobs"]}!={(s,r) for s in SEVERITIES for r in SEEDS}:
        raise ValueError("Invalid scheduled job population")
    root=index_path.parent
    for path,sha in index["input_hashes"].items():
        if digest(Path(path))!=sha: raise ValueError("Original evaluation input hash mismatch: "+path)
    groups=defaultdict(Counter); applicability=defaultdict(Counter); invalid=[]; verified=0; per_job=[]
    for job in index["jobs"]:
        sev,seed=job["requested_severity"],job["seed"]
        if job["status"]!="completed":
            invalid.append(dict(severity=sev,seed=seed,reason=job.get("reason","incomplete")));continue
        try:
            conditions=job["conditions"]
            if len(conditions)!=2*len(LEVELS) or {(c["condition"],c["level"]) for c in conditions}!={(c,l) for c in ("original","permuted") for l in LEVELS}:
                raise ValueError("Missing or duplicate conditions")
            mutation_path=root/f"sev{int(sev*100):02d}_seed{seed}_mutations.json"
            if digest(mutation_path)!=job["mutation_sha256"]: raise ValueError("Mutation artifact hash mismatch")
            mutations=json.loads(mutation_path.read_bytes())
            by_index={m["row_index"]:m for m in mutations}
            if len(by_index)!=len(mutations) or len(mutations)!=job["meta"]["actual_affected_count"]:
                raise ValueError("Mutation population mismatch")
            for m in mutations:
                b,a=m["before"],m["after"]
                if m["table"]!="pairings" or m["operation"]!="modify" or set(b)!=set(a) or [k for k in b if b[k]!=a[k]]!=["right_acquisition_id"]:
                    raise ValueError("Mutation is not a right-endpoint-only exchange")
            if not set(by_index)<=set(index["reviewed_pair_indices"]):
                raise ValueError("Permutation outside the reviewed cohort")
            staged=[]; masks={}
            for c in conditions:
                path=root/c["report"]
                if path.parent.resolve()!=root.resolve() or digest(path)!=c["sha256"]:
                    raise ValueError("Report hash mismatch")
                a=json.loads(path.read_bytes())
                rows=inspect_rows(a,c["condition"],c["level"],index["reviewed_pair_indices"],
                    index["approved_cohort_assertion_ids"],job["meta"]["actual_affected_count"] if c["condition"]=="permuted" else 0)
                mask=set(a["supplied_assertion_ids"])
                if c["level"] in masks and masks[c["level"]]!=mask:
                    raise ValueError("Original/permuted masks differ")
                masks[c["level"]]=mask
                # Reconcile availability flags against original full findings with
                # reviewed assertion IDs where supplied, and exact observed status.
                findings={f["row_indices"][0]:f for f in a["full_i3_findings"] if f["rule_id"]=="I3.cross_modal_pairing"}
                for r in rows:
                    f=findings[r["row_index"]]
                    if f["record_ids"]!=[r["pair_id"]] or f["status"]!=r["observed"]:
                        raise ValueError("Pair/report finding mismatch")
                    changed=by_index.get(r["row_index"])
                    if r["controlled_incorrect"] != (changed is not None and c["condition"]=="permuted"):
                        raise ValueError("Controlled truth flag disagrees with mutation artifact")
                    if changed is not None:
                        expected=changed["after" if c["condition"]=="permuted" else "before"]
                        if any(f["evidence"][k]!=expected[k] for k in ("left_acquisition_id","right_acquisition_id")) or r["pair_id"]!=expected["pair_id"]:
                            raise ValueError("Audited endpoint identity disagrees with mutation artifact")
                    for side in ("left","right"):
                        if f["evidence"]["identity_evidence"][side]["reviewed"]!=r[side+"_available"]:
                            raise ValueError("Evidence availability/finding mismatch")
                registry=Counter(f["status"] for f in a["full_i3_findings"] if f["rule_id"]=="I3.dataset_applicability")
                if dict(registry)!=a["dataset_applicability_counts"]:
                    raise ValueError("Registry applicability counts disagree")
                staged.append((c,a,rows,registry))
            if any(not masks[a]<=masks[b] for a,b in zip(LEVELS,LEVELS[1:])):
                raise ValueError("Assertion masks are not nested")
        except Exception as exc:
            invalid.append(dict(severity=sev,seed=seed,reason=f"{type(exc).__name__}: {exc}"));continue
        verified+=1
        for c,a,rows,registry in staged:
            level,condition=c["level"],c["condition"]
            applicability[(level,condition)].update(registry)
            by_truth={}
            for wrong in (False,True):
                subset=[r for r in rows if r["controlled_incorrect"]==wrong]
                sc=Counter(r["observed"] for r in subset)
                by_truth["incorrect" if wrong else "correct"]=dict(n=len(subset),status_counts={s:sc[s] for s in STATUSES})
            per_job.append(dict(requested_severity=sev,seed=seed,effective_seed=job["effective_seed"],
                actual_affected_pairs=job["meta"]["actual_affected_count"] if condition=="permuted" else 0,
                eligible_pairs=job["meta"]["eligible_count"],actual_corruption_fraction=job["meta"]["actual_severity"] if condition=="permuted" else 0,
                dataset="ds004796",corruption_family="C4",condition=condition,level=level,
                supplied_assertions=a["supplied_assertions"],total_reviewed_assertions=a["total_reviewed_cohort_assertions"],
                correct_incorrect=by_truth))
            for row in rows:
                # Keep real correctness, evidence condition and observed outcome distinct.
                key=(level,condition,row["controlled_incorrect"],row["left_available"],row["right_available"])
                for k in (key,(level,condition,row["controlled_incorrect"],None,None),
                          (level,condition,None,None,None)):
                    g=groups[k];g[row["observed"]]+=1;g["expected_match"]+=int(row["expected"]==row["observed"])
    result=[]
    for k,g in sorted(groups.items(), key=lambda z:str(z[0])):
        total=sum(g[s] for s in STATUSES); eligible=total-g["not_applicable"]
        result.append(dict(level=k[0],condition=k[1],controlled_incorrect=k[2],left_available=k[3],right_available=k[4],
            pair_assessment_occurrences=total,expected_status_matches=g["expected_match"],
            status_counts={s:g[s] for s in STATUSES},
            decided_fraction=(g["valid_relationship"]+g["confirmed_violation"])/eligible if eligible else None))
    return dict(scheduled_jobs=len(index["jobs"]),verified_jobs=verified,failed_jobs=len(invalid),failures=invalid,
                unique_reviewed_pair_rows=len(index["reviewed_pair_indices"]),unique_reviewed_assertions=len(index["approved_cohort_assertion_ids"]),
                original_execution_index_sha256=digest(index_path),groups=result,per_job_conditions=per_job,
                dataset_registry_applicability=[dict(level=k[0],condition=k[1],counts=dict(g)) for k,g in sorted(applicability.items())],
                unit="reviewed pair-row occurrences across repeated matched assessments; registry applicability reported separately")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--index",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args();result=summarize(a.index)
    if a.output.exists():raise ValueError("Choose a new output file; do not overwrite prior reports")
    write_json(a.output,result)
    print(json.dumps({k:v for k,v in result.items() if k not in ("groups","dataset_registry_applicability","per_job_conditions")},indent=2))
    return int(result["failed_jobs"]!=0)


if __name__=="__main__":
    raise SystemExit(main())
