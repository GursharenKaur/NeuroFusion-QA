"""Generate the E2 manifest bundle and independent truth; never execute the auditor."""
import argparse
import json
import shutil
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import (build_control, design, digest, semantic_signature,
                                              scenario, write_control, write_json)
from neurofusion_qa.manifest_v2 import load_schema, validate_reference_integrity


def generate(output, schema_path, protocol_path, join_path, lineage_path, mode):
    output = Path(output)
    inputs = {"schema.json": Path(schema_path), "protocol.json": Path(protocol_path),
              "join_policy.json": Path(join_path), "lineage_policy.json": Path(lineage_path)}
    schema = load_schema(inputs["schema.json"])
    protocol = json.loads(inputs["protocol.json"].read_bytes())
    specs = design(protocol, mode)
    signatures = [semantic_signature(scenario(n,p,s)) for n,p,s in specs]
    if len(set(signatures)) != len(specs):
        raise ValueError("Design contains structurally repeated configurations")
    output.mkdir(parents=True, exist_ok=False)
    config = output/"config"
    config.mkdir()
    for name, path in inputs.items():
        shutil.copyfile(path, config/name)
    jobs = []
    group = "E2" if mode == "formal" else "development_E2"
    for (n, profile, seed), sig in zip(specs, signatures):
        eid = f"{mode}_E2_p{n}_{profile}_seed{seed}"
        jobs.append(dict(experiment_id=eid, experiment_group=group, dataset="synthetic_fixture",
                         corruption_family="clean", profile=profile, participant_count=n, seed=seed,
                         semantic_fingerprint=sig, directory=f"cases/{eid}", generation_status="scheduled"))
    index = dict(plan_version="1.0", mode=mode, config_hashes={
        "config/"+name:digest(config/name) for name in inputs}, jobs=jobs)
    index_path = output/"generation_index.json"
    write_json(index_path,index)
    for job in jobs:
        n, p, seed = (job[k] for k in ("participant_count","profile","seed"))
        try:
            control = build_control(n,p,seed,schema)
            problems = validate_reference_integrity(control["tables"],schema)
            if problems:
                raise ValueError(f"Reference structural integrity failure: {problems[:5]}")
            hashes, truth_sha = write_control(output/job["directory"],control,schema,n=n,profile=p,seed=seed,
                                             experiment_id=job["experiment_id"],mode=mode)
            job.update(generation_status="completed", input_hashes=hashes,truth_sha256=truth_sha,
                       row_counts={k:len(v) for k,v in control["tables"].items()},
                       expected_denominators=control["expected_denominators"])
        except Exception as exc:
            job.update(generation_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        write_json(index_path,index)
    result = {"mode":mode, "scheduled":len(jobs), "generated":sum(j["generation_status"]=="completed" for j in jobs),
              "failed":sum(j["generation_status"]!="completed" for j in jobs),
              "unique_structural_fingerprints":len(set(signatures)), "index":str(index_path)}
    print(json.dumps(result,indent=2))
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--mode",choices=["development","formal"],default="development")
    parser.add_argument("--schema",type=Path,default=Path("config/manifest_schema_v2.json"))
    parser.add_argument("--protocol",type=Path,default=Path("config/benchmark_protocol_v2.json"))
    parser.add_argument("--join-policy",type=Path,default=Path("config/join_policy_v2.json"))
    parser.add_argument("--lineage-policy",type=Path,default=Path("config/lineage_policy_v2.json"))
    a=parser.parse_args()
    result=generate(a.output_root,a.schema,a.protocol,a.join_policy,a.lineage_policy,a.mode)
    return int(result["failed"]>0)


if __name__=="__main__":
    raise SystemExit(main())
