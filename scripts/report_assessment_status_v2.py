"""Recompute emitted assessment counts from hash-verified saved reports.

Never treat a finding count as a count of unique records or all attempted checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

STATUSES = ("confirmed_violation", "unverifiable", "valid_relationship", "not_applicable")
INVARIANTS = tuple(f"I{i}" for i in range(1, 7))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bound(path, digest):
    path = Path(path)
    if not digest or sha256(path) != digest:
        raise ValueError(f"Missing or mismatched artifact hash: {path}")
    return json.loads(path.read_bytes())


def report_counts(report):
    counts = {i: Counter() for i in INVARIANTS}
    for f in report["findings"]:
        inv, status = f["invariant"], f["status"]
        if inv not in counts or status not in STATUSES:
            raise ValueError(f"Unknown assessment: {inv}/{status}")
        counts[inv][status] += 1
    total = sum(counts.values(), Counter())
    expected = {"finding_count": sum(total.values()),
                "confirmed_violation_count": total["confirmed_violation"],
                "unverifiable_count": total["unverifiable"]}
    for k, v in expected.items():
        if report[k] != v:
            raise ValueError(f"{k} inconsistent with raw findings")
    if dict(total) != report["findings_by_status"]:
        raise ValueError("Status summary inconsistent with raw findings")
    for inv, by_status in report["findings_by_family_and_status"].items():
        if inv not in counts or dict(counts[inv]) != by_status:
            raise ValueError(f"Inconsistent invariant summary: {inv}")
    if set(inv for inv, c in counts.items() if c) - set(report["findings_by_family_and_status"]):
        raise ValueError("Finding invariant missing from report summary")
    return counts


def summarize(c):
    n = sum(c[s] for s in STATUSES if s != "not_applicable")
    return {**{s: c[s] for s in STATUSES}, "applicable_emitted_findings": n,
            "unverifiable_fraction": c["unverifiable"] / n if n else None,
            "decided_fraction_of_applicable_emitted_findings":
                (c["confirmed_violation"] + c["valid_relationship"]) / n if n else None}


def mutation_metadata(mutations):
    """Distinguish final-candidate mutation coordinates from E5 edit-time coordinates.

    E5 can perform multiple field edits and deletions; an edit-time row index is
    not a stable final-candidate record identity and must not be counted as such.
    """
    if not isinstance(mutations, list):
        raise ValueError("Mutation records must be a list")
    if not mutations:
        return dict(mutation_operations=0, mutation_coordinate_unit="none",
                    mutated_rows=0, edit_time_coordinate_count=None)
    layouts = set()
    coordinates = set()
    for m in mutations:
        if not isinstance(m, dict):
            raise ValueError("Malformed mutation record")
        fields = set(m) & {"row_index", "row"}
        if len(fields) != 1:
            raise ValueError("Mutation must declare exactly one row-coordinate field")
        field = fields.pop()
        table, position = m.get("table"), m[field]
        if not isinstance(table, str) or not table.strip() or type(position) is not int or position < 0:
            raise ValueError("Invalid mutation table or row coordinate")
        layouts.add(field)
        coordinates.add((table, position))
    if len(layouts) != 1:
        raise ValueError("Mixed row-coordinate layouts within one truth artifact")
    legacy = layouts == {"row"}
    return dict(mutation_operations=len(mutations),
                mutation_coordinate_unit="edit_time_table_row" if legacy else "target_table_row_index",
                mutated_rows=None if legacy else len(coordinates),
                edit_time_coordinate_count=len(coordinates) if legacy else None)


def collect(indexes):
    jobs = []
    groups = defaultdict(Counter)
    seen = set()
    for benchmark, path in indexes:
        path = Path(path)
        idx = json.loads(path.read_bytes())
        for j in idx["jobs"]:
            eid = j["experiment_id"]
            if (benchmark, eid) in seen:
                raise ValueError(f"Duplicate job: {benchmark}/{eid}")
            seen.add((benchmark, eid))
            row = dict(benchmark=benchmark, experiment_id=eid, dataset=j["dataset"],
                       family=j["corruption_family"], execution_status=j["execution_status"],
                       audit_sha256=j.get("audit_sha256"), truth_sha256=j.get("truth_sha256"))
            jobs.append(row)
            if j["execution_status"] != "completed":
                continue
            try:
                truth = bound(j["truth_path"], j["truth_sha256"])
                if (truth["experiment_id"], truth["dataset"], truth["corruption_family"]) != (
                        eid, j["dataset"], j["corruption_family"]):
                    raise ValueError("Truth identity mismatch")
                row["requested_severity"] = truth.get("requested_severity")
                for key in ("actual_affected_count", "eligible_count", "actual_severity", "severity_kind"):
                    row[key] = truth.get(key)
                row.update(mutation_metadata(truth.get("mutations", [])))
                counts = report_counts(bound(j["audit_path"], j["audit_sha256"]))
                row["by_invariant"] = {inv: summarize(c) for inv, c in counts.items()}
                row["total"] = summarize(sum(counts.values(), Counter()))
                row["status"] = "verified"
                for dataset, family, severity in {
                        (None, None, None), (j["dataset"], None, None),
                        (j["dataset"], j["corruption_family"], None),
                        (j["dataset"], j["corruption_family"], row["requested_severity"])}:
                    for inv, c in [*counts.items(), ("ALL", sum(counts.values(), Counter()))]:
                        groups[(benchmark, dataset, family, severity, inv)].update(c)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                row["status"] = "invalid"
                row["reason"] = str(exc)
    by_benchmark = defaultdict(Counter)
    for job in jobs:
        c = by_benchmark[job["benchmark"]]
        c["scheduled"] += 1
        c["verified"] += job.get("status") == "verified"
        c["invalid"] += job.get("status") == "invalid"
        c["not_completed"] += job["execution_status"] != "completed"
    return dict(assessment_unit="emitted finding group (one finding object per audit report)",
                interpretation="Counts exclude non-emitted passing checks. Not applicable is excluded "
                               "from fraction denominators. Do not infer record-level verification coverage.",
                scheduled=len(jobs), verified=sum(j.get("status") == "verified" for j in jobs),
                benchmark_verification={b: dict(c) for b,c in sorted(by_benchmark.items())},
                grouping_dataset_unit="injected/configuration dataset label, not record-resolved finding attribution",
                groups=[dict(benchmark=k[0], dataset=k[1], family=k[2], severity=k[3],
                             invariant=k[4], **summarize(v))
                        for k, v in sorted(groups.items(), key=lambda kv: str(kv[0]))],
                jobs=jobs)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--index", nargs=2, action="append", required=True,
                   metavar=("BENCHMARK", "JOBS_INDEX"))
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = collect(a.index)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(json.dumps({k: v for k, v in result.items() if k not in ("groups", "jobs")}, indent=2))
    return int(result["verified"] != result["scheduled"])


if __name__ == "__main__":
    raise SystemExit(main())
