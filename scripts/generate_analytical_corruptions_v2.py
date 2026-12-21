"""Generate E3 C4-C6 artifacts from the real-derived evaluation fixture."""
from __future__ import annotations
import argparse
import csv
import json
import os
import shutil
from datetime import date
from pathlib import Path

from neurofusion_qa.analytical_corruptions_v2 import (design,permutation,pairing_truth,reviewed_pairs,
                                                     split_mutation,metric_mutation,FAMILIES)
from neurofusion_qa.clean_controls_v2 import digest,write_json,write_tsv
from neurofusion_qa.manifest_v2 import load_schema,load_manifest_bundle,validate_reference_integrity
from neurofusion_qa.real_corruptions_v2 import SCOPE


def read(p):return json.loads(Path(p).read_bytes())


def read_predictions(path):
    with path.open(encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f,delimiter="\t"); cols=reader.fieldnames or []
        rows=list(reader)
    expected={"prediction_id","metric_id","population_id","analysis_id","participant_record_key",
              "sample_id","evaluation_folds","evidence_origin"}
    if set(cols)!=expected or len(cols)!=len(expected) or any(None in r or None in r.values() for r in rows):
        raise ValueError("Unexpected prediction membership representation")
    return cols,rows


def validate_review(path,evidence_path,evidence):
    if not path:return None
    r=read(path)
    if r.get("review_version")!="1.0" or r.get("evidence_sha256")!=digest(evidence_path):
        raise ValueError("Review must bind the exact evidence bytes")
    for k in ("reviewer","review_date","review_method"):
        if not isinstance(r.get(k),str) or not r[k].strip():
            raise ValueError(f"Missing review field {k}")
    date.fromisoformat(r["review_date"])
    if "synthetic" in r["review_method"].lower() or "synthetic" in r["reviewer"].lower():
        raise ValueError("Synthetic authority cannot approve real dataset assertions")
    ids=r.get("approved_assertion_ids")
    if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids) or not set(ids)<={x["assertion_id"] for x in evidence["assertions"]}:
        raise ValueError("Explicit nonempty approved assertion IDs required")
    return r


def generate(a):
    source=a.fixture_dir.resolve(); reference=a.metric_reference_dir.resolve(); root=a.output_root.resolve()
    if root in (source,reference) or source in root.parents or reference in root.parents:
        raise ValueError("Output cannot be inside reference or fixture")
    schema=load_schema(a.schema); tables=load_manifest_bundle(source,schema)
    if validate_reference_integrity(tables,schema):
        raise ValueError("Candidate reference fixture fails structural integrity")
    if {(r["dataset_namespace"],r["dataset_version"]) for r in tables["dataset_registry"]}!=set(SCOPE.values()):
        raise ValueError("Expected the two pinned dataset scopes")
    metadata=read(source/"metric_fixture_metadata.json")
    if metadata["real_predictions"] is not False or metadata["model_trained"] is not False:
        raise ValueError("Expected generated fixture, not real predictions")
    if metadata["metric_policy_sha256"]!=digest(a.metric_policy):
        raise ValueError("Metric policy differs from fixture generation")
    for name,sha in metadata["generated_file_hashes"].items():
        if digest(source/name)!=sha:raise ValueError(f"Generated fixture changed: {name}")
    for name,sha in metadata["independent_reference_hashes"].items():
        if digest(reference/name)!=sha or digest(source/name)!=sha:
            raise ValueError(f"Reference selection differs from fixture construction: {name}")
    pred_columns,pred=read_predictions(source/"prediction_membership.tsv")
    evidence=read(a.pairing_evidence)
    if a.pairing_review and a.withheld_only:
        raise ValueError("Choose reviewed matched conditions or withheld-only, not both")
    review=validate_review(a.pairing_review,a.pairing_evidence,evidence)
    eligible=reviewed_pairs(tables,evidence,review) if review else None
    if a.mode=="formal" and (not a.exclude_development_index or (not review and not a.withheld_only)):
        raise ValueError("Formal generation requires development exclusion plus reviewed evidence or explicit withheld-only limitation")
    excluded=set()
    if a.exclude_development_index:
        excluded={j["mutation_signature"] for j in read(a.exclude_development_index)["jobs"] if j.get("mutation_signature")}
    inputs={"schema.json":a.schema,"protocol.json":a.protocol,"join_policy.json":a.join_policy,
            "pairing_policy.json":a.pairing_policy,"lineage_policy.json":a.lineage_policy,
            "split_policy.json":a.split_policy,"metric_policy.json":a.metric_policy,"pairing_evidence.json":a.pairing_evidence}
    if review:inputs["pairing_review.json"]=a.pairing_review
    root.mkdir(parents=True,exist_ok=False)
    (root/"config").mkdir()
    for name,p in inputs.items():shutil.copyfile(p,root/"config"/name)
    ref=root/"metric_reference";ref.mkdir()
    for name in metadata["independent_reference_hashes"]:shutil.copyfile(reference/name,ref/name)
    if (reference/"fixture_metadata.json").is_file():
        shutil.copyfile(reference/"fixture_metadata.json",ref/"fixture_metadata.json")
    pristine=root/"pristine";pristine.mkdir()
    for name in [t+".tsv" for t in schema["tables"]]+["prediction_membership.tsv","metric_fixture_metadata.json"]:
        shutil.copyfile(source/name,pristine/name)
    hashes={p.relative_to(root).as_posix():digest(p) for folder in (root/"config",ref,pristine) for p in folder.iterdir()}
    source_hashes={p.name:digest(p) for p in pristine.iterdir()}
    if any(digest(source/k)!=v for k,v in source_hashes.items()):raise ValueError("Fixture changed while copying")
    plan=dict(plan_version="1.0",scope="E3_C4_C5_C6",mode=a.mode,immutable_hashes=hashes,
              reference_hashes=metadata["independent_reference_hashes"],review_status="external_review_supplied" if review else "no_approved_real_evidence",
              jobs=[],underlying_design_count=0)
    specs=design(read(a.protocol),a.mode); plan["underlying_design_count"]=len(specs)
    for d,c,s,seed,v in specs:
        conditions=["withheld","reviewed"] if c=="C4" and review else ["withheld"] if c=="C4" else ["unreviewed_context"]
        for condition in conditions:
            sev="special" if s is None else f"{int(round(s*100)):02d}"
            eid=f"{a.mode}_E3_{d}_{c}_sev{sev}_seed{seed}_{v}_{condition}"
            group=f"{'development_' if a.mode=='development' else ''}E3_{'C4_'+condition if c=='C4' else 'analytical'}"
            plan["jobs"].append(dict(experiment_id=eid,experiment_group=group,dataset=d,corruption_family=c,
              requested_severity=s,seed=seed,variant=v,condition=condition,generation_status="scheduled",directory=f"cases/{eid}"))
    index=root/"generation_index.json"
    def save():
        temp=index.with_suffix(".tmp");write_json(temp,plan);os.replace(temp,index)
    save()
    seen=set(excluded); last_key=None; record=None
    sp=read(a.split_policy);lp=read(a.lineage_policy);mp=read(a.metric_policy)
    for j in plan["jobs"]:
        d,c,s,seed,v=(j[k] for k in ("dataset","corruption_family","requested_severity","seed","variant"))
        key=(d,c,s,seed,v)
        try:
            if key!=last_key or record is None:
                attempts=[];record=None
                for trial in range(100):
                    effective=seed+1000003*trial
                    if c=="C4":case,meta=permutation(tables,pred,s,effective,eligible)
                    elif c=="C5":case,meta=split_mutation(tables,pred,d,s,effective,v,sp,lp)
                    else:case,meta=metric_mutation(tables,pred,d,s,effective,v,mp)
                    signature=meta["mutation_signature"]
                    attempts.append(dict(effective_seed=effective,signature=signature,duplicate=signature in seen))
                    if signature not in seen:
                        record=(case,meta,effective,attempts);seen.add(signature);break
                if record is None:raise ValueError("No unused mutation signature after 100 deterministic attempts")
                last_key=key
            case,meta,effective,attempts=record
            j["sampling_attempts"]=attempts
            if c=="C4":case=pairing_truth(case,j["condition"],evidence,review)
            folder=root/j["directory"];candidate=folder/"candidate";candidate.mkdir(parents=True)
            for name,definition in schema["tables"].items():
                write_tsv(candidate/(name+".tsv"),definition["columns"],case.tables[name])
            write_tsv(candidate/"prediction_membership.tsv",pred_columns,case.tables["prediction_membership"])
            candidate_hashes={p.relative_to(folder).as_posix():digest(p) for p in candidate.iterdir()}
            truth=dict(truth_version="1.0",experiment_id=j["experiment_id"],experiment_group=j["experiment_group"],
                       dataset=d,dataset_version=SCOPE[d][1],corruption_family=c,seed=seed,effective_seed=effective,
                       requested_severity=s,**meta,evidence_condition=j["condition"],clean_control=False,
                       families_required=FAMILIES,unverifiable_expected_complete=False,
                       expected_findings=case.expected,pairing_expected_statuses=case.pair_statuses,
                       mutations=case.changes,immutable_hashes=hashes,input_hashes=candidate_hashes,
                       independent_review_status="pending_second_author_mutation_review",
                       analytical_data_origin="generated_split_and_metric_membership_fixtures_not_real_predictions")
            write_json(folder/"truth.json",truth)
            j.update(generation_status="completed",**meta,effective_seed=effective,input_hashes=candidate_hashes,
                     truth_sha256=digest(folder/"truth.json"),
                     expected_confirmed_findings=sum(f["status"]=="confirmed_violation" for f in case.expected))
        except Exception as exc:
            j.update(generation_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        save()
    if any(digest(source/k)!=v for k,v in source_hashes.items()):raise RuntimeError("Source fixture changed during generation")
    if any(digest(reference/k)!=v for k,v in metadata["independent_reference_hashes"].items()):
        raise RuntimeError("Independent reference changed during generation")
    done=sum(j["generation_status"]=="completed" for j in plan["jobs"])
    print(json.dumps(dict(mode=a.mode,scheduled=len(plan["jobs"]),generated=done,failed=len(plan["jobs"])-done,
                         distinct_mutations=len(seen-excluded),paired_reviewed_condition=bool(review),index=str(index)),indent=2))
    return int(done!=len(plan["jobs"]))


def main():
    p=argparse.ArgumentParser()
    for k in ("fixture-dir","metric-reference-dir","output-root","pairing-evidence"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--pairing-review",type=Path)
    p.add_argument("--withheld-only",action="store_true")
    p.add_argument("--exclude-development-index",type=Path)
    p.add_argument("--mode",choices=["development","formal"],default="development")
    for key in ("schema","protocol","join-policy","pairing-policy","lineage-policy","split-policy","metric-policy"):
        name={"schema":"manifest_schema_v2.json","protocol":"benchmark_protocol_v2.json"}.get(key,key.replace("-","_")+"_v2.json")
        p.add_argument("--"+key,type=Path,default=Path("config")/name)
    return generate(p.parse_args())


if __name__=="__main__":raise SystemExit(main())
