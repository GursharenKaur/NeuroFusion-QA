"""I6: reconstruct population eligibility independently of reported metrics."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .findings_v2 import AuditFindingV2, FindingStatus as S
from .identity_v2 import stable_id


POP_FIELDS = {"membership_id", "analysis_id", "participant_record_key", "sample_id",
              "inclusion_status", "aggregation_level", "evidence_origin"}
SUMMARY_FIELDS = {"metric_id", "analysis_id", "metric_name", "reported_denominator",
                  "aggregation_policy", "evidence_origin"}
PRED_FIELDS = {"prediction_id", "metric_id", "population_id", "analysis_id",
               "participant_record_key", "sample_id", "evaluation_folds", "evidence_origin"}
REF_TABLES = ("participants", "acquisitions", "derivatives", "splits")


def _text(v):
    return isinstance(v, str) and bool(v.strip())


@dataclass(frozen=True)
class PopulationPolicy:
    population_id: str
    analysis_id: str
    aggregation_level: str
    unit_kind: str
    selected_split: str
    selected_role: str
    folds: tuple[str, ...]
    fold_aggregation: str
    aggregation_policy: str
    allowed_modalities: frozenset[str]
    excluded_participant_record_keys: frozenset[str]
    slots_per_source: int
    metrics: tuple[tuple[str, str], ...]


def parse_metric_policy(obj):
    if not isinstance(obj, dict) or obj.get("policy_version") != "1.0":
        raise ValueError("Unsupported I6 metric policy")
    raw = obj.get("populations")
    if not isinstance(raw, list) or not raw:
        raise ValueError("I6 policy requires explicit populations")
    result, groups, metrics = {}, set(), set()
    required = {"population_id", "analysis_id", "aggregation_level", "unit_kind",
                "selected_split", "selected_role", "folds", "fold_aggregation",
                "aggregation_policy", "allowed_modalities", "excluded_participant_record_keys",
                "slots_per_source", "metrics"}
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) != required:
            raise ValueError("Malformed I6 population policy")
        for key in ("population_id", "analysis_id", "aggregation_level", "unit_kind",
                    "selected_split", "selected_role", "fold_aggregation", "aggregation_policy"):
            if not _text(entry[key]):
                raise ValueError(f"Missing I6 policy field {key}")
        group = (entry["analysis_id"], entry["aggregation_level"])
        if entry["population_id"] in result or group in groups:
            raise ValueError("Draft schema requires one population per analysis and aggregation level")
        groups.add(group)
        kinds = {"participant": "participant", "acquisition": "acquisition",
                 "derivative": "derivative", "synthetic_window": "window"}
        if kinds.get(entry["unit_kind"]) != entry["aggregation_level"]:
            raise ValueError("Unit kind and aggregation level disagree")
        for key in ("folds", "allowed_modalities", "excluded_participant_record_keys"):
            values = entry[key]
            if not isinstance(values, list) or not all(_text(v) for v in values) or len(values) != len(set(values)):
                raise ValueError(f"Invalid I6 policy list {key}")
        if not entry["folds"] or entry["fold_aggregation"] not in ("unique_unit", "fold_unit"):
            raise ValueError("Explicit fold aggregation and selected folds required")
        slots = entry["slots_per_source"]
        if type(slots) is not int or (entry["unit_kind"] == "synthetic_window" and slots <= 0) or (
            entry["unit_kind"] != "synthetic_window" and slots != 0
        ):
            raise ValueError("Synthetic window slots must be positive only for window fixtures")
        if entry["allowed_modalities"] and entry["unit_kind"] not in ("acquisition", "synthetic_window"):
            raise ValueError("Modality filter requires acquisition-based selection")
        if entry["unit_kind"] == "synthetic_window" and not entry["allowed_modalities"]:
            raise ValueError("Synthetic window fixture requires explicit source modality")
        spec = entry["metrics"]
        if not isinstance(spec, list) or not spec:
            raise ValueError("Each population requires at least one metric")
        metric_rows = []
        for m in spec:
            if not isinstance(m, dict) or set(m) != {"metric_id", "metric_name"} or not all(
                _text(v) for v in m.values()
            ) or m["metric_id"] in metrics:
                raise ValueError("Duplicate or malformed metric definition")
            metrics.add(m["metric_id"])
            metric_rows.append((m["metric_id"], m["metric_name"]))
        values = dict(entry)
        values["folds"] = tuple(sorted(entry["folds"]))
        values["allowed_modalities"] = frozenset(entry["allowed_modalities"])
        values["excluded_participant_record_keys"] = frozenset(entry["excluded_participant_record_keys"])
        values["metrics"] = tuple(metric_rows)
        result[entry["population_id"]] = PopulationPolicy(**values)
    return result


def load_metric_policy(path):
    payload = Path(path).read_bytes()
    return parse_metric_policy(json.loads(payload)), hashlib.sha256(payload).hexdigest()


def read_tsv_bytes(payload, required):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), delimiter="\t")
    header = reader.fieldnames or []
    if len(set(header)) != len(header) or not set(required) <= set(header):
        raise ValueError(f"Missing or duplicated TSV columns: {sorted(set(required) - set(header))}")
    rows = list(reader)
    if any(None in r or any(v is None for v in r.values()) for r in rows):
        raise ValueError("Malformed TSV row")
    return rows


def load_metric_reference(directory):
    """Separate unmodified evaluation selection; never load expected fault labels."""
    directory = Path(directory)
    required = {
        "participants": {"version_record_key"},
        "acquisitions": {"acquisition_id", "participant_record_key", "modality"},
        "derivatives": {"derivative_id", "participant_record_key"},
        "splits": {"membership_id", "analysis_id", "fold", "split", "analysis_role",
                   "participant_record_key", "acquisition_id", "derivative_id"},
    }
    tables, hashes = {}, {}
    for name in REF_TABLES:
        payload = (directory / (name + ".tsv")).read_bytes()
        tables[name] = read_tsv_bytes(payload, required[name])
        hashes[name + ".tsv"] = hashlib.sha256(payload).hexdigest()
    metadata_path = directory / "fixture_metadata.json"
    if metadata_path.is_file():
        metadata = json.loads(metadata_path.read_bytes())
        if metadata.get("split_manifest_sha256") != hashes["splits.tsv"]:
            raise ValueError("Reference split digest differs from preserved I5 fixture metadata")
        original = metadata.get("source_manifest_hashes", {})
        if any(original.get(name + ".tsv") != hashes[name + ".tsv"]
               for name in ("participants", "acquisitions", "derivatives")):
            raise ValueError("Reference inventory differs from preserved I5 fixture metadata")
    return tables, hashes


def load_prediction_memberships(path):
    if path is None:
        return None, None
    payload = Path(path).read_bytes()
    return read_tsv_bytes(payload, PRED_FIELDS), hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class ExpectedUnit:
    participant_record_key: str
    folds: tuple[str, ...]
    inclusion_status: str


def sample_key(policy, base_id, fold, slot=None):
    """Explicit unit identity convention; synthetic slots are not actual EEG samples."""
    if slot is not None:
        base_id = stable_id("I6.synthetic_window_slot", base_id, str(slot))
    return stable_id("I6.fold_unit", policy.population_id, fold, base_id) if (
        policy.fold_aggregation == "fold_unit"
    ) else base_id


def _unique(rows, key):
    result = {}
    for row in rows:
        value = row.get(key)
        if not _text(value) or value in result:
            raise ValueError(f"Reference {key} missing or duplicated")
        result[value] = row
    return result


def reconstruct_population(reference, policy):
    """Reconstruct candidate and included unit sets from independently supplied selections."""
    people = _unique(reference["participants"], "version_record_key")
    raw = _unique(reference["acquisitions"], "acquisition_id")
    derived = _unique(reference["derivatives"], "derivative_id")
    # A corrupt or duplicate reference must be fixed upstream, not deduplicated silently.
    _unique(reference["splits"], "membership_id")
    seen, accum = set(), {}
    selected_folds = set()
    for row in reference["splits"]:
        if (row["analysis_id"] != policy.analysis_id or row["fold"] not in policy.folds
                or row["split"] != policy.selected_split):
            continue
        if row["analysis_role"] != policy.selected_role:
            raise ValueError("Reference split role contradicts independent metric policy")
        selected_folds.add(row["fold"])
        owner, aid, did, fold = (row[k] for k in
                                 ("participant_record_key", "acquisition_id", "derivative_id", "fold"))
        if owner not in people:
            raise ValueError("Reference split participant missing")
        if policy.unit_kind == "participant":
            if aid or did:
                continue
            base, modality = owner, None
        elif policy.unit_kind == "derivative":
            if not did:
                continue
            if did not in derived or derived[did]["participant_record_key"] != owner:
                raise ValueError("Reference derivative membership inconsistent")
            base, modality = did, None
        else:
            if not aid or did:
                continue
            if aid not in raw or raw[aid]["participant_record_key"] != owner:
                raise ValueError("Reference acquisition membership inconsistent")
            base, modality = aid, raw[aid].get("modality")
            if not _text(modality):
                raise ValueError("Reference acquisition modality unavailable")
        if (base, fold) in seen:
            raise ValueError("Duplicate reference evaluation unit inside a selected fold")
        seen.add((base, fold))
        allowed = not policy.allowed_modalities or modality in policy.allowed_modalities
        if policy.unit_kind == "synthetic_window" and not allowed:
            continue  # no window fixture exists for a noneligible modality
        inclusion = ("included" if allowed and owner not in policy.excluded_participant_record_keys
                     else "excluded")
        slots = range(policy.slots_per_source) if policy.unit_kind == "synthetic_window" else (None,)
        for slot in slots:
            unit = sample_key(policy, base, fold, slot)
            if unit not in accum:
                accum[unit] = (owner, {fold}, inclusion)
            else:
                existing_owner, folds, previous_status = accum[unit]
                if (existing_owner, previous_status) != (owner, inclusion):
                    raise ValueError("Reference pooled unit has inconsistent ownership or inclusion")
                folds.add(fold)
    if selected_folds != set(policy.folds):
        raise ValueError(f"Reference selection missing configured evaluation folds for {policy.population_id}")
    return {unit: ExpectedUnit(owner, tuple(sorted(folds)), inclusion)
            for unit, (owner, folds, inclusion) in accum.items()}


def _denominator(value):
    value = str(value)
    if not re.fullmatch(r"0|[1-9][0-9]*", value):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def audit_denominator_v2(tables, policies, reference=None, predictions=None):
    """Reconcile independently reconstructed eligibility, populations, predictions, summaries."""
    for name in ("metric_population", "metric_summary"):
        if name not in tables:
            raise ValueError(f"I6 requires manifest {name}")
    pops, summaries = tables["metric_population"], tables["metric_summary"]
    if not pops and not summaries and not predictions:
        return [AuditFindingV2("I6", "I6.analysis_applicability", S.NOT_APPLICABLE,
                               "metric_summary", (), (), "No evaluation metric population supplied",
                               {"reason": "metric_manifests_empty"})]
    if any(not POP_FIELDS <= r.keys() for r in pops) or any(not SUMMARY_FIELDS <= r.keys() for r in summaries):
        raise ValueError("Missing I6 population or summary fields")
    if predictions is not None and any(not PRED_FIELDS <= r.keys() for r in predictions):
        raise ValueError("Missing I6 prediction membership fields")
    findings = []

    def emit(rule, table, rows, id_field, affected, violations, unknown, detail, fallback):
        indices = tuple(sorted(set(affected)))
        status = S.CONFIRMED_VIOLATION if violations else S.UNVERIFIABLE if unknown else S.VALID_RELATIONSHIP
        findings.append(AuditFindingV2(
            "I6", "I6." + rule, status, table,
            tuple(rows[i][id_field] for i in indices) if indices else (fallback,),
            indices,
            "Evaluation population or denominator contradicts configured evidence" if violations
            else "Evaluation traceability cannot be fully verified" if unknown
            else "Configured evaluation traceability checks satisfied",
            {"violations": sorted(set(violations)), "unverifiable_reasons": sorted(set(unknown)), **detail},
        ))

    by_group, by_metric, pred_by_metric = defaultdict(list), defaultdict(list), defaultdict(list)
    groups = {(p.analysis_id, p.aggregation_level): p.population_id for p in policies.values()}
    metric_map = {metric: (p.population_id, name) for p in policies.values() for metric, name in p.metrics}
    pop_ids = Counter(r["membership_id"] for r in pops)
    pred_ids = Counter(r["prediction_id"] for r in predictions or [])
    for i, row in enumerate(pops):
        pid = groups.get((row["analysis_id"], row["aggregation_level"]))
        if pid is None:
            emit("population_policy_unavailable", "metric_population", pops, "membership_id",
                 [i], [], ["no_configured_population_for_analysis_and_level"], {}, row["membership_id"])
        else:
            by_group[pid].append(i)
    for i, row in enumerate(summaries):
        metric = row["metric_id"]
        if metric not in metric_map:
            emit("metric_policy_unavailable", "metric_summary", summaries, "metric_id", [i],
                 [], ["no_configured_metric_policy"], {}, metric)
        else:
            by_metric[metric].append(i)
    for i, row in enumerate(predictions or []):
        metric = row["metric_id"]
        if metric not in metric_map:
            emit("prediction_metric_policy_unavailable", "prediction_membership", predictions,
                 "prediction_id", [i], [], ["prediction_metric_not_configured"], {}, row["prediction_id"])
        else:
            pred_by_metric[metric].append(i)

    for pid, policy in policies.items():
        expected = reconstruct_population(reference, policy) if reference is not None else None
        included = ({k for k, v in expected.items() if v.inclusion_status == "included"}
                    if expected is not None else None)
        pop_rows = by_group[pid]
        violations, unknown, affected = set(), set(), set()
        if expected is None:
            unknown.add("independent_population_reference_unavailable")
        by_sample = defaultdict(list)
        observed_included = set()
        for i in pop_rows:
            row = pops[i]
            unit = row["sample_id"]
            by_sample[unit].append(i)
            issues = set()
            if not _text(row["membership_id"]) or pop_ids[row["membership_id"]] != 1:
                issues.add("population_membership_id_missing_or_duplicated")
            if not _text(unit) or not _text(row["participant_record_key"]):
                issues.add("population_unit_identity_incomplete")
            if row["inclusion_status"] not in ("included", "excluded"):
                issues.add("invalid_inclusion_status")
            if row["inclusion_status"] == "included":
                observed_included.add(unit)
            if expected is not None:
                want = expected.get(unit)
                if want is None:
                    issues.add("unexpected_population_unit")
                else:
                    if row["participant_record_key"] != want.participant_record_key:
                        issues.add("population_owner_conflict")
                    if row["inclusion_status"] != want.inclusion_status:
                        issues.add("population_inclusion_conflicts_with_reference")
            if issues:
                affected.add(i)
                violations.update(issues)
        for unit, indices in by_sample.items():
            if len(indices) > 1:
                affected.update(indices)
                violations.add("duplicate_population_unit")
        missing_pop = sorted(expected.keys() - by_sample.keys()) if expected is not None else []
        if missing_pop:
            violations.add("expected_population_units_missing")
        pop_valid = not violations and not unknown
        pop_detail = {"population_id": pid, "analysis_id": policy.analysis_id,
                      "aggregation_level": policy.aggregation_level,
                      "expected_candidate_count": len(expected) if expected is not None else None,
                      "expected_denominator": len(included) if included is not None else None,
                      "observed_included_unique_count": len(observed_included),
                      "observed_population_rows": len(pop_rows), "missing_sample_ids": missing_pop}
        emit("population_traceability", "metric_population", pops, "membership_id",
             affected, violations, unknown, pop_detail, pid)

        for metric_id, metric_name in policy.metrics:
            pred_rows = pred_by_metric[metric_id]
            pv, pu, pa = set(), set(), set()
            pred_by_sample = defaultdict(list)
            if expected is None:
                pu.add("independent_population_reference_unavailable")
            pred_set = None if predictions is None else set()
            if predictions is None:
                pu.add("prediction_membership_artifact_unavailable")
            else:
                for i in pred_rows:
                    row = predictions[i]
                    unit = row["sample_id"]
                    pred_set.add(unit)
                    pred_by_sample[unit].append(i)
                    issues = set()
                    if not _text(row["prediction_id"]) or pred_ids[row["prediction_id"]] != 1:
                        issues.add("prediction_id_missing_or_duplicated")
                    if (row["population_id"] != pid or row["analysis_id"] != policy.analysis_id):
                        issues.add("prediction_population_or_analysis_conflict")
                    if not _text(unit) or not _text(row["participant_record_key"]):
                        issues.add("prediction_unit_identity_incomplete")
                    try:
                        folds = json.loads(row["evaluation_folds"])
                        if (not isinstance(folds, list) or not folds or not all(_text(f) for f in folds)
                                or len(set(folds)) != len(folds) or not set(folds) <= set(policy.folds)):
                            raise ValueError("invalid folds")
                    except (ValueError, TypeError):
                        folds = []
                        issues.add("invalid_prediction_evaluation_folds")
                    if expected is not None:
                        want = expected.get(unit)
                        if want is None or want.inclusion_status != "included":
                            issues.add("prediction_outside_expected_included_population")
                        elif (row["participant_record_key"] != want.participant_record_key
                              or tuple(sorted(folds)) != want.folds):
                            issues.add("prediction_owner_or_evaluation_fold_conflict")
                    if unit not in observed_included:
                        issues.add("prediction_not_in_declared_included_population")
                    if issues:
                        pa.add(i)
                        pv.update(issues)
                for unit, indices in pred_by_sample.items():
                    if len(indices) > 1:
                        pa.update(indices)
                        pv.add("duplicate_prediction_membership")
            missing_pred = sorted(included - pred_set) if included is not None and pred_set is not None else []
            if missing_pred:
                pv.add("expected_prediction_memberships_missing")
            if pred_set is not None and observed_included - pred_set:
                pv.add("declared_included_units_missing_prediction_membership")
            pred_valid = not pv and not pu
            details = {"metric_id": metric_id, "population_id": pid,
                       "expected_denominator": len(included) if included is not None else None,
                       "observed_prediction_rows": len(pred_rows) if predictions is not None else None,
                       "observed_unique_predictions": len(pred_set) if pred_set is not None else None,
                       "missing_sample_ids": missing_pred}
            emit("prediction_traceability", "prediction_membership", predictions or [], "prediction_id",
                 pa, pv, pu, details, metric_id)

            # The reported count is never the reference population. A coincidentally
            # equal unique count cannot conceal wrong membership or aggregation.
            indices = by_metric[metric_id]
            dv, du = set(), set()
            if len(indices) != 1:
                dv.add("metric_summary_missing_or_duplicated")
            if included is None:
                du.add("independent_population_reference_unavailable")
            if predictions is None:
                du.add("prediction_membership_artifact_unavailable")
            if not pop_valid:
                (dv if violations else du).add("population_traceability_not_satisfied")
            if not pred_valid:
                (dv if pv else du).add("prediction_traceability_not_satisfied")
            reported = []
            for i in indices:
                row = summaries[i]
                count = _denominator(row["reported_denominator"])
                reported.append(count)
                if count is None:
                    dv.add("reported_denominator_invalid")
                if (row["analysis_id"] != policy.analysis_id or row["metric_name"] != metric_name
                        or row["aggregation_policy"] != policy.aggregation_policy):
                    dv.add("metric_analysis_name_or_aggregation_policy_conflict")
                if count is not None:
                    if included is not None and count != len(included):
                        dv.add("reported_denominator_disagrees_with_reference")
                    if count != len(observed_included):
                        dv.add("reported_denominator_disagrees_with_population")
                    if pred_set is not None and count != len(pred_set):
                        dv.add("reported_denominator_disagrees_with_prediction_membership")
            emit("denominator_traceability", "metric_summary", summaries, "metric_id",
                 indices, dv, du, {**pop_detail, **details, "reported_denominators": reported,
                                   "aggregation_policy": policy.aggregation_policy}, metric_id)
    return findings
