"""Generate E3 C1-C3 real-inventory mutations without running the auditor."""
from __future__ import annotations
import argparse
import json
import os
import shutil
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import digest, write_json, write_tsv
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle, validate_reference_integrity
from neurofusion_qa.real_corruptions_v2 import jobs, mutate, verify_reference, SCOPE


def make_bundle(a):
    src,root=a.reference_dir.resolve(),a.output_root.resolve()
    if root==src or src in root.parents:
        raise ValueError("Output must be outside the source manifest directory")
    schema=load_schema(a.schema)
    tables=load_manifest_bundle(src,schema)
    if validate_reference_integrity(tables,schema):
        raise ValueError("Structural reference integrity failed; inspect before corruption")
    verify_reference(tables)
    protocol=json.loads(a.protocol.read_bytes())
    specs=jobs(protocol,a.mode)
    config_sources={"schema.json":a.schema,"protocol.json":a.protocol,"join_policy.json":a.join_policy,
                    "pairing_policy.json":a.pairing_policy,"lineage_policy.json":a.lineage_policy,
                    "split_policy.json":a.split_policy,"metric_policy.json":a.metric_policy,
                    "pairing_evidence.json":a.pairing_evidence}
    if a.mode=="formal" and not a.exclude_development_index:
        raise ValueError("Formal generation requires development index for signature exclusion")
    excluded=set()
    if a.exclude_development_index:
        previous=json.loads(a.exclude_development_index.read_bytes())
        excluded={j["mutation_signature"] for j in previous["jobs"] if j.get("mutation_signature")}
    source_files=[src/(t+".tsv") for t in schema["tables"]]
    source_hashes={p.name:digest(p) for p in source_files}
    root.mkdir(parents=True,exist_ok=False)
    (root/"config").mkdir()
    for name,p in config_sources.items():
        shutil.copyfile(p,root/"config"/name)
    ref=root/"reference"
    ref.mkdir()
    for p in source_files:
        shutil.copyfile(p,ref/p.name)
        if digest(ref/p.name)!=source_hashes[p.name]:
            raise ValueError("Reference changed during copy")
    config_hashes={f"config/{k}":digest(root/"config"/k) for k in config_sources}
    plan={"plan_version":"1.0","mode":a.mode,"scope":"E3_inventory_C1_C2_C3",
          "reference_source":str(src),"reference_hashes":source_hashes,"config_hashes":config_hashes,
          "review_status":"pending_second_author_review","jobs":[]}
    for d,c,s,seed,v in specs:
        eid=f"{a.mode}_E3_{d}_{c}_sev{int(round(s*100)):02d}_seed{seed}_{v}"
        plan["jobs"].append(dict(experiment_id=eid,experiment_group="E3" if a.mode=="formal" else "development_E3",
                                 dataset=d,corruption_family=c,requested_severity=s,seed=seed,
                                 requested_variant=v,generation_status="scheduled",directory=f"cases/{eid}"))
    index=root/"generation_index.json"
    def save():
        temp=index.with_suffix(".tmp")
        write_json(temp,plan)
        os.replace(temp,index)
    save()
    seen=set(excluded)
    for j in plan["jobs"]:
        try:
            record=None
            retries=[]
            # A deterministic, predeclared retry sequence only for collision of
            # mutation signatures. It never uses audit results to select jobs.
            for trial in range(100):
                effective=j["seed"]+1000003*trial
                m,meta=mutate(tables,j["dataset"],j["corruption_family"],j["requested_severity"],
                              effective,j["requested_variant"])
                retries.append({"effective_seed":effective,"signature":meta["mutation_signature"],
                                "duplicate":meta["mutation_signature"] in seen})
                if meta["mutation_signature"] not in seen:
                    record=(m,meta,effective)
                    break
            j["sampling_attempts"]=retries
            if record is None:
                raise ValueError("Could not generate unused mutation signature in 100 attempts")
            m,meta,effective=record
            seen.add(meta["mutation_signature"])
            case=root/j["directory"]
            candidate=case/"candidate"
            candidate.mkdir(parents=True)
            for t,rows in m.tables.items():
                write_tsv(candidate/(t+".tsv"),schema["tables"][t]["columns"],rows)
            hashes={f"candidate/{t}.tsv":digest(candidate/(t+".tsv")) for t in m.tables}
            truth=dict(truth_version="1.0",experiment_id=j["experiment_id"],experiment_group=j["experiment_group"],
                       dataset=j["dataset"],dataset_version=SCOPE[j["dataset"]][1],corruption_family=j["corruption_family"],
                       seed=j["seed"],effective_seed=effective,requested_severity=j["requested_severity"],
                       **meta,clean_control=False,families_required=["I1","I2","I3","I4","I5","I6"],
                       unverifiable_expected_complete=False,expected_findings=m.expected,mutations=m.changes,
                       reference_hashes=source_hashes,input_hashes=hashes,policy_hashes=config_hashes,
                       independent_review_status="pending_second_author_review",
                       expectation_scope="injected confirmed violations; reference warnings and unknown outcomes not exhaustively labelled")
            write_json(case/"truth.json",truth)
            j.update(generation_status="completed",input_hashes=hashes,truth_sha256=digest(case/"truth.json"),
                     expected_confirmed_findings=len(m.expected),effective_seed=effective,**meta)
        except Exception as exc:
            j.update(generation_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        save()
    if any(digest(p)!=source_hashes[p.name] for p in source_files):
        raise RuntimeError("Source manifests changed during generation; preserve and invalidate run")
    count=sum(j["generation_status"]=="completed" for j in plan["jobs"])
    summary={"mode":a.mode,"scheduled":len(specs),"generated":count,"failed":len(specs)-count,
             "distinct_mutation_signatures":len(seen-excluded),"index":str(index)}
    print(json.dumps(summary,indent=2))
    return int(count!=len(specs))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--reference-dir",type=Path,required=True)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--mode",choices=["development","formal"],default="development")
    parser.add_argument("--exclude-development-index",type=Path)
    for key in ("schema","protocol","join-policy","pairing-policy","lineage-policy","split-policy","metric-policy"):
        filename={"schema":"manifest_schema_v2.json","protocol":"benchmark_protocol_v2.json"}.get(key,key.replace("-","_")+"_v2.json")
        parser.add_argument("--"+key,type=Path,default=Path("config")/filename)
    parser.add_argument("--pairing-evidence",type=Path,required=True)
    return make_bundle(parser.parse_args())


if __name__=="__main__":
    raise SystemExit(main())
