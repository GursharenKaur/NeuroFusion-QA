"""Read-only reconciliation of the archived V1 canonical benchmark and rerun."""
from __future__ import annotations

import argparse
import csv
from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

from neurofusion_qa.benchmark import (
    BENCHMARK_OUTPUT_NAMES, evaluate_benchmark_findings, evaluate_baseline_predictions,
)
from neurofusion_qa.identity import Finding
from neurofusion_qa.reporting import AuditReport
from neurofusion_qa import benchmark, identity, reporting

FREEZE = "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee"
FAMILIES = (
    "C1_namespace_stripping", "C2_canonicalization_collision",
    "C3_duplicate_propagation", "C4_cross_modal_permutation",
    "C5_subject_split_leakage", "C6_denominator_mismatch",
)
DESIGN = ("corruption", "people", "modalities", "sessions", "runs_per_modality", "severity", "seed")
LOGS = ("config_sha256.txt", "dependencies.txt", "execution.log", "git_commit.txt")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    h = sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows


def index_csv(rows):
    result = {}
    for r in rows:
        key = r["experiment_id"]
        require(key and key not in result, "Missing or duplicate CSV experiment ID: " + key)
        result[key] = r
    return result


def row_check(row, expected, label):
    for field, value in expected.items():
        require(field in row and row[field] == ("" if value is None else str(value)),
                label + " mismatch: " + field)


def visible_artifacts(root):
    return {p.name: p for p in root.iterdir()
            if p.is_dir() and (p / "completed.json").is_file()}


def inspect_job(directory, summary_row, receipt=None):
    marker_file = directory / "completed.json"
    marker = read(marker_file)
    marker_sha = digest(marker_file)
    hashes = marker["output_hashes"]
    require(set(hashes) == set(BENCHMARK_OUTPUT_NAMES), "Required artifact hash inventory differs")
    for name in BENCHMARK_OUTPUT_NAMES:
        require(digest(directory / name) == hashes[name], "Artifact hash mismatch: " + name)
    job = marker["job"]
    metrics, truth, audit, baselines, baseline_eval = (
        read(directory / filename) for filename in
        ("metrics.json", "truth.json", "audit_report.json", "baselines.json", "baseline_evaluation.json")
    )
    key = directory.name
    require(key == marker["experiment_id"] == job["experiment_id"] == metrics["experiment_id"],
            "Experiment identity mismatch")
    require(all(metrics[k] == job[k] for k in (*DESIGN, "affected_count")), "Job design mismatch")
    require(job["corruption"] == truth["corruption"] and job["seed"] == truth["seed"],
            "Truth design mismatch")
    require(job["corruption"] in FAMILIES, "Unexpected legacy family")
    require(metrics["rule_outputs"] == audit, "Metrics audit copy mismatch")
    require(metrics["config_sha256"] == hashes["config.snapshot.yaml"], "Snapshot digest mismatch")
    parent_hash = (directory / "parent_manifest.sha256").read_text(encoding="utf-8").strip()
    require(parent_hash == metrics["parent_manifest_sha256"] == truth["parent_manifest_sha256"],
            "Parent manifest digest disagreement")
    provenance = dict(line.split("=", 1) for line in (directory / "git_commit.txt").read_text(encoding="utf-8").splitlines())
    require(all(metrics[k] == provenance[k] for k in ("git_commit", "working_tree_status", "python_source_tree_sha256")),
            "Code provenance metadata differs")
    require(marker["runtime_seconds"] == metrics["runtime_seconds"]
            and marker["peak_memory_bytes"] == metrics["peak_memory_bytes"], "Measurement disagreement")
    # The archived V1 evaluator scores V1 findings and V1 truth, never V2 statuses.
    findings = tuple(Finding(**f) for f in audit["findings"])
    require(AuditReport(findings).summary() == audit["summary"], "Audit finding counts mismatch")
    score = asdict(evaluate_benchmark_findings(findings, truth))
    require(score == metrics["detection"] == marker["detection"], "Recomputed V1 detection/localization differs")
    require(evaluate_baseline_predictions(baselines, truth) == baseline_eval,
            "Recomputed V1 baseline evaluation differs")
    expected = {k: job[k] for k in ("experiment_id", *DESIGN, "affected_count")}
    expected.update({k: score[k] for k in (
        "detected", "expected_violation_detected", "failure_type_correct",
        "expected_violation_count", "detected_expected_violation_count",
        "localization_true_positives", "localization_false_positives")})
    expected.update(truth_affected_key_count=len(truth["affected_keys"]),
                    runtime_seconds=metrics["runtime_seconds"], peak_memory_bytes=metrics["peak_memory_bytes"],
                    artifact_hashes_valid=True, artifact_errors="",
                    baseline_evaluation_status=baseline_eval["status"],
                    baseline_scored_count=baseline_eval["scored_baseline_count"])
    require(len(truth["affected_keys"]) == score["affected_key_count"],
            "Truth contains repeated affected keys: legacy summary and unique-key denominator differ")
    row_check(summary_row, expected, "Saved summary CSV")
    if receipt is not None:
        row_check(receipt, {k: job[k] for k in ("experiment_id", "corruption", "seed", "people", "severity")},
                  "Canonical selection receipt")
        row_check(receipt, dict(
            source_kind="corrected_C3" if job["corruption"] == FAMILIES[2] else "original",
            config_sha256=marker["config_sha256"],
            completed_json_sha256=marker_sha, git_commit_file_sha256=hashes["git_commit.txt"],
            artifact_hashes_valid=True), "Canonical selection receipt")
    return dict(experiment_id=key, status="verified", design={k: job[k] for k in (*DESIGN, "affected_count")},
                score=score, baseline_status=baseline_eval["status"],
                baseline_evaluation_sha256=hashes["baseline_evaluation.json"],
                truth_sha256=hashes["truth.json"], corrupted_manifest_sha256=hashes["corrupted_manifest.tsv"],
                completed_sha256=marker_sha, parent_manifest_sha256=parent_hash,
                config_sha256=marker["config_sha256"], config_snapshot_sha256=hashes["config.snapshot.yaml"],
                git_commit=metrics["git_commit"], source_tree_sha256=metrics["python_source_tree_sha256"],
                working_tree_status=metrics["working_tree_status"])


def aggregate(rows):
    result = {}
    for family in FAMILIES:
        g = [r["score"] for r in rows if r["status"] == "verified" and r["design"]["corruption"] == family]
        n = len(g)
        detected = sum(s["expected_violation_detected"] for s in g)
        typed = sum(s["failure_type_correct"] for s in g)
        tp = sum(s["localization_true_positives"] for s in g)
        fp = sum(s["localization_false_positives"] for s in g)
        affected = sum(s["affected_key_count"] for s in g)
        result[family] = dict(valid_jobs=n, expected_violation_detection_successes=detected,
            expected_violation_detection_trials=n, expected_violation_detection_rate=detected / n if n else None,
            failure_type_correct_jobs=typed, failure_type_accuracy_trials=n,
            failure_type_accuracy=typed / n if n else None,
            localization_true_positives=tp, localization_false_positives=fp,
            affected_key_denominator=affected, affected_key_recall=tp / affected if affected else None,
            localization_precision_denominator=tp+fp, localization_precision=tp/(tp+fp) if tp+fp else None)
    return result


def inspect_run(root, *, original, expected_per_family=100):
    root = Path(root)
    summary_csv = root / "summary/benchmark_summary.csv"
    summary_json = root / "summary/benchmark_summary.json"
    summary_rows = index_csv(read_csv(summary_csv))
    folders = visible_artifacts(root)
    saved = read(summary_json)
    issues = []
    expected = expected_per_family * len(FAMILIES)
    receipts, selection = {}, None
    artifacts = {"summary_csv": digest(summary_csv), "summary_json": digest(summary_json)}
    if original:
        manifest = root / "provenance_manifest.csv"
        meta = root / "CANONICAL_DATASET_PROVENANCE.json"
        receipts = index_csv(read_csv(manifest))
        selection = read(meta)
        artifacts.update(canonical_provenance_manifest=digest(manifest), canonical_metadata=digest(meta))
        if set(receipts) != set(summary_rows):
            issues.append("Canonical provenance inventory differs from summary")
        if selection["unique_job_count"] != expected or selection["jobs_per_corruption"] != {
            c: expected_per_family for c in FAMILIES
        }:
            issues.append("Canonical selection metadata does not match expected schedule")
    if set(summary_rows) != set(folders):
        issues.append("Completion-directory inventory differs from summary CSV")
    if len(summary_rows) != expected or len(folders) != expected:
        issues.append("Unexpected schedule size")
    jobs = []
    for i, key in enumerate(sorted(set(summary_rows) | set(folders) | set(receipts)), 1):
        try:
            jobs.append(inspect_job(folders[key], summary_rows[key], receipts[key] if original else None))
        except Exception as exc:
            jobs.append(dict(experiment_id=key, status="invalid", reason=f"{type(exc).__name__}: {exc}"))
        if i % 50 == 0:
            print(f"{root.name}: {i} configurations inspected", flush=True)
    groups = aggregate(jobs)
    verified = [r for r in jobs if r["status"] == "verified"]
    design_keys = [tuple(r["design"][k] for k in DESIGN) for r in verified]
    if len(set(design_keys)) != len(design_keys):
        issues.append("Duplicate configuration design keys")
    if any(g["valid_jobs"] != expected_per_family for g in groups.values()):
        issues.append("Unexpected valid count by corruption family")
    for field, value in dict(completed_directories_found=len(folders), jobs_summarized=len(summary_rows),
                             valid_jobs=len(verified), invalid_jobs=len(jobs)-len(verified)).items():
        if saved.get(field) != value:
            issues.append("Saved summary JSON mismatch: " + field)
    for family, group in groups.items():
        for field, value in group.items():
            if saved.get("aggregate_by_corruption", {}).get(family, {}).get(field) != value:
                issues.append(f"Saved summary JSON mismatch: {family}/{field}")
    return dict(root=str(root), scheduled=expected, discovered=len(folders), summary_rows=len(summary_rows),
                verified=len(verified), failed=len(jobs)-len(verified), issues=issues,
                artifact_sha256=artifacts, canonical_selection=selection, groups=groups, jobs=jobs,
                git_commits=dict(Counter(r["git_commit"] for r in verified)),
                source_tree_sha256=dict(Counter(r["source_tree_sha256"] for r in verified)),
                working_tree_status=dict(Counter(r["working_tree_status"] for r in verified)),
                config_sha256=dict(Counter(r["config_sha256"] for r in verified)),
                baseline_status_counts=dict(Counter(r["baseline_status"] for r in verified)))


def compare_runs(a, b):
    def keyed(run):
        result = {}
        for r in run["jobs"]:
            if r["status"] == "verified":
                key = tuple(r["design"][k] for k in DESIGN)
                require(key not in result, "Duplicate verified design keys")
                result[key] = r
        return result
    x, y = keyed(a), keyed(b)
    matches = []
    for k in sorted(x.keys() & y.keys()):
        p, q = x[k], y[k]
        matches.append(dict(experiment_id=p["experiment_id"], reproduction_id=q["experiment_id"],
            affected_count_equal=p["design"]["affected_count"] == q["design"]["affected_count"],
            score_exact=p["score"] == q["score"],
            truth_bytes_equal=p["truth_sha256"] == q["truth_sha256"],
            corrupted_manifest_bytes_equal=p["corrupted_manifest_sha256"] == q["corrupted_manifest_sha256"],
            parent_manifest_digest_equal=p["parent_manifest_sha256"] == q["parent_manifest_sha256"],
            baseline_evaluation_bytes_equal=p["baseline_evaluation_sha256"] == q["baseline_evaluation_sha256"]))
    return dict(matched_designs=len(matches),
                missing_in_reproduction=[list(k) for k in sorted(x.keys()-y.keys())],
                unexpected_in_reproduction=[list(k) for k in sorted(y.keys()-x.keys())],
                **{k: sum(r[k] for r in matches) for k in (
                    "affected_count_equal", "score_exact", "truth_bytes_equal",
                    "corrupted_manifest_bytes_equal", "parent_manifest_digest_equal",
                    "baseline_evaluation_bytes_equal")}, matches=matches)


def provenance_guard():
    root = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()).resolve()
    require(subprocess.check_output(["git", "rev-parse", "identityguard-v2-evaluation-freeze-20261221^{commit}"],
                                    text=True).strip() == FREEZE, "Unexpected freeze tag")
    require(not subprocess.check_output(["git", "status", "--porcelain"], text=True).strip(),
            "Run on a clean committed revision")
    # Check exactly the V1 replay source (plus its imports through frozen src).
    require(subprocess.run(["git", "merge-base", "--is-ancestor", FREEZE, "HEAD"]).returncode == 0,
            "Revision must descend from freeze")
    frozen_paths = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", FREEZE, "src"], text=True).splitlines()
    require(subprocess.run(["git", "diff", "--exit-code", FREEZE, "HEAD", "--", *frozen_paths],
                           capture_output=True).returncode == 0, "Frozen V1 source changed")
    for module in (benchmark, identity, reporting):
        require(Path(module.__file__).resolve() == root / "src/neurofusion_qa" / (module.__name__.split(".")[-1]+".py"),
                "Imported evaluator outside verified checkout")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--original-root", type=Path, required=True)
    p.add_argument("--reproduction-root", type=Path, required=True)
    p.add_argument("--reproduction-logs", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    start = time.perf_counter()
    head = provenance_guard()
    require(a.original_root.resolve() != a.reproduction_root.resolve(), "Original and rerun must differ")
    require(not a.output.exists(), "Refusing to replace an existing report")
    require(not any(root.resolve() in a.output.resolve().parents for root in
                    (a.original_root, a.reproduction_root, a.reproduction_logs)),
            "Output must be outside archived benchmark and log roots")
    # Do not silently discard missing provenance logs.
    log_hashes = {name: digest(a.reproduction_logs / name) for name in LOGS}
    original = inspect_run(a.original_root, original=True)
    reproduction = inspect_run(a.reproduction_root, original=False)
    try:
        comparison = compare_runs(original, reproduction)
    except ValueError as exc:
        comparison = dict(matched_designs=0, affected_count_equal=0, score_exact=0,
                          missing_in_reproduction=[], unexpected_in_reproduction=[], error=str(exc))
    verified = all(r["verified"] == r["scheduled"] == 600 and r["failed"] == 0 and not r["issues"]
                   for r in (original, reproduction))
    matched = (comparison["matched_designs"] == comparison["affected_count_equal"] ==
               comparison["score_exact"] == 600 and not comparison["missing_in_reproduction"]
               and not comparison["unexpected_in_reproduction"])
    result = dict(status="verified" if verified and matched else "requires_review",
                  frozen_commit=FREEZE, reporting_commit=head, reporting_script_sha256=digest(Path(__file__)),
                  elapsed_recount_seconds=time.perf_counter()-start,
                  disposition="retained as reproduced historical V1 synthetic benchmark; superseded as primary evaluation by V2",
                  assessment_unit="V1 corruption configurations and legacy affected keys; separate from V2 finding/record units",
                  qualification="Raw-output score replay, not a new detector execution or biological ground truth. Byte equality is descriptive; rerun timing and environment may differ. Archived baseline scoring is baseline-specific.",
                  reproduction_log_sha256=log_hashes,
                  original=original, reproduction=reproduction, comparison=comparison)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    print(json.dumps(dict(status=result["status"], original_verified=original["verified"],
          reproduction_verified=reproduction["verified"], matched_designs=comparison["matched_designs"],
          exact_score_matches=comparison["score_exact"], original_issues=original["issues"],
          reproduction_issues=reproduction["issues"], elapsed_recount_seconds=result["elapsed_recount_seconds"]), indent=2))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    sys.exit(main())
