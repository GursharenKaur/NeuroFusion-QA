"""Independent C4 status-set evaluation over all pair rows, including unmodified pairs."""
import argparse
import json
from collections import Counter,defaultdict
from pathlib import Path
from neurofusion_qa.clean_controls_v2 import digest,write_json


def evaluate(index_path):
    index=json.loads(index_path.read_bytes());jobs=[]
    for j in index["jobs"]:
        if j["corruption_family"]!="C4":continue
        result={"experiment_id":j["experiment_id"],"condition":j["condition"],"status":"failed"}
        try:
            if j["execution_status"]!="completed":raise ValueError(j.get("failure_reason","Execution incomplete"))
            truth_path,audit_path=Path(j["truth_path"]),Path(j["audit_path"])
            if digest(truth_path)!=j["truth_sha256"] or digest(audit_path)!=j["audit_sha256"]:
                raise ValueError("Artifact digest mismatch")
            truth=json.loads(truth_path.read_bytes());audit=json.loads(audit_path.read_bytes())
            if truth["experiment_id"]!=j["experiment_id"] or truth["evidence_condition"]!=j["condition"]:
                raise ValueError("Truth/index identity mismatch")
            expected=truth["pairing_expected_statuses"]
            e={(x["row_index"],x["record_id"]):x["status"] for x in expected}
            if len(e)!=len(expected):raise ValueError("Duplicate expected pair row")
            observed={}
            for f in audit["findings"]:
                if f["rule_id"]!="I3.cross_modal_pairing":continue
                if len(f["row_indices"])!=1 or len(f["record_ids"])!=1:raise ValueError("Unexpected pairing finding shape")
                k=(f["row_indices"][0],f["record_ids"][0])
                if k in observed:raise ValueError("Duplicate observed pair row")
                observed[k]=f["status"]
            target={(x["row_index"],x["record_id"]) for x in expected if x["targeted"]}
            result.update(status="valid",pair_rows=len(e),target_rows=len(target),exact_status_set=e==observed,
                          targeted_status_correct=sum(e[k]==observed.get(k) for k in target),
                          missing_rows=len(e.keys()-observed.keys()),unexpected_rows=len(observed.keys()-e.keys()),
                          expected_status_counts=dict(Counter(e.values())),
                          observed_status_counts=dict(Counter(observed.values())))
        except Exception as exc:result["reason"]=f"{type(exc).__name__}: {exc}"
        jobs.append(result)
    grouped=defaultdict(list)
    for j in jobs:grouped[j["condition"]].append(j)
    summaries={}
    for key,rows in grouped.items():
        valid=[j for j in rows if j["status"]=="valid"]
        n=sum(j["target_rows"] for j in valid); correct=sum(j["targeted_status_correct"] for j in valid)
        summaries[key]=dict(scheduled_jobs=len(rows),valid_jobs=len(valid),failed_jobs=len(rows)-len(valid),
                            exact_status_sets=sum(j["exact_status_set"] for j in valid),target_rows=n,
                            targeted_status_correct=correct,targeted_status_accuracy=correct/n if n else None)
    return dict(conditions=summaries,jobs=jobs)


def main():
    p=argparse.ArgumentParser();p.add_argument("--jobs-index",type=Path,required=True);p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.exists():raise FileExistsError("Choose a new output file")
    result=evaluate(a.jobs_index);write_json(a.output,result);print(json.dumps(result["conditions"],indent=2))
    return int(any(v["failed_jobs"] for v in result["conditions"].values()))


if __name__=="__main__":raise SystemExit(main())
