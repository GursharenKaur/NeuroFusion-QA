"""Independent artifact-level evaluator; intentionally imports no auditor code."""
from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter, defaultdict
from pathlib import Path


FAMILIES = ("I1", "I2", "I3", "I4", "I5", "I6")
POSITIVE = "confirmed_violation"
UNKNOWN = "unverifiable"
STATUSES = {POSITIVE, UNKNOWN, "valid_relationship", "not_applicable"}

# Only identity-bearing context fields are compared. Messages and numeric
# evidence do not define the identity of an expected violation.
CONTEXT_FIELDS = {
    "I1": (),
    "I2": ("relationship", "side", "endpoint", "endpoint_value", "left", "right"),
    "I3": (),
    "I4": (),
    "I5": ("analysis_id", "context", "fold", "protected_identity", "candidate_equivalence_id",
           "dataset_namespace", "split_pair"),
    "I6": ("population_id", "metric_id"),
}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _context(f):
    evidence = f["evidence"]
    return {k: evidence[k] for k in CONTEXT_FIELDS[f["invariant"]] if k in evidence}


def _validate_finding(f):
    if not isinstance(f, dict) or not {
        "invariant", "rule_id", "status", "table", "record_ids", "row_indices", "evidence"
    } <= f.keys():
        raise ValueError("Malformed finding/expected finding")
    invariant, rule = f["invariant"], f["rule_id"]
    if invariant not in FAMILIES or not isinstance(rule, str) or not rule.startswith(invariant + "."):
        raise ValueError("Invalid finding invariant/rule")
    if f["status"] not in STATUSES or not _nonempty(f["table"]):
        raise ValueError("Invalid finding status/table")
    ids, indices = f["record_ids"], f["row_indices"]
    if not isinstance(ids, (list, tuple)) or not all(isinstance(x, str) for x in ids):
        raise ValueError("Finding record_ids must be strings")
    if not isinstance(indices, (list, tuple)) or not all(type(i) is int and i >= 0 for i in indices):
        raise ValueError("Finding row indices must be nonnegative integers")
    if indices and len(ids) != len(indices):
        raise ValueError("Finding record IDs and row indices must align")
    if len(indices) != len(set(indices)):
        raise ValueError("Finding repeats a physical row index")
    if not isinstance(f["evidence"], dict):
        raise ValueError("Finding evidence must be an object")
    missing = f["evidence"].get("missing_sample_ids", [])
    if not isinstance(missing, list) or not all(_nonempty(v) for v in missing) or len(missing) != len(set(missing)):
        raise ValueError("Malformed missing-sample evidence")


def locations(f):
    """Atomic localization: preserve row occurrence and distinguish absent units."""
    _validate_finding(f)
    ids, indices = f["record_ids"], f["row_indices"]
    missing = f["evidence"].get("missing_sample_ids", [])
    result = []
    if indices:
        result.extend(("observed_row", rid, i) for rid, i in zip(ids, indices))
    elif not missing:
        result.extend(("record_or_context", rid, None) for rid in ids)
    # A missing expected sample has no observed row number.
    result.extend(("missing_sample", rid, None) for rid in missing)
    return sorted(set(result), key=_json)


def _group_key(f):
    _validate_finding(f)
    return _json([f["invariant"], f["rule_id"], f["status"], f["table"],
                  _context(f), locations(f)])


def _record_keys(f):
    return {_json([f["invariant"], f["table"], *loc]) for loc in locations(f)}


def _atom_keys(f):
    return {_json([f["invariant"], f["rule_id"], f["table"], _context(f), *loc])
            for loc in locations(f)}


def _checked_groups(findings):
    if not isinstance(findings, list):
        raise ValueError("Findings must be a list")
    keys = [_group_key(f) for f in findings]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate finding identities; cannot silently deduplicate audit or truth")
    return set(keys)


def _metrics(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def _compare(expected, observed):
    result = _metrics(len(expected & observed), len(observed - expected), len(expected - observed))
    result["exact_match"] = expected == observed
    return result


def _union(findings, fn):
    return set().union(*(fn(f) for f in findings)) if findings else set()


def _negative_keys(rows):
    if rows is None:
        return None
    if not isinstance(rows, list):
        raise ValueError("negative_units must be a list")
    keys = []
    for r in rows:
        if not isinstance(r, dict) or set(r) != {
            "invariant", "table", "location_kind", "record_id", "row_index"
        }:
            raise ValueError("Malformed explicit negative unit")
        if (r["invariant"] not in FAMILIES or not _nonempty(r["table"]) or
                not isinstance(r["record_id"], str) or
                r["location_kind"] not in {"observed_row", "missing_sample", "record_or_context"}):
            raise ValueError("Invalid negative location")
        i = r["row_index"]
        if ((r["location_kind"] == "observed_row" and (type(i) is not int or i < 0))
                or (r["location_kind"] != "observed_row" and i is not None)):
            raise ValueError("Invalid negative row index")
        keys.append(_json([r["invariant"], r["table"], r["location_kind"], r["record_id"], i]))
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate explicitly defined negative unit")
    return set(keys)


def evaluate_configuration(truth, audit):
    """Compare every confirmed prediction, without consulting truth to filter detections."""
    if not isinstance(truth, dict) or truth.get("truth_version") != "1.0":
        raise ValueError("Unsupported ground-truth contract")
    for key in ("experiment_id", "experiment_group", "dataset", "corruption_family"):
        if not _nonempty(truth.get(key)):
            raise ValueError(f"Missing ground-truth job field {key}")
    complete_unknown = truth.get("unverifiable_expected_complete")
    if type(complete_unknown) is not bool:
        raise ValueError("Declare whether expected unverifiable outcomes are complete")
    expected = truth.get("expected_findings")
    _checked_groups(expected)
    if any(f["status"] not in (POSITIVE, UNKNOWN) for f in expected):
        raise ValueError("Truth findings enumerate confirmed violations and unverifiable outcomes only")
    if not isinstance(audit, dict):
        raise ValueError("Invalid audit artifact")
    required = truth.get("families_required", list(FAMILIES))
    if not isinstance(required, list) or not required or len(set(required)) != len(required) or not set(required) <= set(FAMILIES):
        raise ValueError("Invalid required invariant families")
    executed = audit.get("families_executed")
    if not isinstance(executed, list) or len(executed) != len(set(executed)) or set(executed) != set(required):
        raise ValueError("Audit did not execute the declared invariant population")
    observed = audit.get("findings")
    _checked_groups(observed)
    if any(f["invariant"] not in required for f in expected + observed):
        raise ValueError("Finding belongs to an invariant outside the declared execution scope")
    counts = Counter(f["status"] for f in observed)
    if (audit.get("finding_count") != len(observed)
            or audit.get("confirmed_violation_count") != counts[POSITIVE]
            or audit.get("unverifiable_count") != counts[UNKNOWN]
            or audit.get("findings_by_status") != dict(counts)):
        raise ValueError("Audit summary does not reconcile with its saved findings")

    e = [f for f in expected if f["status"] == POSITIVE]
    clean_control = truth.get("clean_control", False)
    if type(clean_control) is not bool or (clean_control and e):
        raise ValueError("Clean control must not contain expected confirmed violations")
    o = [f for f in observed if f["status"] == POSITIVE]
    eu = [f for f in expected if f["status"] == UNKNOWN]
    ou = [f for f in observed if f["status"] == UNKNOWN]

    ef, of = {f["invariant"] for f in e}, {f["invariant"] for f in o}
    er, pr = _union(e, _record_keys), _union(o, _record_keys)
    ea, pa = _union(e, _atom_keys), _union(o, _atom_keys)
    eg, pg = _checked_groups(e), _checked_groups(o)
    negative = _negative_keys(truth.get("negative_units"))
    if negative is not None and negative & er:
        raise ValueError("Defined negative localization population overlaps expected positives")
    negative_hits = len(negative & pr) if negative is not None else None
    known_unknown = _union(eu, _record_keys)
    if negative is not None and negative & known_unknown:
        raise ValueError("An unverifiable record is not an independently established negative")
    per_rule = defaultdict(Counter)
    for finding in observed:
        per_rule[finding["rule_id"]][finding["status"]] += 1
    unknown_fp = len((pr - er) & known_unknown)
    return {
        "experiment_id": truth["experiment_id"], "status": "valid",
        "experiment_group": truth["experiment_group"], "dataset": truth["dataset"],
        "corruption_family": truth["corruption_family"],
        "seed": truth.get("seed"), "requested_severity": truth.get("requested_severity"),
        "actual_affected_count": truth.get("actual_affected_count"),
        "eligible_count": truth.get("eligible_count"),
        "expected_configuration_fault": bool(e), "detected_configuration_fault": bool(o),
        "clean_control": clean_control,
        "invariant_classification": _compare(ef, of),
        "rule_classification": _compare({f["rule_id"] for f in e}, {f["rule_id"] for f in o}),
        "record_localization": _compare(er, pr),
        "rule_localization": _compare(ea, pa),
        "confirmed_finding_sets": _compare(eg, pg),
        "unverifiable_finding_sets": _compare(_checked_groups(eu), _checked_groups(ou)) if complete_unknown else None,
        "confirmed_plus_unverifiable_exact_match": (
            eg == pg and _checked_groups(eu) == _checked_groups(ou)
        ) if complete_unknown else None,
        "status_counts": dict(counts),
        "status_counts_by_rule": {k: dict(v) for k, v in sorted(per_rule.items())},
        "unverifiable_outcome_rate": counts[UNKNOWN] / (len(observed) - counts["not_applicable"])
        if len(observed) > counts["not_applicable"] else None,
        "confirmed_fp_on_expected_unverifiable_records": unknown_fp,
        "negative_population_size": len(negative) if negative is not None else None,
        "negative_population_false_positives": negative_hits,
        "false_positive_rate": negative_hits / len(negative) if negative else None,
        "false_positives_outside_defined_negative_population": (
            len((pr - er) - negative) if negative is not None else None
        ),
        "by_invariant": {
            family: _compare(
                _union([f for f in e if f["invariant"] == family], _record_keys),
                _union([f for f in o if f["invariant"] == family], _record_keys),
            ) for family in required
        },
        # Preserve differences as canonical structured keys for debugging and review.
        "confirmed_missing_finding_keys": sorted(eg - pg),
        "confirmed_unexpected_finding_keys": sorted(pg - eg),
        "localization_false_negative_keys": sorted(er - pr),
        "localization_false_positive_keys": sorted(pr - er),
    }


def wilson_interval(success, total, z=1.959963984540054):
    if not total:
        return None
    p = success / total
    den = 1 + z*z/total
    center = (p + z*z/(2*total))/den
    half = z*math.sqrt(p*(1-p)/total + z*z/(4*total*total))/den
    return [max(0.0, center-half), min(1.0, center+half)]


def bootstrap_configuration_intervals(results, seed=20270104, repetitions=1000):
    """Resample configurations, not correlated localized records."""
    if len(results) < 2:
        return None
    values = [(r["tp"], r["fp"], r["fn"]) for r in results]
    samples = defaultdict(list)
    rng = random.Random(seed)
    for _ in range(repetitions):
        selection = rng.choices(values, k=len(values))
        score = _metrics(*(sum(v[i] for v in selection) for i in range(3)))
        for name in ("precision", "recall", "f1"):
            if score[name] is not None:
                samples[name].append(score[name])
    def bounds(seq):
        seq = sorted(seq)
        if not seq:
            return None
        def q(p):
            pos = p * (len(seq)-1)
            i = int(pos)
            return seq[i] + (seq[min(i+1,len(seq)-1)]-seq[i])*(pos-i)
        return [q(.025),q(.975)]
    return {"sampling_unit": "configuration", "seed": seed, "repetitions": repetitions,
            "micro_metric_percentile_95": {k: bounds(samples[k]) for k in ("precision","recall","f1")},
            "defined_replicates": {k: len(samples[k]) for k in ("precision","recall","f1")}}


def _combined(results):
    micro = _metrics(*(sum(r[k] for r in results) for k in ("tp", "fp", "fn")))
    macro, defined = {}, {}
    for key in ("precision", "recall", "f1"):
        values = [r[key] for r in results if r[key] is not None]
        macro[key] = sum(values)/len(values) if values else None
        defined[key] = len(values)
    exact = sum(r["exact_match"] for r in results)
    return {"micro": micro, "macro": macro, "macro_defined_configurations": defined,
            "exact_matches": exact, "evaluated_configurations": len(results),
            "exact_match_rate": exact/len(results) if results else None,
            "exact_match_wilson_95": wilson_interval(exact,len(results))}


def summarize_jobs(jobs):
    valid = [j for j in jobs if j["status"] == "valid"]
    failed = [j for j in jobs if j["status"] != "valid"]
    positive = [j for j in valid if j["expected_configuration_fault"]]
    negative = [j for j in valid if not j["expected_configuration_fault"]]
    clean = [j for j in negative if j["clean_control"]]
    det = sum(j["detected_configuration_fault"] for j in positive)
    alarms = sum(j["detected_configuration_fault"] for j in negative)
    clean_alarms = sum(j["detected_configuration_fault"] for j in clean)
    scores = _metrics(det, alarms, len(positive)-det)
    status_counts = Counter()
    per_rule = defaultdict(Counter)
    for j in valid:
        status_counts.update(j["status_counts"])
        for rule, counts in j["status_counts_by_rule"].items():
            per_rule[rule].update(counts)
    denom = sum(status_counts.values())-status_counts["not_applicable"]
    known_failed_positive = sum(j.get("expected_configuration_fault") is True for j in failed)
    neg = [j for j in valid if j["negative_population_size"] is not None]
    neg_n = sum(j["negative_population_size"] for j in neg)
    neg_fp = sum(j["negative_population_false_positives"] for j in neg)
    result = {
        "scheduled_jobs": len(jobs), "valid_jobs": len(valid), "failed_jobs": len(failed),
        "completion_rate": len(valid)/len(jobs) if jobs else None,
        "configuration_detection": {**scores, "true_negatives": len(negative)-alarms,
            "negative_configurations": len(negative),
            "positive_configurations": len(positive), "clean_configurations": len(clean),
            "detection_rate": det/len(positive) if positive else None,
            "detection_wilson_95": wilson_interval(det,len(positive)),
            "clean_false_alarms": clean_alarms,
            "clean_false_alarm_rate": clean_alarms/len(clean) if clean else None,
            "clean_false_alarm_wilson_95": wilson_interval(clean_alarms,len(clean)),
            "detection_lower_bound_including_known_failed_positive_jobs": (
                det/(len(positive)+known_failed_positive)
                if len(positive)+known_failed_positive else None)},
        "status_counts": dict(status_counts),
        "status_counts_by_rule": {rule: dict(counts) for rule, counts in sorted(per_rule.items())},
        "unverifiable_rate_by_rule": {
            rule: counts[UNKNOWN]/(sum(counts.values())-counts["not_applicable"])
            if sum(counts.values()) > counts["not_applicable"] else None
            for rule, counts in sorted(per_rule.items())
        },
        "unverifiable_outcome_rate_excluding_not_applicable": status_counts[UNKNOWN]/denom if denom else None,
        "explicit_negative_population": {"configurations": len(neg), "negative_units": neg_n,
            "false_positives": neg_fp, "false_positive_rate": neg_fp/neg_n if neg_n else None,
            "outside_defined_negative_population_fp": sum(j["false_positives_outside_defined_negative_population"] for j in neg)},
    }
    for key in ("invariant_classification", "rule_classification", "record_localization",
                "rule_localization", "confirmed_finding_sets", "unverifiable_finding_sets"):
        result[key] = _combined([j[key] for j in valid if j[key] is not None])
    assessed = [j["confirmed_plus_unverifiable_exact_match"] for j in valid
                if j["confirmed_plus_unverifiable_exact_match"] is not None]
    result["confirmed_plus_unverifiable_exact_match"] = {
        "configurations": len(assessed), "exact_matches": sum(assessed),
        "rate": sum(assessed)/len(assessed) if assessed else None,
        "wilson_95": wilson_interval(sum(assessed), len(assessed)),
    }
    result["record_localization"]["configuration_bootstrap"] = bootstrap_configuration_intervals(
        [j["record_localization"] for j in valid]
    )
    result["by_invariant"] = {
        family: _combined([j["by_invariant"][family] for j in valid if family in j["by_invariant"]])
        for family in FAMILIES
    }
    return result


def evaluate_job_index(path):
    """One result per scheduled job; invalid/missing artifacts remain failed jobs."""
    path = Path(path)
    index = json.loads(path.read_bytes())
    if not isinstance(index, dict) or index.get("index_version") != "1.0" or not isinstance(index.get("jobs"), list):
        raise ValueError("Unsupported benchmark job index")
    specs = index["jobs"]
    ids = [j.get("experiment_id") for j in specs]
    if not all(_nonempty(x) for x in ids) or len(ids) != len(set(ids)):
        raise ValueError("Duplicate or missing experiment IDs in benchmark index")
    results = []
    for spec in specs:
        truth = None
        metadata = {key: spec.get(key) for key in
                    ("experiment_id", "experiment_group", "dataset", "corruption_family")}
        try:
            truth_bytes = (path.parent / spec["truth_path"]).read_bytes()
            truth_sha = hashlib.sha256(truth_bytes).hexdigest()
            if spec.get("truth_sha256") and spec["truth_sha256"] != truth_sha:
                raise ValueError("Ground-truth digest mismatch")
            truth = json.loads(truth_bytes)
            if truth.get("experiment_id") != spec["experiment_id"]:
                raise ValueError("Ground-truth experiment ID differs from index")
            for k in ("dataset", "corruption_family", "experiment_group"):
                if metadata[k] is not None and metadata[k] != truth.get(k):
                    raise ValueError(f"Ground-truth {k} differs from index")
                metadata[k] = truth.get(k)
            if spec.get("execution_status") != "completed":
                raise ValueError("Recorded non-completed execution: " + str(spec.get("failure_reason", "")))
            audit_bytes = (path.parent / spec["audit_path"]).read_bytes()
            audit_sha = hashlib.sha256(audit_bytes).hexdigest()
            if spec.get("audit_sha256") and spec["audit_sha256"] != audit_sha:
                raise ValueError("Audit digest mismatch")
            result = evaluate_configuration(truth, json.loads(audit_bytes))
            result.update(truth_sha256=truth_sha, audit_sha256=audit_sha)
            results.append(result)
        except Exception as exc:
            expected = None
            if isinstance(truth, dict) and isinstance(truth.get("expected_findings"), list):
                expected = any(isinstance(f,dict) and f.get("status") == POSITIVE for f in truth["expected_findings"])
            results.append({**metadata, "status": "failed", "error_type": type(exc).__name__,
                            "error": str(exc), "expected_configuration_fault": expected})
    grouped = {}
    for dimensions in (("experiment_group",), ("dataset",), ("corruption_family",),
                       ("dataset", "corruption_family")):
        groups = defaultdict(list)
        for job in results:
            groups[tuple(str(job.get(k)) for k in dimensions)].append(job)
        grouped["_and_".join(dimensions)] = [
            {"group": dict(zip(dimensions,key)), **summarize_jobs(group)}
            for key,group in sorted(groups.items())
        ]
    return {"evaluation_version": "1.0", "overall": summarize_jobs(results),
            "grouped": grouped, "jobs": results}
