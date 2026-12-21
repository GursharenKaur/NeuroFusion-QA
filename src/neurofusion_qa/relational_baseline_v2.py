"""Conventional relational checks, independent of IdentityGuard audit rules.

Uses plain Python indexes/group-by and explicit constraints. No identity evidence,
hidden truth, independently reconstructed evaluation population or content retrieval.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from .manifest_v2 import load_manifest_bundle, load_schema

PRED_COLUMNS = ("prediction_id", "metric_id", "population_id", "analysis_id",
                "participant_record_key", "sample_id", "evaluation_folds", "evidence_origin")
SCOPE = ("dataset_namespace", "dataset_version")
OWNER = (*SCOPE, "participant_id")
REQUIRED = {
    "dataset_registry": SCOPE,
    "participants": (*OWNER, "dataset_participant_key"),
    "acquisitions": (*OWNER, "modality", "suffix", "source_path"),
    "file_references": (*SCOPE, "file_path"),
    "acquisition_files": ("file_role",),
    "pairings": (*OWNER, "expected_cardinality"),
    "derivatives": (*OWNER, "derivative_path"),
    "splits": ("analysis_id", "fold", "split", "analysis_role"),
    "metric_population": ("analysis_id", "aggregation_level", "sample_id", "inclusion_status"),
    "metric_summary": ("analysis_id", "aggregation_policy", "reported_denominator"),
    "prediction_membership": ("metric_id", "population_id", "analysis_id", "participant_record_key", "sample_id"),
}
UNSUPPORTED = [
    "canonicalisation_algorithm_and_persistent_identity_resolution",
    "independent_identity_evidence_and_biological_equivalence",
    "retrieved_content_hash_verification_and_content_identity",
    "recursive_derivative_ancestry_and_processing_configuration_validation",
    "independent_evaluation_population_reconstruction",
    "BIDS_file_content_and_metadata_standard_validation",
]


def groups(rows, fields, selector=lambda r: True):
    result = defaultdict(list)
    for i, row in enumerate(rows):
        if selector(row):
            result[tuple(row[k] for k in fields)].append(i)
    return result


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def read_predictions(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        if len(reader.fieldnames or []) != len(PRED_COLUMNS) or set(reader.fieldnames or []) != set(PRED_COLUMNS):
            raise ValueError("Malformed prediction membership columns")
        rows = list(reader)
        if any(None in r or None in r.values() for r in rows):
            raise ValueError("Malformed prediction membership row")
    return rows


def evaluate(tables, schema, join_policy, pairing_policy, split_policy, metric_policy, predictions=None):
    """Return violations of candidate relational constraints; do not assert biological identity."""
    t = dict(tables)
    definitions = dict(schema["tables"])
    if predictions is not None:
        t["prediction_membership"] = predictions
        definitions["prediction_membership"] = {
            "primary_key": ["prediction_id"], "columns": list(PRED_COLUMNS), "foreign_keys": [
                dict(field="metric_id", target_table="metric_summary", target_field="metric_id", nullable=False),
                dict(field="participant_record_key", target_table="participants", target_field="version_record_key", nullable=False)]}
    findings = []
    checks = {}
    indexes = {}
    def index(table, field):
        key = table, field
        if key not in indexes:
            indexes[key] = groups(t[table], (field,))
        return indexes[key]
    def one(table, field, value):
        ix = index(table, field).get((value,), [])
        return t[table][ix[0]] if len(ix) == 1 else None
    def emit(rule, table, ids, **details):
        ids = sorted(set(ids))
        pk = definitions[table]["primary_key"]
        findings.append(dict(rule_id=rule, table=table, row_indices=ids,
                             record_keys=[[t[table][i][k] for k in pk] for i in ids], details=details))
    def unique(table, fields, rule, selector=lambda r: True):
        for key, ids in groups(t[table], fields, selector).items():
            if len(ids) > 1:
                emit(rule, table, ids, fields=list(fields), key=list(key))

    for name, definition in definitions.items():
        if name not in t:
            raise ValueError("Missing table: " + name)
        req = set(definition["primary_key"]) | set(REQUIRED.get(name, ()))
        for i, r in enumerate(t[name]):
            absent = sorted(k for k in req if not nonblank(r[k]))
            if absent:
                emit("required_value", name, [i], columns=absent)
        unique(name, definition["primary_key"], "primary_key_uniqueness")
        unique(name, definition["columns"], "exact_row_duplicate")
        for fk in definition["foreign_keys"]:
            target = index(fk["target_table"], fk["target_field"])
            for i, r in enumerate(t[name]):
                value = r[fk["field"]]
                if not nonblank(value) and fk.get("nullable"):
                    continue
                if not nonblank(value) or len(target.get((value,), [])) != 1:
                    emit("foreign_key_reference", name, [i], field=fk["field"], value=value,
                         target_table=fk["target_table"])
    unique("dataset_registry", SCOPE, "alternate_key")
    unique("participants", OWNER, "alternate_key")
    unique("file_references", (*SCOPE, "file_path"), "alternate_key")
    unique("acquisitions", (*SCOPE, "source_path"), "alternate_key")
    # Redundant values declared on joined rows must agree, using exact strings.
    # No normalisation or cross-version biological equivalence is inferred.
    for name in ("participants", "acquisitions", "file_references", "pairings", "derivatives"):
        for i, row in enumerate(t[name]):
            registry = one("dataset_registry", "dataset_record_id", row["dataset_record_id"])
            if registry and any(row[k] != registry[k] for k in SCOPE):
                emit("registry_join_consistency", name, [i])
            if name in ("acquisitions", "pairings", "derivatives"):
                person = one("participants", "version_record_key", row["participant_record_key"])
                if person and any(row[k] != person[k] for k in OWNER):
                    emit("participant_join_consistency", name, [i])
            if name in ("acquisitions", "derivatives"):
                field, path = ("source_file_ref_id", "source_path") if name == "acquisitions" else ("file_ref_id", "derivative_path")
                ref = one("file_references", "file_ref_id", row[field])
                if ref and (any(row[k] != ref[k] for k in SCOPE) or row[path] != ref["file_path"]):
                    emit("file_join_consistency", name, [i], field=field)
    checks["keys_required_values_duplicates_and_declared_joins"] = "evaluated"

    # Standard cardinalities: count distinct neighbors, separately flag repeated edges.
    for rel in join_policy["relationships"]:
        name = rel["edge_table"]
        left, right = rel["left"], rel["right"]
        lf, rf = left["edge_field"], right["edge_field"]
        where = rel.get("edge_where", {})
        select = lambda r: all(r[k] == v for k, v in where.items())
        unique(name, (lf, rf), "duplicate_relationship_" + rel["name"], select)
        selected = [(i, r) for i, r in enumerate(t[name]) if select(r)]
        kind = rel["cardinality"]
        if kind not in ("one_to_one", "one_to_many", "many_to_one", "many_to_many"):
            raise ValueError("Unknown cardinality")
        for side, own, other, maximum in (
            ("left", left, rf, 1 if kind in ("one_to_one", "many_to_one") else None),
            ("right", right, lf, 1 if kind in ("one_to_one", "one_to_many") else None),
        ):
            edge_field = own["edge_field"]
            by = defaultdict(list)
            for i, row in selected:
                by[row[edge_field]].append(i)
                if one(own["table"], own["key"], row[edge_field]) is None:
                    emit("relationship_endpoint_reference", name, [i], relationship=rel["name"], side=side)
            for key, ids in by.items():
                neighbors = {t[name][i][other] for i in ids if nonblank(t[name][i][other])}
                if maximum is not None and len(neighbors) > maximum:
                    emit("maximum_cardinality", name, ids, relationship=rel["name"], side=side)
            for i, row in enumerate(t[own["table"]]):
                ids = by[row[own["key"]]]
                if len({t[name][j][other] for j in ids if nonblank(t[name][j][other])}) < own.get("minimum", 0):
                    emit("minimum_cardinality", own["table"], [i], relationship=rel["name"], side=side)
        if rel.get("declaration_field"):
            for i, r in selected:
                if r[rel["declaration_field"]] != kind:
                    emit("cardinality_declaration", name, [i], relationship=rel["name"])
    checks["join_cardinality"] = "evaluated"

    policies = {(p["dataset_namespace"],p["dataset_version"]):p for p in pairing_policy["datasets"]}
    for i, row in enumerate(t["pairings"]):
        p = policies.get(tuple(row[k] for k in SCOPE))
        if p is None:
            continue
        if not p["applicable"]:
            emit("pairing_applicability", "pairings", [i]); continue
        a = one("acquisitions", "acquisition_id", row["left_acquisition_id"])
        b = one("acquisitions", "acquisition_id", row["right_acquisition_id"])
        if not a or not b:
            continue
        # An ordinary equi-join detects inconsistent declared owners even without
        # independent evidence; it does not establish which identity is correct.
        if p["pairing_policy"] == "same_dataset_participant_and_task":
            if a["participant_record_key"] != row["participant_record_key"] or b["participant_record_key"] != row["participant_record_key"]:
                emit("pair_declared_owner_consistency", "pairings", [i])
        if (a["modality"], b["modality"]) != (p["left_modality"],p["right_modality"]):
            emit("pair_modality_consistency", "pairings", [i])
        if p.get("task_rule") == "same_task" and (a["task"], b["task"]) != (row["task"],row["task"]):
            emit("pair_task_consistency", "pairings", [i])
        if p.get("session_rule") == "same_session" and a["session_id"] and b["session_id"] and a["session_id"] != b["session_id"]:
            emit("pair_session_consistency", "pairings", [i])
    checks["declared_pairing_equijoins"] = "evaluated" if t["pairings"] else "not_applicable"

    # Direct declared parent references only. Candidate parents are not authority.
    for i, row in enumerate(t["derivatives"]):
        val = row["declared_parent_ids"]
        if not nonblank(val) or val.strip().lower() in ("unknown","unavailable","unverified","not_verified","not_retrieved","not_available","n/a","null","none"):
            continue
        try:
            parents = json.loads(val)
        except ValueError:
            emit("malformed_declared_parent_list", "derivatives", [i]); continue
        if parents is None:
            continue
        if not isinstance(parents, list) or any(not nonblank(p) for p in parents):
            emit("malformed_declared_parent_list", "derivatives", [i]); continue
        for parent in parents:
            if not one("acquisitions","acquisition_id",parent) and not one("derivatives","derivative_id",parent):
                emit("declared_parent_reference", "derivatives", [i], parent=parent)
    checks["direct_declared_parent_references"] = "evaluated" if t["derivatives"] else "not_applicable"

    # Standard set intersections, by the declared evaluation context.
    analyses = {p["analysis_id"]:p for p in split_policy["analyses"]}
    buckets = defaultdict(list)
    for i,r in enumerate(t["splits"]):
        p=analyses.get(r["analysis_id"])
        if p is None:
            continue
        if r["fold"] not in p["allowed_folds"] or r["analysis_role"] not in p["split_roles"].get(r["split"], []):
            emit("split_role_or_fold", "splits", [i])
        person=one("participants","version_record_key",r["participant_record_key"])
        if person and list(person[k] for k in SCOPE) not in p["allowed_scopes"]:
            emit("split_scope_consistency", "splits", [i])
        for field, table in (("acquisition_id","acquisitions"),("derivative_id","derivatives")):
            record=one(table,field,r[field]) if r[field] else None
            if record and record["participant_record_key"]!=r["participant_record_key"]:
                emit("split_unit_owner_consistency", "splits", [i], field=field)
        context=r["fold"] if p["context_rule"]=="per_fold" else "*"
        for field, enabled in (("participant_record_key",p["subject_independence"]),
                              ("acquisition_id",p["source_independence"]),("derivative_id",p["derivative_independence"])):
            if enabled and r[field]:
                buckets[(r["analysis_id"],context,field,r[field],r["split"])].append(i)
    seen=set()
    for analysis,fold,field,value,split in buckets:
        for x,y in analyses[analysis]["incompatible_splits"]:
            if split not in (x,y):
                continue
            key=(analysis,fold,field,value,x,y)
            if key in seen:
                continue
            seen.add(key)
            a=buckets.get((analysis,fold,field,value,x),[])
            b=buckets.get((analysis,fold,field,value,y),[])
            if a and b:
                emit("split_intersection", "splits", a+b, analysis=analysis, fold=fold, unit=field, splits=[x,y])
    unique("splits", ("analysis_id","fold","split","participant_record_key","acquisition_id","derivative_id"),"duplicate_split_membership")
    checks["direct_split_intersection"] = "evaluated" if t["splits"] else "not_applicable"

    # Candidate counts and membership joins, not reconstruction from a pristine
    # independent split/source reference. Shared metric policy defines grouping.
    pops = {(p["analysis_id"],p["aggregation_level"]):p for p in metric_policy["populations"]}
    metrics = {m["metric_id"]:(p,m) for p in pops.values() for m in p["metrics"]}
    pop_rows=groups(t["metric_population"],("analysis_id","aggregation_level"))
    pred_rows=groups(predictions or [],("metric_id",))
    unique("metric_population", ("analysis_id","aggregation_level","sample_id"),"duplicate_population_membership")
    for i,row in enumerate(t["metric_population"]):
        if row["inclusion_status"] not in ("included","excluded"):
            emit("invalid_inclusion_status","metric_population",[i])
    if predictions is not None:
        unique("prediction_membership",("metric_id","sample_id"),"duplicate_prediction_membership")
    for i,row in enumerate(t["metric_summary"]):
        if row["metric_id"] not in metrics:
            continue
        p,m=metrics[row["metric_id"]]
        idx=pop_rows.get((p["analysis_id"],p["aggregation_level"]),[])
        included={t["metric_population"][j]["sample_id"]:t["metric_population"][j]["participant_record_key"] for j in idx if t["metric_population"][j]["inclusion_status"]=="included"}
        if row["analysis_id"]!=p["analysis_id"] or row["aggregation_policy"]!=p["aggregation_policy"] or row["metric_name"]!=m["metric_name"]:
            emit("metric_declaration_consistency","metric_summary",[i])
        try:
            reported=int(row["reported_denominator"])
        except ValueError:
            reported=None
        if reported != len(included):
            emit("reported_count_consistency","metric_summary",[i], declared=reported, candidate_unique_included=len(included))
        if predictions is None:
            continue
        pi=pred_rows.get((row["metric_id"],),[])
        predicted={predictions[j]["sample_id"] for j in pi}
        for j in pi:
            r=predictions[j]
            if r["analysis_id"]!=p["analysis_id"] or r["population_id"]!=p["population_id"] or r["sample_id"] not in included or r["participant_record_key"]!=included.get(r["sample_id"]):
                emit("prediction_population_join","prediction_membership",[j])
        if predicted!=set(included):
            emit("prediction_population_set_consistency","metric_summary",[i], missing_samples=sorted(set(included)-predicted), unexpected_samples=sorted(predicted-set(included)))
            # Candidate population rows are actionable as well as summary.
            missing=set(included)-predicted
            wrong=[j for j in idx if t["metric_population"][j]["sample_id"] in missing
                   or (t["metric_population"][j]["sample_id"] in predicted
                       and t["metric_population"][j]["inclusion_status"] != "included")]
            if wrong:
                emit("population_prediction_membership_conflict","metric_population",wrong)
        if reported != len(predicted):
            emit("prediction_count_consistency","metric_summary",[i], declared=reported, candidate_unique_predictions=len(predicted))
    checks["candidate_population_count"] = "evaluated" if t["metric_summary"] else "not_applicable"
    checks["prediction_membership_join"] = "evaluated" if predictions is not None and t["metric_summary"] else "not_applicable"
    return dict(method="conventional_relational_baseline_v2", constraint_finding_count=len(findings),
                findings=findings, checks=checks, unsupported_checks=UNSUPPORTED)


def main():
    p=argparse.ArgumentParser()
    for key in ("manifest-dir","schema","join-policy","pairing-policy","split-policy","metric-policy","output"):
        p.add_argument("--"+key,required=True,type=Path)
    p.add_argument("--prediction-membership",type=Path)
    a=p.parse_args()
    if a.output.exists():
        raise FileExistsError("Use a new output path")
    schema=load_schema(a.schema)
    read=lambda path:json.loads(path.read_bytes())
    tables=load_manifest_bundle(a.manifest_dir,schema)
    result=evaluate(tables,schema,read(a.join_policy),read(a.pairing_policy),read(a.split_policy),
                    read(a.metric_policy),read_predictions(a.prediction_membership) if a.prediction_membership else None)
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="findings"},indent=2))


if __name__=="__main__":main()
