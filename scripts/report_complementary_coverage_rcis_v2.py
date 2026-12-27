"""Read-only, matched-cohort reconciliation of saved E4 and real EEG QC artifacts.

No new validator execution or modification of the original datasets, policies or
reports. Unsupported checks have no detection denominator. Recorded raw reports
are reparsed; newly calculated digests are not contemporaneous execution hashes.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import time

from neurofusion_qa.clean_controls_v2 import digest, write_json
from neurofusion_qa.manifest_v2 import load_manifest_bundle, load_schema
from neurofusion_qa.denominator_v2 import load_prediction_memberships, load_metric_reference
try:
    from scripts import run_external_real_bids_v2 as e4
    from scripts import run_real_eeg_workflow_v2 as eeg
    from scripts.run_metric_reference_ablation_v2 import FREEZE, source_guard
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
except ModuleNotFoundError:
    import run_external_real_bids_v2 as e4
    import run_real_eeg_workflow_v2 as eeg
    from run_metric_reference_ablation_v2 import FREEZE, source_guard
    from run_clean_controls_v2 import git_info, verify_hashes

STATUSES = ("confirmed_violation", "valid_relationship", "unverifiable", "not_applicable")
CASES = ("observed", "hash_claim_conflict", "split_copy", "coordinated_omission", "coordinated_omission_reference_withheld")
E4_SCRIPT_SHA = "3e4fc46cb48fded8079b0c9e0d414f75f4ebaa57048f0192bae7aa46a14d1aa7"
REQUIRED_CASES = {"ds004796__reference", "ds004796__missing_task_name", "ds004796__invalid_numeric_type",
                  "ds004796__echo_time_heterogeneity", "ds004504__reference", "ds004504__missing_task_name",
                  "ds004504__invalid_numeric_type"}


def read(path):
    return json.loads(Path(path).read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def inventory_by(items, key):
    rows = {key(x): x for x in items}
    require(len(rows) == len(items), "Duplicate artifact identity")
    return rows


def binding(path):
    return dict(path=str(path.resolve()), sha256=digest(path))


def status_counts(report):
    findings = report["findings"]
    require(set(report["families_executed"]) == set(eeg.FAMILIES), "Unexpected audit scope")
    require(all(f["status"] in STATUSES and f["invariant"] in eeg.FAMILIES for f in findings), "Unknown audit status or family")
    counts = Counter(f["status"] for f in findings)
    require(report["finding_count"] == len(findings) and report["confirmed_violation_count"] == counts["confirmed_violation"]
            and report["unverifiable_count"] == counts["unverifiable"], "Raw audit count mismatch")
    per = {k: {s: sum(f["invariant"] == k and f["status"] == s for f in findings) for s in STATUSES} for k in eeg.FAMILIES}
    return per, {s: counts[s] for s in STATUSES}


def verify_environment(env):
    require(env["script_sha256"] == E4_SCRIPT_SHA, "Unexpected E4 runner digest")
    for name, expected in (("bids-validator-deno", "3.0.2"), ("cubids", "1.3.0"), ("deno", "2.9.9")):
        require(env[name] == expected, "Unexpected external version: " + name)
    for name, expected in (("validator_version", "3.0.2"), ("cubids_version", "1.3.0")):
        row = env[name]
        require(row["return_code"] == 0 and expected in row["stdout"] and re.fullmatch(r"[0-9a-f]{64}", row["executable_sha256"]),
                "External executable version evidence mismatch: " + name)
    require(re.fullmatch(r"[0-9a-f]{64}", env["cubids_schema_sha256"]), "Missing schema digest")


def verify_index(root, plan, stage, *, finished):
    path = root / "execution_index.json"
    index = read(path)
    require(index["stage"] == stage and index["plan_sha256"] == e4.hash_bytes(json.dumps(plan, sort_keys=True).encode()),
            "E4 stage/plan binding mismatch")
    if finished:
        require(index["status"] == "finished" and index["base_unchanged"] is True, "Selected E4 run is incomplete")
    else:
        require(index["status"] != "finished", "Prior attempt must be an unfinished execution")
    verify_environment(index["environment"])
    jobs = inventory_by(index["jobs"], lambda r: (r["case_id"], r["method"]))
    cases = {c["case_id"]: c for c in plan["cases"] if (c["kind"] == "reference") == (stage == "reference")}
    require(set(jobs) == {(case, method) for case in cases for method in e4.METHODS}, "E4 scheduled inventory mismatch")
    for (case, method), row in jobs.items():
        require(row["accession"] == cases[case]["accession"], "E4 accession mismatch")
        reason = e4.applicability(cases[case], method)
        if reason:
            require(row["status"] == "not_applicable" and row["reason"] == reason, "E4 applicability mismatch")
        elif finished:
            require(row["status"] == "completed", "Applicable E4 job incomplete: " + case + "/" + method)
    return index, jobs, binding(path)


def reparse_job(root, case, method, job, expected, reference):
    reason = e4.applicability(case, method)
    base = dict(case_id=case["case_id"], dataset=case["accession"], kind=case["kind"], method=method)
    if reason:
        require(job["status"] == "not_applicable", "Unsupported check not marked N/A")
        return dict(**base, applicability="not_applicable", outcome="not_applicable", reason=reason), None
    require(job["status"] == "completed", "Cannot reparse incomplete E4 job")
    dest = root / "runs" / case["case_id"] / method
    require(read(dest / "execution.json") == job, "E4 indexed/job execution mismatch")
    raw = {"bids_validator": ["report.json"], "cubids_validate": ["validation_validation.tsv"],
           "cubids_group": ["grouping_files.tsv", "grouping_summary.tsv"]}[method]
    # Verify raw parsing against the original saved parse and original index.
    result = e4.parse_result(method, dest, job["return_code"], expected)
    require(result == read(dest / "parsed.json"), "E4 raw and saved parsed reports disagree")
    require(job["result"] == {k: v for k, v in result.items() if k not in ("issues", "files")}, "E4 saved result summary mismatch")
    artifacts = {name: digest(dest / name) for name in [*raw, "parsed.json", "execution.json", "command.json", "stdout.log", "stderr.log"]}
    if case["kind"] == "reference":
        outcome = "reference_observed"
        comparison = None
    else:
        require(reference is not None, "E4 matched reference unavailable")
        comparison = e4.compare_result(case, result, reference)
        require(comparison == job["comparison"], "E4 reference-relative result mismatch")
        if result["kind"] == "grouping":
            outcome = "parameter_group_separation" if comparison["localized_new_group_separation"] else "parameter_group_separation_not_observed"
        elif case["kind"] == "valid_metadata_variation":
            outcome = "metadata_variation_new_errors" if comparison["added_by_severity"].get("error", 0) else "metadata_variation_no_new_errors"
        else:
            outcome = comparison["target_outcome"]
    return dict(**base, applicability="applicable", outcome=outcome, return_code=job["return_code"],
                tool_seconds=job["tool_seconds"], elapsed_seconds=job["elapsed_seconds"],
                result=job["result"], comparison=comparison, artifact_digests_recount=artifacts), result


def external(materialized, plan_path, prior_root, ref_root, fault_root):
    plan, expected = e4.plan(materialized)
    require(plan == read(plan_path), "Saved E4 plan differs from independently regenerated plan")
    require({c["case_id"] for c in plan["cases"]} == REQUIRED_CASES and len(plan["cases"]) == len(REQUIRED_CASES)
            and all(c["status"] == "planned" for c in plan["cases"]), "Unexpected E4 plan case population")
    prior, _, prior_bind = verify_index(prior_root, plan, "reference", finished=False)
    ref, rjobs, ref_bind = verify_index(ref_root, plan, "reference", finished=True)
    fault, fjobs, fault_bind = verify_index(fault_root, plan, "faults", finished=True)
    # Require consistent exact executable/package/schema bindings, not just names.
    fields = ("script_sha256", "validator_version", "cubids_version", "cubids", "bids-validator-deno", "deno", "cubids_schema_sha256")
    require(all(ref["environment"][key] == fault["environment"][key] for key in fields), "External execution environment mismatch")
    rows, results = [], {}
    for c in sorted(plan["cases"], key=lambda c: c["kind"] != "reference"):
        reference = c["kind"] == "reference"
        root, jobs = (ref_root, rjobs) if reference else (fault_root, fjobs)
        for method in e4.METHODS:
            row, parsed = reparse_job(root, c, method, jobs[c["case_id"], method], expected[c["accession"]],
                                      results.get((c["accession"], method)))
            rows.append(row)
            if reference:
                results[c["accession"], method] = parsed
    return plan, expected, dict(rows=rows, environment=ref["environment"],
        prior_attempt=dict(status=prior["status"], base_unchanged=prior["base_unchanged"], jobs=prior["jobs"],
                           status_counts=dict(Counter(r["status"] for r in prior["jobs"]))),
        bindings=[binding(plan_path), prior_bind, ref_bind, fault_bind],
        evidence_qualification="raw artifacts reparsed against saved parsed reports/index; digests calculated at recount, not prior signed receipts")


def verify_workflow_files(plan, materialized, expected, workflow):
    require(plan["design"] == "real_eeg_qc_v2" and plan["frozen_commit"] == FREEZE and plan["dataset"] == eeg.ACCESSION
            and (plan["version"], plan["dataset_revision"]) == e4.PINS[eeg.ACCESSION], "EEG workflow scope or pin mismatch")
    report_path = materialized / "materialization_report.json"
    material = read(report_path)["datasets"][eeg.ACCESSION]
    require(plan["materialization_report_sha256"] == digest(report_path) and sorted(plan["participants"]) == sorted(material["participants"]),
            "EEG workflow and E4 reference have different materialized cohorts")
    require(len(plan["participants"]) == 2 and len(set(plan["participants"])) == 2, "Unexpected EEG cohort")
    planned = inventory_by(plan["files"], lambda x: x["record_id"])
    actual = inventory_by(read(workflow / "verified_files.json"), lambda x: x["record_id"])
    require(set(planned) == set(actual) and len(planned) == 4, "EEG verified input population mismatch")
    raw_paths = set()
    for rid, spec in planned.items():
        row = actual[rid]
        require(all(row[k] == v for k, v in spec.items()), "EEG plan/materialization row mismatch")
        name = e4.relpath(spec["path"])
        if spec["kind"] == "raw":
            entry = expected[name]
            require(entry == {"bytes": spec["declared_bytes"], "sha256": spec["source_sha256"]}, "Raw EEG byte binding mismatch")
            path = materialized / "datasets" / eeg.ACCESSION / name
            raw_paths.add(name)
        else:
            require(spec["kind"] == "published_derivative", "Unexpected EEG input kind")
            path = workflow / "published_inputs" / name
        require(path.is_file() and path.stat().st_size == spec["declared_bytes"] and digest(path) == spec["source_sha256"], "EEG input bytes mismatch")
    require(raw_paths == {p for p in expected if p.endswith("_eeg.set")} and len(raw_paths) == 2, "Raw EEG projection mismatch")
    require(Counter((x["participant_id"], x["kind"]) for x in planned.values()) == Counter((p,k) for p in plan["participants"] for k in ("raw","published_derivative")), "EEG participant/input mismatch")
    return planned, sorted(raw_paths)


def workflow_rows(materialized, expected, plan_path, workflow):
    plan = read(plan_path)
    summary_path = workflow / "summary.json"
    summary = read(summary_path)
    require(summary["status"] == "completed" and summary["design"] == plan["design"] and summary["git_commit"] == plan["git_commit"]
            and summary["plan_sha256"] == digest(plan_path), "Workflow summary/plan mismatch")
    inputs, raw_paths = verify_workflow_files(plan, materialized, expected, workflow)
    verify_hashes(workflow / "config", summary["config_hashes"])
    verify_hashes(workflow / "independent_reference", summary["reference_hashes"])
    verify_hashes(workflow, summary["observed_artifact_hashes"])
    cases = inventory_by(summary["cases"], lambda c: c["case"])
    require(set(cases) == set(CASES), "Unexpected EEG control inventory")
    schema = load_schema(workflow / "config/schema.json")
    observed = workflow / "audits/observed"
    base = load_manifest_bundle(observed / "candidate", schema)
    ledger, _ = load_prediction_memberships(observed / "prediction_membership.tsv")
    events = read(workflow / "observed_execution_events.json")
    qc_ids = {}
    for rid, row in inputs.items():
        f = eeg.one([f for f in base["file_references"] if f["file_ref_id"] == row["file_ref_id"]], "workflow source file")
        require(f["file_path"] == row["path"] and f["verified_content_hash"] == row["source_sha256"], "Workflow source file record mismatch")
        if row["kind"] == "raw":
            a = eeg.one([a for a in base["acquisitions"] if a["acquisition_id"] == rid], "workflow raw acquisition")
            require(a["source_file_ref_id"] == row["file_ref_id"] and a["participant_id"] == row["participant_id"], "Workflow raw acquisition binding mismatch")
        d = eeg.one([d for d in base["derivatives"] if d["pipeline_version"] == "rcis_real_eeg_qc_1.0" and json.loads(d["declared_parent_ids"]) == [rid]], "new local QC derivative")
        path = workflow / e4.relpath(d["derivative_path"])
        require(digest(path) == d["derivative_hash"] and read(path)["input_sha256"] == row["source_sha256"], "QC derivative file binding mismatch")
        qc_ids[rid] = d["derivative_id"]
    # Regenerate all candidate and evidence differences from the observed workflow,
    # then check exact saved table/ledger equality; no mutation is saved or rerun.
    rows = []
    for name, tables, contributions, ref_on, truth in eeg.positional_controls(base, ledger, events, qc_ids):
        c = cases[name]
        dest = workflow / "audits" / name
        require(c["expected_control"] == truth and c["independent_reference_supplied"] is ref_on, "Workflow control contract mismatch")
        verify_hashes(dest, c["artifacts"])
        actual_t = load_manifest_bundle(dest / "candidate", schema)
        actual_ledger, _ = load_prediction_memberships(dest / "prediction_membership.tsv")
        require(actual_t == tables and actual_ledger == contributions and read(dest / "control_truth.json") == truth, "Workflow candidate differs from predeclared control")
        require(actual_t["acquisitions"] == base["acquisitions"] and actual_t["file_references"] == base["file_references"], "Raw projection changed across analytical controls")
        audit_path = dest / "audit.json"
        require(digest(audit_path) == c["audit_sha256"], "Workflow audit digest mismatch")
        audit = read(audit_path)
        for policy in ("join", "pairing", "lineage", "split", "metric"):
            require(audit[policy+"_policy_sha256"] == summary["config_hashes"][policy+"_policy.json"], "Workflow audit policy binding mismatch")
        reference_hashes = load_metric_reference(workflow / "independent_reference")[1] if ref_on else None
        require(audit["prediction_membership_sha256"] == digest(dest / "prediction_membership.tsv")
                and audit["metric_reference_manifest_hashes"] == reference_hashes, "Workflow audit evidence binding mismatch")
        per, total = status_counts(audit)
        require(per == c["status_counts"] and eeg.check_control(audit, truth) is c["expected_control_observed"], "Workflow raw audit and summary mismatch")
        require(not truth or eeg.check_control(audit, truth) is True, "Workflow control not observed")
        target = None if name == "observed" else {"hash_claim_conflict":"I4", "split_copy":"I5", "coordinated_omission":"I6", "coordinated_omission_reference_withheld":"I6"}[name]
        outcome = "observed_statuses" if target is None else "target_unverifiable" if name.endswith("reference_withheld") else "localized_confirmed_violation"
        rows.append(dict(case=name, dataset=eeg.ACCESSION, target_invariant=target, outcome=outcome,
                         status_counts=total, per_invariant=per, expected_control=truth, audit_sha256=digest(audit_path),
                         independent_reference_supplied=ref_on, auditor_wall_seconds=c["auditor_wall_seconds"], core_audit_seconds=c["core_audit_seconds"]))
    return dict(rows=rows, participants=plan["participants"], raw_paths=raw_paths, raw_projection_verified=True,
                binding=[binding(plan_path),binding(summary_path),binding(materialized / "materialization_report.json")],
                config_hashes=summary["config_hashes"], reference_hashes=summary["reference_hashes"],
                qualification="actual EEG QC with controlled manifest-only edits; no historical prediction or historical parent verification")


def matrix(external_rows, workflow):
    """Tool x scenario observations, never a pooled accuracy table."""
    rows = []
    for name in sorted({x["case_id"] for x in external_rows}):
        tools = {x["method"]: {"applicability":x["applicability"],"outcome":x["outcome"],"execution":"saved_E4" if x["applicability"]=="applicable" else "none"}
                 for x in external_rows if x["case_id"] == name}
        # The frozen auditor has no BIDS metadata-schema/parameter grouping
        # checks. On the raw reference there is no analytical target by itself.
        tools["identityguard"] = dict(applicability="not_applicable", outcome="not_applicable", execution="none")
        rows.append(dict(scenario=name, layer="BIDS_file_metadata", dataset=name.split("__")[0], tools=tools))
    ref = {r["method"]:r for r in external_rows if r["case_id"] == "ds004504__reference"}
    require(set(ref) == set(e4.METHODS) and workflow["raw_projection_verified"], "Cannot link raw EEG reference")
    for row in workflow["rows"]:
        tools = {method:dict(applicability="not_applicable", outcome="not_applicable", execution="none",
                    shared_raw_reference=ref[method]["case_id"], shared_raw_reference_outcome=ref[method]["outcome"],
                    qualification="raw projection unchanged; reference is reused, not a new tool run or target miss") for method in e4.METHODS}
        tools["identityguard"] = dict(applicability="applicable", outcome=row["outcome"], execution="saved_workflow_audit")
        rows.append(dict(scenario="EEG_QC__"+row["case"], layer="analytical_manifest", dataset=eeg.ACCESSION, tools=tools))
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("materialized-root", "e4-plan", "prior-reference-root", "reference-root", "fault-root", "workflow-plan", "workflow-root", "output"):
        p.add_argument("--" + key, required=True, type=Path)
    a = p.parse_args()
    start = time.perf_counter()
    commit, status = git_info(); source_guard(commit, status, FREEZE)
    roots = [x.resolve() for x in (a.materialized_root, a.prior_reference_root, a.reference_root, a.fault_root, a.workflow_root)]
    out = a.output.resolve()
    require(not out.exists() and all(out != r and r not in out.parents for r in roots) and out not in (a.e4_plan.resolve(),a.workflow_plan.resolve()), "Choose a new output separate from all inputs")
    plan, expected, ext = external(roots[0], a.e4_plan, roots[1], roots[2], roots[3])
    wf = workflow_rows(roots[0], expected[eeg.ACCESSION], a.workflow_plan, roots[4])
    scenarios = matrix(ext["rows"], wf)
    for accession, files in expected.items():
        e4.verify_tree(roots[0] / "datasets" / accession, files)
    # Verify the observed workflow file/config/evidence set a second time.
    verify_workflow_files(read(a.workflow_plan), roots[0], expected[eeg.ACCESSION], roots[4])
    for item in ext["bindings"] + wf["binding"]:
        require(digest(Path(item["path"])) == item["sha256"], "Source index changed during recount")
    counts = dict(Counter(r["outcome"] for r in ext["rows"]))
    report = dict(status="verified", frozen_commit=FREEZE, git_commit=commit, e4=ext, workflow=wf, scenarios=scenarios,
                  external_outcome_counts=counts, e4_scheduled=len(ext["rows"]), e4_applicable=sum(r["applicability"]=="applicable" for r in ext["rows"]),
                  workflow_cases=len(wf["rows"]), shared_eeg_cohort=True, elapsed_recount_seconds=time.perf_counter()-start,
                  interpretation="Layered capability comparison, not common detection accuracy. MRI metadata cases have a separate cohort. A1 PEARL pairing is not claimed to share the E4 subset. No new external execution.")
    write_json(out, report)
    print(json.dumps({k:v for k,v in report.items() if k not in ("e4","workflow","scenarios")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
