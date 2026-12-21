"""E5: independently specify combined faults on structurally distinct synthetic graphs."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import shutil
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import (
    ANALYSIS, FAMILIES, ROLE, build_control, digest, encode, scenario,
    semantic_signature, stable, write_control, write_json, write_tsv,
)
from neurofusion_qa.manifest_v2 import load_schema, validate_reference_integrity

FREEZE = "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee"
GROUPS = (
    ("C1+C3", "optional_modalities"),
    ("C2+C3", "optional_modalities"),
    ("C3+C4", "balanced_multimodal"),
    ("C5+C6", "multiple_derivatives"),
    ("C5+C6_coordinated_omission", "repeated_acquisitions"),
    ("C3+C5+withheld_source_evidence", "independent_namespaces"),
)
CLEAN_PROFILES = ("optional_modalities", "repeated_acquisitions", "independent_namespaces")
POS, UNKNOWN = "confirmed_violation", "unverifiable"


def design(mode, protocol):
    if mode not in {"formal", "development"}:
        raise ValueError("Unknown mode")
    start = protocol["E5"]["seed_start"] if mode == "formal" else 11001
    repeats = 5 if mode == "formal" else 1
    def participant_count(i):
        if mode == "development":
            return 54 + i
        # Minimal pre-audit correction to ensure disjoint counts.
        return {32: 63, 54: 65}.get(22 + i, 22 + i)

    specs = []
    for group, profile in GROUPS:
        for _ in range(repeats):
            i = len(specs)
            specs.append((group, profile, participant_count(i), start + i))
    for profile in CLEAN_PROFILES:
        i = len(specs)
        specs.append(("clean", profile, participant_count(i), start + i))
    if mode == "formal" and repeats * len(GROUPS) < protocol["E5"]["minimum_distinct_combined_fault_configurations"]:
        raise ValueError("Design does not meet protocol minimum")
    return specs


def mutate(control, group, seed):
    """Ground truth is defined by edit intent and original rows, not audit output."""
    t = control["tables"]
    rng = random.Random(seed)
    expected, edits = [], []

    def finding(rule, table, ids, indices, evidence=None, status=POS):
        expected.append(dict(invariant=rule.split(".")[0], rule_id=rule, status=status,
                             table=table, record_ids=ids, row_indices=indices, evidence=evidence or {}))

    def change(table, i, field, value):
        rows = control["predictions"] if table == "prediction_membership" else t[table]
        before = rows[i][field]
        if before == value:
            raise ValueError("No-op mutation")
        edits.append(dict(table=table, row=i, field=field, before=before, after=value))
        rows[i][field] = value

    def append(table, row):
        i = len(t[table])
        t[table].append(dict(row))
        edits.append(dict(table=table, row=i, before=None, after=dict(row)))
        return i

    def duplicate_anchor():
        rows = t["acquisition_files"]
        i = rng.randrange(len(rows))
        row = rows[i]
        j = append("acquisition_files", row)
        a, b = row["acquisition_id"], row["file_ref_id"]
        for relationship in ("acquisition_file", "acquisition_anchor"):
            finding("I2.duplicate_relationship", "acquisition_files", [encode([a,b])]*2,
                    [i,j], dict(relationship=relationship,left=a,right=b))

    def participant_fault(collision=False):
        rows = t["participants"]
        candidates = [i for i,r in enumerate(rows) if r["has_subject_directory"] == "false"]
        i = rng.choice(candidates)
        key = rows[i]["version_record_key"]
        if collision:
            j = rng.choice([j for j in candidates if j != i])
            target = rows[j]
            change("participants", i, "participant_id", "SUB_" + target["participant_id"][4:])
            finding("I1.participant_key_consistency", "participants", [key], [i])
            pair = sorted([i,j])
            finding("I1.canonicalization_collision", "participants",
                    [rows[k]["version_record_key"] for k in pair], pair)
        else:
            change("participants", i, "dataset_namespace", "")
            finding("I1.namespace_completeness", "participants", [key], [i])

    def pairing_fault():
        rows = t["pairings"]
        groups = {}
        for i,r in enumerate(rows):
            groups.setdefault((r["dataset_namespace"],r["task"],r["mri_direction"]), []).append(i)
        eligible = [v for v in groups.values() if len(v)>=3]
        a,b,c = rng.sample(rng.choice(eligible),3)
        right_a, right_b = rows[a]["right_acquisition_id"], rows[b]["right_acquisition_id"]
        # First exchange preserves degree. The separate third reassignment introduces degree excess.
        change("pairings", a, "right_acquisition_id", right_b)
        change("pairings", b, "right_acquisition_id", right_a)
        change("pairings", c, "right_acquisition_id", right_b)
        for i in (a,b,c):
            finding("I3.cross_modal_pairing","pairings",[rows[i]["pair_id"]],[i])
        indices=sorted([a,c])
        finding("I2.maximum_cardinality","pairings",[rows[i]["pair_id"] for i in indices],
                indices,dict(relationship="cross_modal_pairing",side="right",endpoint=right_b))

    def split_fault():
        rows=t["splits"]
        i=rng.choice([i for i,r in enumerate(rows) if r["split"]=="test"
                      and not r["acquisition_id"] and not r["derivative_id"]])
        row=dict(rows[i])
        owner,fold=row["participant_record_key"],row["fold"]
        indices=[k for k,r in enumerate(rows) if r["participant_record_key"]==owner and r["fold"]==fold]
        row.update(membership_id=stable("E5_leak",row["membership_id"]),split="train",analysis_role=ROLE["train"])
        indices.append(append("splits",row))
        finding("I5.participant_overlap","splits",[rows[k]["membership_id"] for k in indices],
                indices,dict(analysis_id=ANALYSIS,context=fold,protected_identity=owner))

    def metric_fault(omission=False):
        level = rng.choice(["participant","acquisition","derivative","window"])
        pid,mid="synthetic_"+level,"synthetic_metric_"+level
        i=next(i for i,r in enumerate(t["metric_summary"]) if r["metric_id"]==mid)
        count=int(t["metric_summary"][i]["reported_denominator"])
        change("metric_summary",i,"reported_denominator",str(count-1 if omission else count+1))
        context=dict(population_id=pid,metric_id=mid)
        if omission:
            k=rng.choice([k for k,r in enumerate(t["metric_population"]) if r["aggregation_level"]==level])
            sample=t["metric_population"][k]["sample_id"]
            p=next(k for k,r in enumerate(control["predictions"]) if r["population_id"]==pid and r["sample_id"]==sample)
            for table,rows,idx in (("metric_population",t["metric_population"],k),
                                   ("prediction_membership",control["predictions"],p)):
                edits.append(dict(table=table,row=idx,before=rows.pop(idx),after=None))
            finding("I6.population_traceability","metric_population",[pid],[],
                    dict(population_id=pid,missing_sample_ids=[sample]))
            finding("I6.prediction_traceability","prediction_membership",[mid],[],
                    dict(**context,missing_sample_ids=[sample]))
        finding("I6.denominator_traceability","metric_summary",[mid],[i],
                dict(**context, missing_sample_ids=[sample]) if omission else context)

    def source_withheld():
        i=rng.choice([i for i,r in enumerate(t["acquisitions"]) if r["modality"]=="MRI"])
        row=t["acquisitions"][i]
        j=next(j for j,r in enumerate(t["file_references"]) if r["file_ref_id"]==row["source_file_ref_id"])
        change("file_references",j,"verified_content_hash","")
        change("file_references",j,"content_verification_status","not_retrieved")
        change("acquisitions",i,"source_hash_status","declared_not_verified")
        finding("I4.source_integrity","acquisitions",[row["acquisition_id"]],[i],status=UNKNOWN)

    if group=="C1+C3":
        participant_fault()
        duplicate_anchor()
    elif group=="C2+C3":
        participant_fault(True)
        duplicate_anchor()
    elif group=="C3+C4":
        pairing_fault()
    elif group.startswith("C5+C6"):
        split_fault()
        metric_fault(group.endswith("omission"))
    elif group=="C3+C5+withheld_source_evidence":
        duplicate_anchor()
        split_fault()
        source_withheld()
    elif group!="clean":
        raise ValueError("Unknown group")
    return edits, expected


def generate(output, mode, config_root=Path("config")):
    output,config_root=Path(output),Path(config_root)
    sources={"schema.json":"manifest_schema_v2.json","protocol.json":"benchmark_protocol_v2.json",
             "join_policy.json":"join_policy_v2.json","lineage_policy.json":"lineage_policy_v2.json"}
    schema=load_schema(config_root/sources["schema.json"])
    protocol=json.loads((config_root/sources["protocol.json"]).read_bytes())
    specs=design(mode,protocol)
    fingerprints=[semantic_signature(scenario(n,p,s)) for _,p,n,s in specs]
    if len(set(fingerprints))!=len(specs):
        raise ValueError("Repeated structural fingerprint")
    # Participant counts differ from every E2 development/formal count and E3 is real-inventory scoped.
    if set(n for _,_,n,_ in specs) & set(protocol["E2"]["participant_counts"]+[8,9,10,11,12]):
        raise ValueError("E2 structural overlap")
    output.mkdir(parents=True,exist_ok=False)
    (output/"config").mkdir()
    for name,source in sources.items():
        shutil.copyfile(config_root/source,output/"config"/name)
    jobs=[]
    for (group,p,n,s),fingerprint in zip(specs,fingerprints):
        eid=f"{mode}_E5_{s}"
        jobs.append(dict(experiment_id=eid,experiment_group="E5" if mode=="formal" else "development_E5",
                         dataset="synthetic_fixture",corruption_family=group,profile=p,participant_count=n,
                         seed=s,semantic_fingerprint=fingerprint,directory=f"cases/{eid}",generation_status="scheduled"))
    index=dict(plan_version="1.0",mode=mode,experiment="E5",auditor_freeze=FREEZE,
               config_hashes={f"config/{name}":digest(output/"config"/name) for name in sources},jobs=jobs)
    index_path=output/"generation_index.json"
    write_json(index_path,index)
    signatures=set()
    for job in jobs:
        case=output/job["directory"]
        n,p,s=job["participant_count"],job["profile"],job["seed"]
        try:
            control=build_control(n,p,s,schema)
            if validate_reference_integrity(control["tables"],schema):
                raise ValueError("Pristine graph has structural findings")
            write_control(case,control,schema,n=n,profile=p,seed=s,experiment_id=job["experiment_id"],mode=mode)
            truth=json.loads((case/"truth.json").read_bytes())
            edits,expected=mutate(control,job["corruption_family"],s)
            for table,rows in control["tables"].items():
                write_tsv(case/"candidate"/(table+".tsv"),schema["tables"][table]["columns"],rows)
            pred=control["predictions"]
            write_tsv(case/"audit_inputs/prediction_membership.tsv",list(pred[0]),pred)
            hashes={path.relative_to(case).as_posix():digest(path) for path in sorted(case.rglob("*"))
                    if path.is_file() and path.name!="truth.json"}
            signature=hashlib.sha256(encode([job["semantic_fingerprint"],edits]).encode()).hexdigest()
            if signature in signatures:
                raise ValueError("Repeated mutation signature")
            signatures.add(signature)
            truth.update(experiment_group=job["experiment_group"],corruption_family=job["corruption_family"],
                         expected_findings=expected,mutations=edits,clean_control=not edits,
                         requested_severity=None,actual_severity=None,actual_affected_count=None,
                         input_hashes=hashes,mutation_signature=signature)
            truth["oracle_origin"]="construction_and_explicit_mutation_specification_NOT_auditor_output"
            write_json(case/"truth.json",truth)
            job.update(generation_status="completed",input_hashes=hashes,truth_sha256=digest(case/"truth.json"),
                       mutation_signature=signature,mutation_operations=len(edits),
                       expected_confirmed=sum(f["status"]==POS for f in expected),
                       expected_unverifiable=sum(f["status"]==UNKNOWN for f in expected))
        except Exception as exc:
            job.update(generation_status="failed",failure_reason=f"{type(exc).__name__}: {exc}")
        write_json(index_path,index)
    result=dict(scheduled=len(jobs),generated=sum(j["generation_status"]=="completed" for j in jobs),
                failed=sum(j["generation_status"]!="completed" for j in jobs),
                distinct_structural_fingerprints=len(set(fingerprints)),distinct_mutation_signatures=len(signatures),
                index=str(index_path))
    print(json.dumps(result,indent=2))
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--mode",choices=["development","formal"],default="development")
    args=parser.parse_args()
    return int(generate(args.output_root,args.mode)["failed"]>0)


if __name__=="__main__":
    raise SystemExit(main())
