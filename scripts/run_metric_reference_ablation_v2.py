"""Matched I6 experiment: remove only the independent population reference."""
from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import neurofusion_qa.denominator_v2 as denominator
import neurofusion_qa.evaluation_v2 as evaluation
import neurofusion_qa.manifest_v2 as manifest
from neurofusion_qa.clean_controls_v2 import digest, write_json

try:
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
    from scripts.run_enhanced_relational_baseline_v2 import verify_frozen_source
except ModuleNotFoundError:
    from run_clean_controls_v2 import git_info, verify_hashes
    from run_enhanced_relational_baseline_v2 import verify_frozen_source

FREEZE = "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee"
E5_HARNESS = "610d404245c9cbabcf2cee1ecd79d5ba593e1760"
STATUSES = ("confirmed_violation", "unverifiable", "valid_relationship", "not_applicable")
E5_FAMILIES = {"C1+C3": 5, "C2+C3": 5, "C3+C4": 5, "C5+C6": 5,
               "C5+C6_coordinated_omission": 5, "C3+C5+withheld_source_evidence": 5, "clean": 3}
FORMAL_COUNTS = {"E2": {"clean": 100}, "E3B": {"C4": 20, "C5": 40, "C6": 40}, "E5": E5_FAMILIES}


def read(path):
    return json.loads(Path(path).read_bytes())


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def report(findings):
    # Match the original JSON representation (tuples and string enums).
    findings = json.loads(canonical([asdict(f) for f in findings]))
    counts = Counter(f["status"] for f in findings)
    return dict(families_executed=["I6"], findings=findings, finding_count=len(findings),
                confirmed_violation_count=counts["confirmed_violation"],
                unverifiable_count=counts["unverifiable"], findings_by_status=dict(counts))


def project_truth(truth, withheld=False):
    scoped = dict(truth)
    scoped["families_required"] = ["I6"]
    scoped["expected_findings"] = [f for f in truth["expected_findings"] if f["invariant"] == "I6"]
    if truth.get("negative_units") is not None:
        scoped["negative_units"] = [r for r in truth["negative_units"] if r["invariant"] == "I6"]
    if withheld:
        # The original truth does not enumerate all abstentions after intervention.
        # Keep the original complete-reference positive oracle unchanged.
        scoped["unverifiable_expected_complete"] = False
    return scoped


def context_key(f):
    e = f["evidence"]
    key = [f["rule_id"], f["table"], e.get("population_id"), e.get("metric_id")]
    # Policy-unavailable rows have no configured group/metric context.
    if e.get("population_id") is None and e.get("metric_id") is None:
        key.extend([f["record_ids"], f["row_indices"]])
    return canonical(key)


def transitions(full, withheld):
    def keyed(report_):
        rows = report_["findings"]
        result = {context_key(f): f for f in rows}
        if len(result) != len(rows):
            raise ValueError("Ambiguous I6 rule/context identity")
        return result
    a, b = keyed(full), keyed(withheld)
    if a.keys() != b.keys():
        raise ValueError("Reference removal changed the I6 assessment context population")
    result = []
    for k in sorted(a):
        x, y = a[k], b[k]
        missing_x = set(x["evidence"].get("missing_sample_ids", []))
        missing_y = set(y["evidence"].get("missing_sample_ids", []))
        result.append(dict(context=json.loads(k), full_status=x["status"], withheld_status=y["status"],
                           full_missing_sample_ids=sorted(missing_x), withheld_missing_sample_ids=sorted(missing_y),
                           lost_missing_sample_ids=sorted(missing_x - missing_y),
                           full_violations=x["evidence"].get("violations", []),
                           withheld_violations=y["evidence"].get("violations", []),
                           withheld_unverifiable_reasons=y["evidence"].get("unverifiable_reasons", [])))
    return result


def compare_original(full, original, hashes):
    if "I6" not in original["families_executed"]:
        raise ValueError("Original audit did not execute I6")
    for k, value in hashes.items():
        if original.get(k) != value:
            raise ValueError("Original I6 input hash mismatch: " + k)
    if sorted(map(canonical, full["findings"])) != sorted(
        canonical(f) for f in original["findings"] if f["invariant"] == "I6"
    ):
        raise ValueError("Full-reference I6 findings did not exactly reproduce the original audit")


def source_guard(commit, status, frozen):
    if frozen != FREEZE or not commit or status != "":
        raise ValueError("Formal mode requires the original freeze and a clean committed revision")
    verify_frozen_source(frozen)
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()).resolve()
    for module in (denominator, evaluation, manifest):
        if Path(module.__file__).resolve() != root / "src/neurofusion_qa" / (module.__name__.split(".")[-1] + ".py"):
            raise ValueError("Imported source is outside the verified repository")


def check_plan(benchmark, bundle, index_path, mode):
    gp = bundle / "generation_index.json"
    plan, index = read(gp), read(index_path)
    if plan.get("plan_version") != "1.0" or index.get("index_version") != "1.0":
        raise ValueError("Unsupported index version")
    if plan["mode"] != mode or index["mode"] != mode:
        raise ValueError("Development and formal inputs must not be mixed")
    if digest(gp) != index["generation_index_sha256"]:
        raise ValueError("Original execution index is not bound to this generation index")
    if benchmark == "E3B" and plan.get("scope") != "E3_C4_C5_C6":
        raise ValueError("Incorrect E3B scope")
    if benchmark == "E5" and (plan.get("experiment") != "E5" or plan.get("auditor_freeze") != FREEZE):
        raise ValueError("Incorrect E5 freeze or experiment")
    if benchmark == "E2" and (plan.get("experiment") or plan.get("scope", "E2_clean") != "E2_clean"
                             or any(j["corruption_family"] != "clean" for j in plan["jobs"])):
        raise ValueError("Incorrect E2 scope")
    specs = plan["jobs"]
    originals = {j["experiment_id"]: j for j in index["jobs"]}
    if (not specs or len(originals) != len(index["jobs"])
            or len({j["experiment_id"] for j in specs}) != len(specs)
            or set(originals) != {j["experiment_id"] for j in specs}):
        raise ValueError("Original execution and generation inventories differ or contain duplicate IDs")
    if mode == "formal":
        expected_commit = E5_HARNESS if benchmark == "E5" else FREEZE
        if index.get("git_commit") != expected_commit or index.get("git_status") != "":
            raise ValueError(f"{benchmark}: unexpected original execution revision or dirty worktree")
        if Counter(j["corruption_family"] for j in specs) != FORMAL_COUNTS[benchmark]:
            raise ValueError(f"{benchmark}: formal cohort counts differ from the declared design")
        if benchmark == "E3B" and any(j.get("condition") != ("withheld" if j["corruption_family"] == "C4" else "unreviewed_context") for j in specs):
            raise ValueError("E3B must be the original withheld-evidence run")
    return plan, originals, {"benchmark": benchmark, "generation_index_path": str(gp),
                              "generation_index_sha256": digest(gp), "original_jobs_index_path": str(index_path),
                              "original_jobs_index_sha256": digest(index_path), "original_git_commit": index.get("git_commit")}


def audit_pair(benchmark, bundle, plan, spec, original_job, dest):
    case = bundle / spec["directory"]
    candidate = case / "candidate"
    policy = (bundle / "config" if benchmark == "E3B" else case / "audit_inputs") / "metric_policy.json"
    refdir = bundle / "metric_reference" if benchmark == "E3B" else case / "reference"
    prediction = (candidate if benchmark == "E3B" else case / "audit_inputs") / "prediction_membership.tsv"
    original_path = Path(original_job["audit_path"])
    truth_path = case / "truth.json"
    if spec["generation_status"] != "completed" or original_job["execution_status"] != "completed":
        raise ValueError("Incomplete original generation or execution")
    for k in ("experiment_id", "experiment_group", "dataset", "corruption_family"):
        if spec[k] != original_job[k]:
            raise ValueError("Original job identity mismatch: " + k)
    if Path(original_job["truth_path"]).resolve() != truth_path.resolve():
        raise ValueError("Original truth path mismatch")
    bundle_hashes = plan.get("immutable_hashes", plan.get("config_hashes"))
    if not bundle_hashes or not spec.get("input_hashes"):
        raise ValueError("Missing immutable input hashes")
    def verify():
        verify_hashes(bundle, bundle_hashes)
        verify_hashes(case, spec["input_hashes"])
        if digest(truth_path) != spec["truth_sha256"] or spec["truth_sha256"] != original_job["truth_sha256"]:
            raise ValueError("Truth digest mismatch")
        if digest(original_path) != original_job["audit_sha256"]:
            raise ValueError("Original audit digest mismatch")
    verify()
    schema = manifest.load_schema(bundle / "config/schema.json")
    tables = manifest.load_manifest_bundle(candidate, schema)
    policies, policy_sha = denominator.load_metric_policy(policy)
    if refdir.resolve() == candidate.resolve():
        raise ValueError("Reference must be from a separate directory")
    reference, ref_hashes = denominator.load_metric_reference(refdir)
    predictions, prediction_sha = denominator.load_prediction_memberships(prediction)
    hashes = dict(metric_policy_sha256=policy_sha, metric_reference_manifest_hashes=ref_hashes,
                  prediction_membership_sha256=prediction_sha)
    start = time.perf_counter()
    full_findings = denominator.audit_denominator_v2(tables, policies, reference, predictions)
    full_time = time.perf_counter() - start
    full = report(full_findings)
    compare_original(full, read(original_path), hashes)
    start = time.perf_counter()
    withheld_findings = denominator.audit_denominator_v2(tables, policies, None, predictions)
    withheld_time = time.perf_counter() - start
    withheld = report(withheld_findings)
    # Ground truth is read only after both audit calls.
    truth = read(truth_path)
    for k in ("experiment_id", "experiment_group", "dataset", "corruption_family"):
        if truth[k] != spec[k]:
            raise ValueError("Truth identity mismatch: " + k)
    result = dict(full_reference=evaluation.evaluate_configuration(project_truth(truth), full),
                  reference_withheld=evaluation.evaluate_configuration(project_truth(truth, True), withheld),
                  transitions=transitions(full, withheld), full_input_hashes=hashes,
                  withheld_input_hashes={**hashes, "metric_reference_manifest_hashes": None},
                  original_audit_sha256=original_job["audit_sha256"], truth_sha256=spec["truth_sha256"],
                  full_reference_original_exact_match=True, timing_seconds={"full_reference": full_time,
                  "reference_withheld": withheld_time},
                  mutation_metadata={k: truth.get(k) for k in ("requested_severity", "actual_severity",
                      "eligible_count", "actual_affected_count", "variant", "mutation_operations")})
    verify()
    dest.mkdir(parents=True)
    write_json(dest / "full_reference.json", {**full, **hashes})
    write_json(dest / "reference_withheld.json", {**withheld, **result["withheld_input_hashes"]})
    write_json(dest / "comparison.json", result)
    return result, {p.name: digest(p) for p in dest.iterdir()}


def summarize(jobs):
    def group(rows):
        valid = [j for j in rows if j["status"] == "verified"]
        out = dict(scheduled=len(rows), verified=len(valid), failed=len(rows)-len(valid),
                   full_reference_original_exact_matches=len(valid))
        for arm in ("full_reference", "reference_withheld"):
            scores = [j["result"][arm] for j in valid]
            counts = Counter()
            for s in scores:
                counts.update(s["status_counts"])
            positive = [s for s in scores if s["expected_configuration_fault"]]
            negative = [s for s in scores if not s["expected_configuration_fault"]]
            applicable = sum(counts.values()) - counts["not_applicable"]
            per_rule = defaultdict(Counter)
            for score in scores:
                for rule, rule_counts in score["status_counts_by_rule"].items():
                    per_rule[rule].update(rule_counts)
            result = dict(status_counts={s: counts[s] for s in STATUSES},
                          per_rule_status_counts={rule: {s: c[s] for s in STATUSES} for rule, c in sorted(per_rule.items())},
                          applicable_emitted_findings=applicable,
                          decided_fraction=(counts["confirmed_violation"]+counts["valid_relationship"])/applicable if applicable else None,
                          expected_positive_configurations=len(positive),
                          confirmed_positive_configurations=sum(s["detected_configuration_fault"] for s in positive),
                          i6_negative_configurations=len(negative),
                          i6_negative_with_confirmed_findings=sum(s["detected_configuration_fault"] for s in negative))
            for key in ("confirmed_finding_sets", "record_localization", "rule_localization"):
                total = {k: sum(s[key][k] for s in scores) for k in ("tp", "fp", "fn")}
                total["recall_relative_to_full_evidence_oracle"] = total["tp"]/(total["tp"]+total["fn"]) if total["tp"]+total["fn"] else None
                result[key] = total
            out[arm] = result
        changes = [t for j in valid for t in j["result"]["transitions"]]
        out["status_transitions"] = dict(sorted(Counter(t["full_status"]+" -> "+t["withheld_status"] for t in changes).items()))
        out["lost_missing_sample_rule_context_localizations"] = sum(len(t["lost_missing_sample_ids"]) for t in changes)
        return out
    groups = defaultdict(list)
    for job in jobs:
        for key in ((job["benchmark"], None, None), (job["benchmark"], job["corruption_family"], None),
                    (job["benchmark"], job["corruption_family"], job["dataset"])):
            groups[key].append(job)
    strata = defaultdict(list)
    for job in jobs:
        if job["benchmark"] == "E3B":
            strata[(job["dataset"], job["variant"], job["requested_severity"])].append(job)
    return dict(overall=group(jobs), groups=[dict(benchmark=k[0], corruption_family=k[1], dataset=k[2], **group(v))
                                            for k,v in sorted(groups.items(), key=lambda item: canonical(item[0]))],
                e3b_strata=[dict(dataset=k[0], variant=k[1], requested_severity=k[2], **group(v))
                            for k,v in sorted(strata.items(), key=lambda item: canonical(item[0]))])


def run(inputs, output, mode, frozen_commit):
    commit, status = git_info()
    if mode == "formal":
        source_guard(commit, status, frozen_commit)
        if sorted(x[0] for x in inputs) != ["E2", "E3B", "E5"]:
            raise ValueError("Formal mode requires exactly one E2, E3B and E5 input")
    if len({x[0] for x in inputs}) != len(inputs):
        raise ValueError("Duplicate benchmark inputs")
    output = output.resolve()
    plans, jobs, work = [], [], []
    for label, bundle, original in inputs:
        if label not in FORMAL_COUNTS:
            raise ValueError("Unknown benchmark: " + label)
        bundle, original = Path(bundle).resolve(), Path(original).resolve()
        if output == bundle or bundle in output.parents or original.parent == output or original.parent in output.parents:
            raise ValueError("Output must be separate from original artifacts")
        plan, originals, metadata = check_plan(label, bundle, original, mode)
        plans.append(metadata)
        for spec in plan["jobs"]:
            if label == "E3B" and spec["corruption_family"] != "C6":
                continue
            eid = spec["experiment_id"]
            if Path(eid).name != eid or eid in ("", ".", ".."):
                raise ValueError("Unsafe experiment ID")
            job = dict(benchmark=label, experiment_id=eid, dataset=spec["dataset"],
                       corruption_family=spec["corruption_family"], variant=spec.get("variant"),
                       requested_severity=spec.get("requested_severity"), status="scheduled")
            jobs.append(job)
            work.append((label, bundle, plan, spec, originals[eid], job))
    if not jobs:
        raise ValueError("No eligible configurations")
    output.mkdir(parents=True, exist_ok=False)
    index = dict(mode=mode, experiment="A3_I6_independent_reference", assessment_unit="I6 emitted finding group",
                 original_oracle_note="Withheld-arm misses are losses relative to the original full-evidence oracle, not proof that abstention is incorrect.",
                 git_commit=commit, git_status=status, frozen_commit=frozen_commit,
                 python_version=platform.python_version(), input_indexes=plans, jobs=jobs)
    def save():
        tmp = output / "jobs_index.tmp"
        write_json(tmp, index)
        os.replace(tmp, output / "jobs_index.json")
    save()
    for i, (label, bundle, plan, spec, original, job) in enumerate(work, 1):
        start = time.perf_counter()
        try:
            dest = output / "audits" / label / job["experiment_id"]
            result, hashes = audit_pair(label, bundle, plan, spec, original, dest)
            job.update(status="verified", result=result, output_artifact_hashes=hashes,
                       output_directory=str(dest))
        except Exception as exc:
            job.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
        job["elapsed_seconds"] = time.perf_counter() - start
        save()
        print(f"[{i}/{len(jobs)}] {job['experiment_id']}: {job['status']}", flush=True)
    for info in plans:
        for key in ("generation_index", "original_jobs_index"):
            if digest(Path(info[key+"_path"])) != info[key+"_sha256"]:
                raise ValueError("An original index changed during the experiment")
    summary = summarize(jobs)
    summary["mode"] = mode
    summary["jobs_index_sha256"] = digest(output / "jobs_index.json")
    write_json(output / "summary.json", summary)
    print(json.dumps(summary["overall"], indent=2))
    return int(summary["overall"]["failed"] != 0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", nargs=3, action="append", required=True, metavar=("BENCHMARK", "BUNDLE", "ORIGINAL_INDEX"))
    p.add_argument("--output-root", required=True, type=Path)
    p.add_argument("--mode", choices=("development", "formal"), required=True)
    p.add_argument("--frozen-commit")
    args = p.parse_args()
    return run(args.input, args.output_root, args.mode, args.frozen_commit)


if __name__ == "__main__":
    raise SystemExit(main())
