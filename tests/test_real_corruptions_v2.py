"""Mutation oracle tests using invented numeric-label reference rows, not human data."""
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from neurofusion_qa.clean_controls_v2 import stable, encode
from neurofusion_qa.manifest_v2 import load_schema, validate_reference_integrity
from neurofusion_qa.real_corruptions_v2 import mutate, jobs, verify_reference, SCOPE

ROOT=Path(__file__).resolve().parents[1]


def reference():
    s=load_schema(ROOT/"config/manifest_schema_v2.json")
    tables={t:[] for t in s["tables"]}
    def add(table,**values):
        row={k:str(values.get(k,"")) for k in s["tables"][table]["columns"]}
        tables[table].append(row)
        return row
    for d,(ns,ver) in SCOPE.items():
        registry=stable(ns,ver)
        scope=dict(dataset_namespace=ns,dataset_version=ver,dataset_record_id=registry)
        add("dataset_registry",**scope,accession=d)
        for k in range(1,13):
            label=f"sub-{k:03}"
            p=stable(ns,ver,label)
            owner=dict(**scope,participant_id=label,participant_record_key=p)
            add("participants",**scope,participant_id=label,version_record_key=p,dataset_participant_key=stable(ns,label))
            # Two known metadata-only participants in the simulated PEARL inventory.
            if d=="ds004796" and k>10:
                continue
            path=f"{label}/eeg/{label}_task-rest_eeg.set"
            aid=stable(ns,ver,path)
            fr=stable("ref",ns,ver,path)
            h=stable("simulated_payload",path,ns)
            add("file_references",**scope,file_ref_id=fr,file_path=path,hash_algorithm="SHA256",
                declared_content_hash=h,content_verification_status="not_retrieved")
            add("acquisitions",**owner,acquisition_id=aid,datatype="eeg",suffix="eeg",modality="EEG",
                task="rest",bids_entities=encode({"sub":label[4:],"task":"rest"}),source_path=path,
                source_file_ref_id=fr,source_hash=h)
            add("acquisition_files",acquisition_id=aid,file_ref_id=fr,file_role="anchor")
            if d=="ds004504":
                dp=f"derivatives/{label}/processed.set"
                did=stable(ns,ver,dp); dfr=stable("ref",ns,ver,dp)
                add("file_references",**scope,file_ref_id=dfr,file_path=dp,hash_algorithm="SHA256",
                    declared_content_hash=stable("synthetic",ns,dp),content_verification_status="not_retrieved")
                add("derivatives",**owner,derivative_id=did,derivative_path=dp,file_ref_id=dfr,
                    candidate_parent_ids=encode([aid]),declared_parent_ids="[]",parent_source_ids="[]")
    assert not validate_reference_integrity(tables,s)
    return tables


def rules(m):
    return Counter(f["rule_id"] for f in m.expected)


def test_c1_strip_retains_original_identity_and_both_scopes():
    ref=reference(); preserved=deepcopy(ref)
    m,meta=mutate(ref,"ds004796","C1",0.2,3,"strip_namespace")
    assert ref==preserved and len(m.tables["dataset_registry"])==2
    assert meta["eligible_count"]==12 and meta["actual_affected_count"]==3
    assert meta["actual_severity"]==0.25
    assert rules(m)["I1.namespace_completeness"]==3
    for change in m.changes:
        assert change["before"]["version_record_key"]==change["after"]["version_record_key"]
        assert change["after"]["dataset_namespace"]==""


def test_c1_replacement_independent_expected_rule_set():
    m,meta=mutate(reference(),"ds004504","C1",0.05,7,"replace_namespace")
    assert rules(m)=={"I1.registry_consistency":1,"I1.participant_key_consistency":1,
                      "I1.acquisition_participant_consistency":1}
    assert m.changes[0]["after"]["dataset_namespace"]==SCOPE["ds004796"][0]


def test_c2_collision_localizes_victim_and_unmodified_anchor():
    m,meta=mutate(reference(),"ds004504","C2",0.2,5,"numeric_label_alias")
    groups=[f for f in m.expected if f["rule_id"]=="I1.canonicalization_collision"]
    assert len(groups)==3 and all(len(f["row_indices"])==2 for f in groups)
    assert len({i for f in groups for i in f["row_indices"]})==6
    assert rules(m)["I1.acquisition_participant_consistency"]==3
    assert all(c["after"]["participant_id"].startswith("SUB_") for c in m.changes)


def test_c3_duplicate_acquisition_preserves_duplicate_occurrence():
    m,meta=mutate(reference(),"ds004796","C3",0.05,5,"duplicate_acquisition")
    assert rules(m)=={"I1.record_id_uniqueness":1,"I1.acquisition_key_uniqueness":1,"I2.duplicate_relationship":1}
    f=m.expected[0]
    assert f["record_ids"][0]==f["record_ids"][1] and len(set(f["row_indices"]))==2


def test_c3_duplicate_anchor_two_policy_relationships():
    m,_=mutate(reference(),"ds004796","C3",0.05,5,"duplicate_anchor_edge")
    assert rules(m)=={"I2.duplicate_relationship":2}
    assert {f["evidence"]["relationship"] for f in m.expected}=={"acquisition_file","acquisition_anchor"}


def test_c3_source_reference_reuse_not_claimed_verified_hash():
    m,meta=mutate(reference(),"ds004504","C3",0.05,5,"misassigned_anchor_reference")
    assert rules(m)=={"I2.maximum_cardinality":1,"I4.source_integrity":1}
    assert len(m.changes)==2 and m.changes[0]["before"]["source_hash"]==m.changes[0]["after"]["source_hash"]
    a=m.changes[0]
    assert a["before"]["source_path"]==a["after"]["source_path"]
    assert a["before"]["source_file_ref_id"]!=a["after"]["source_file_ref_id"]


def test_c3_derivative_duplicate_and_pearl_fallback():
    m,meta=mutate(reference(),"ds004504","C3",0.05,5,"duplicate_derivative_or_anchor")
    assert meta["variant"]=="duplicate_derivative"
    assert rules(m)=={"I2.duplicate_relationship":1,"I4.derivative_lineage":2}
    _,meta=mutate(reference(),"ds004796","C3",0.05,5,"duplicate_derivative_or_anchor")
    assert meta["variant"]=="duplicate_anchor_edge"


def test_determinism_and_distinct_selections():
    r=reference()
    a,ma=mutate(r,"ds004504","C2",0.2,7,"numeric_label_alias")
    b,mb=mutate(r,"ds004504","C2",0.2,7,"numeric_label_alias")
    c,mc=mutate(r,"ds004504","C2",0.2,17,"numeric_label_alias")
    assert a.changes==b.changes and ma==mb
    assert ma["mutation_signature"]!=mc["mutation_signature"]


def test_reference_requires_unmodified_analytical_tables_and_unique_anchors():
    r=reference()
    r["splits"].append({})
    try: verify_reference(r)
    except ValueError: pass
    else: raise AssertionError("Non-base inventory accepted")
    r=reference()
    r["acquisition_files"].append(deepcopy(r["acquisition_files"][0]))
    try: verify_reference(r)
    except ValueError: pass
    else: raise AssertionError("Duplicate reference anchors accepted")


def test_design_120_formal_and_14_development():
    p=json.loads((ROOT/"config/benchmark_protocol_v2.json").read_bytes())
    formal=jobs(p,"formal"); dev=jobs(p,"development")
    assert len(formal)==120 and len(dev)==14
    assert set(s for _,_,_,s,_ in formal).isdisjoint(s for _,_,_,s,_ in dev)
    assert set(Counter((d,c) for d,c,*_ in formal).values())=={20}


def test_actual_audit_positive_sets_match_independent_oracle_on_invented_reference():
    # Only development-only invented data; not an E3 real-data benchmark.
    from dataclasses import asdict
    from neurofusion_qa.identity_v2 import audit_identity_v2
    from neurofusion_qa.cardinality_v2 import audit_cardinality_v2, load_join_policy
    from neurofusion_qa.lineage_v2 import audit_lineage_v2, load_lineage_policy
    from neurofusion_qa.evaluation_v2 import evaluate_configuration
    join,_=load_join_policy(ROOT/"config/join_policy_v2.json")
    lineage,_=load_lineage_policy(ROOT/"config/lineage_policy_v2.json")
    r=reference()
    for d,c,s,seed,v in jobs({}, "development"):
        m,meta=mutate(r,d,c,s,seed,v)
        findings=[asdict(f) for f in (audit_identity_v2(m.tables)+audit_cardinality_v2(m.tables,join)
                                     +audit_lineage_v2(m.tables,lineage))]
        counts=Counter(f["status"] for f in findings)
        # Enum status is JSON round-tripped to match saved audit artifacts.
        audit=json.loads(json.dumps({"families_executed":["I1","I2","I4"],"findings":findings,
               "finding_count":len(findings),"confirmed_violation_count":counts["confirmed_violation"],
               "unverifiable_count":counts["unverifiable"],"findings_by_status":dict(counts)}))
        truth=dict(truth_version="1.0",experiment_id=f"{d}-{c}-{v}",experiment_group="unit_development",
                   dataset=d,corruption_family=c,expected_findings=m.expected,
                   families_required=["I1","I2","I4"],unverifiable_expected_complete=False)
        scored=evaluate_configuration(truth,audit)
        assert scored["confirmed_finding_sets"]["exact_match"], (
            d,c,v,scored["confirmed_missing_finding_keys"],scored["confirmed_unexpected_finding_keys"])
