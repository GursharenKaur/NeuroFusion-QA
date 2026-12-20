"""Generate evaluation membership fixtures, not clinical predictions or scores."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from neurofusion_qa.denominator_v2 import (
    POP_FIELDS, SUMMARY_FIELDS, PRED_FIELDS, load_metric_policy, load_metric_reference,
)
from neurofusion_qa.identity_v2 import stable_id


ORIGIN = "generated_analytical_fixture"


def _read_header(path, expected):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if set(reader.fieldnames or []) != expected or len(reader.fieldnames or []) != len(expected):
            raise ValueError(f"Unexpected draft metric manifest columns: {path}")
        if next(reader, None) is not None:
            raise ValueError(f"Expected header-only metric manifest: {path}")
        return reader.fieldnames


def _write(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate_metric_memberships(reference, policies):
    """Inventory-oriented fixture construction; independent of audit reconstruction.

    The builder indexes the already generated fold assignments by unit and
    iterates inventory records, rather than invoking reconstruct_population.
    """
    selections = defaultdict(list)
    people = {r["version_record_key"] for r in reference["participants"]}
    for row in reference["splits"]:
        aid, did = row["acquisition_id"], row["derivative_id"]
        if did:
            kind, base = "derivative", did
        elif aid:
            kind, base = "acquisition", aid
        else:
            kind, base = "participant", row["participant_record_key"]
        selections[(row["analysis_id"], row["split"], kind, base)].append(row)
    population_rows, metrics, predictions, summaries = [], [], [], {}
    for pid, policy in policies.items():
        kind = "acquisition" if policy.unit_kind == "synthetic_window" else policy.unit_kind
        inventory, id_field = {
            "participant": (reference["participants"], "version_record_key"),
            "acquisition": (reference["acquisitions"], "acquisition_id"),
            "derivative": (reference["derivatives"], "derivative_id"),
        }[kind]
        units = {}
        for record in inventory:
            base = record[id_field]
            owner = base if kind == "participant" else record["participant_record_key"]
            matches = [r for r in selections[(policy.analysis_id, policy.selected_split, kind, base)]
                       if r["fold"] in policy.folds]
            if not matches:
                continue
            if owner not in people or any(r["participant_record_key"] != owner
                                           or r["analysis_role"] != policy.selected_role for r in matches):
                raise ValueError("Fixture selection has inconsistent owner or role")
            folds = sorted(r["fold"] for r in matches)
            if len(folds) != len(set(folds)):
                raise ValueError("Duplicate source selection in one fold")
            allowed = not policy.allowed_modalities or record.get("modality") in policy.allowed_modalities
            if policy.unit_kind == "synthetic_window" and not allowed:
                continue
            included = allowed and owner not in policy.excluded_participant_record_keys
            bases = [stable_id("I6.synthetic_window_slot", base, str(slot))
                     for slot in range(policy.slots_per_source)] if policy.unit_kind == "synthetic_window" else [base]
            for uid in bases:
                if policy.fold_aggregation == "fold_unit":
                    items = [(stable_id("I6.fold_unit", pid, fold, uid), [fold]) for fold in folds]
                else:
                    items = [(uid, folds)]
                for unit, unit_folds in items:
                    if unit in units:
                        raise ValueError("Duplicate generated evaluation identity")
                    units[unit] = (owner, unit_folds, included)
        # A derivative population can have no records in one fold even if that
        # evaluation context exists. Check the context against split rows.
        contexts = {r["fold"] for r in reference["splits"] if
                    r["analysis_id"] == policy.analysis_id and r["split"] == policy.selected_split
                    and r["analysis_role"] == policy.selected_role and r["fold"] in policy.folds}
        if contexts != set(policy.folds):
            raise ValueError("Configured evaluation contexts missing from fixture")
        included_count = sum(value[2] for value in units.values())
        for unit, (owner, unit_folds, included) in sorted(units.items()):
            population_rows.append({
                "membership_id": stable_id("I6.population", pid, unit),
                "analysis_id": policy.analysis_id, "participant_record_key": owner,
                "sample_id": unit, "inclusion_status": "included" if included else "excluded",
                "aggregation_level": policy.aggregation_level, "evidence_origin": ORIGIN,
            })
            if included:
                for metric, _ in policy.metrics:
                    predictions.append({
                        "prediction_id": stable_id("I6.prediction_membership", metric, unit),
                        "metric_id": metric, "population_id": pid, "analysis_id": policy.analysis_id,
                        "participant_record_key": owner, "sample_id": unit,
                        "evaluation_folds": json.dumps(unit_folds, separators=(",", ":")),
                        "evidence_origin": ORIGIN,
                    })
        for metric, name in policy.metrics:
            metrics.append({
                "metric_id": metric, "analysis_id": policy.analysis_id, "metric_name": name,
                "reported_denominator": str(included_count), "aggregation_policy": policy.aggregation_policy,
                "evidence_origin": ORIGIN,
            })
        summaries[pid] = {"candidate_units": len(units), "included_units": included_count,
                          "aggregation_level": policy.aggregation_level,
                          "unit_kind": policy.unit_kind, "slots_per_source": policy.slots_per_source}
    return population_rows, metrics, predictions, summaries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-manifest-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metric-policy", type=Path, default=Path("config/metric_policy_v2.json"))
    args = parser.parse_args()
    source = args.source_manifest_dir
    if args.output.exists():
        raise FileExistsError("Choose a new metric fixture directory")
    ph = _read_header(source / "metric_population.tsv", POP_FIELDS)
    mh = _read_header(source / "metric_summary.tsv", SUMMARY_FIELDS)
    ref, ref_hashes = load_metric_reference(source)
    policies, policy_sha = load_metric_policy(args.metric_policy)
    pops, metrics, predictions, sums = generate_metric_memberships(ref, policies)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix=".i6_fixture_") as temp:
        staged = Path(temp) / "bundle"
        staged.mkdir()
        hashes = {}
        for path in sorted(source.glob("*.tsv")):
            shutil.copyfile(path, staged / path.name)
            hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        _write(staged / "metric_population.tsv", ph, pops)
        _write(staged / "metric_summary.tsv", mh, metrics)
        _write(staged / "prediction_membership.tsv", sorted(PRED_FIELDS), predictions)
        metadata = {
            "fixture_type": "generated_evaluation_membership_and_denominator_fixture",
            "real_predictions": False, "model_trained": False,
            "metric_policy_sha256": policy_sha,
            "source_manifest_hashes": hashes, "independent_reference_hashes": ref_hashes,
            "generated_file_hashes": {
                file: hashlib.sha256((staged / file).read_bytes()).hexdigest()
                for file in ("metric_population.tsv", "metric_summary.tsv", "prediction_membership.tsv")
            },
            "metric_population_rows": len(pops), "metric_summary_rows": len(metrics),
            "prediction_membership_rows": len(predictions), "populations": sums,
            "notes": ["Window units are deterministic synthetic slots, not sampled EEG windows.",
                      "Prediction membership rows contain no predictions, labels or scores."],
        }
        (staged / "metric_fixture_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
        staged.rename(args.output)
    print(json.dumps({k: v for k, v in metadata.items() if k != "source_manifest_hashes"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
