"""Create isolated, deterministic analytical split fixtures; never edit raw data."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from neurofusion_qa.identity_v2 import stable_id
from neurofusion_qa.split_v2 import load_split_policy


FIELDS = {"membership_id", "participant_record_key", "acquisition_id", "derivative_id",
          "analysis_id", "fold", "split", "analysis_role", "evidence_origin"}


def read_tsv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise ValueError(f"Missing TSV header: {path}")
        return list(reader.fieldnames), list(reader)


def build_memberships(tables, policies, seed):
    participant_rows = tables["participants"]
    people = {r["version_record_key"]: r for r in participant_rows}
    if len(people) != len(participant_rows) or "" in people:
        raise ValueError("Fixture generation requires unique participant record keys")
    acquisitions, derivatives = defaultdict(list), defaultdict(list)
    for table, index, field in (
        ("acquisitions", acquisitions, "acquisition_id"),
        ("derivatives", derivatives, "derivative_id"),
    ):
        ids = set()
        for row in tables[table]:
            key, unit = row["participant_record_key"], row[field]
            if key not in people or not unit or unit in ids:
                raise ValueError(f"Ambiguous unit or participant in {table}")
            p = people[key]
            if any(row[k] != p[k] for k in ("dataset_namespace", "dataset_version")):
                raise ValueError(f"Scope conflict in {table}")
            ids.add(unit)
            index[key].append(unit)
    memberships, summaries = [], {}
    for ordinal, (name, policy) in enumerate(sorted(policies.items())):
        folds = sorted(policy.folds)
        if policy.context_rule != "per_fold" or len(folds) < 3 or not policy.allowed_scopes:
            raise ValueError("Fixture builder requires 3+ per-fold contexts and explicit dataset scopes")
        labels = ("train", "validation", "test")
        if any(len(policy.roles.get(split, ())) != 1 for split in labels):
            raise ValueError("Fixture requires one explicit role per train/validation/test label")
        eligible = sorted(key for key, p in people.items()
                          if (p["dataset_namespace"], p["dataset_version"]) in policy.allowed_scopes
                          and acquisitions[key])
        if len(eligible) < len(folds):
            raise ValueError(f"Insufficient acquisition-bearing participants in {name}")
        random.Random(seed + ordinal).shuffle(eligible)
        bucket = {key: i % len(folds) for i, key in enumerate(eligible)}
        by_split, by_unit = Counter(), Counter()
        for j, fold in enumerate(folds):
            for key in eligible:
                split = ("test" if bucket[key] == j else "validation"
                         if bucket[key] == (j + 1) % len(folds) else "train")
                role = next(iter(policy.roles[split]))
                units = [("", "", "participant")]
                units += [(aid, "", "acquisition") for aid in sorted(acquisitions[key])]
                units += [("", did, "derivative") for did in sorted(derivatives[key])]
                for aid, did, kind in units:
                    memberships.append({
                        "membership_id": stable_id("I5", name, fold, key, aid, did),
                        "participant_record_key": key, "acquisition_id": aid,
                        "derivative_id": did, "analysis_id": name,
                        "fold": fold, "split": split, "analysis_role": role,
                        "evidence_origin": "generated_analytical_fixture",
                    })
                    by_unit[kind] += 1
                by_split[(fold, split)] += 1
        summaries[name] = {
            "eligible_participants": len(eligible), "folds": len(folds),
            "participant_counts_by_fold_and_split": [
                {"fold": f, "split": s, "participants": count}
                for (f, s), count in sorted(by_split.items())
            ],
            "membership_counts_by_unit": dict(by_unit),
        }
    return memberships, summaries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-manifest-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split-policy", type=Path, default=Path("config/split_policy_v2.json"))
    parser.add_argument("--seed", type=int, default=20270104)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError("Choose a new fixture output directory; existing artifacts are preserved")
    source = args.source_manifest_dir
    names = ("participants", "acquisitions", "derivatives", "splits")
    loaded = {name: read_tsv(source / (name + ".tsv")) for name in names}
    header, existing = loaded["splits"]
    if existing or set(header) != FIELDS or len(header) != len(FIELDS):
        raise ValueError("Input splits.tsv must be header-only and match the draft schema")
    policies, policy_sha256 = load_split_policy(args.split_policy)
    rows, summaries = build_memberships({name: values[1] for name, values in loaded.items()},
                                       policies, args.seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix=".i5_fixture_") as working:
        staged = Path(working) / "bundle"
        staged.mkdir()
        source_hashes = {}
        for path in sorted(source.glob("*.tsv")):
            shutil.copyfile(path, staged / path.name)
            source_hashes[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        with (staged / "splits.tsv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=header, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        summary = {
            "fixture_type": "generated_subject_independent_cross_validation_memberships",
            "real_predictions": False,
            "seed": args.seed,
            "split_policy_sha256": policy_sha256,
            "source_manifest_hashes": source_hashes,
            "split_manifest_sha256": hashlib.sha256((staged / "splits.tsv").read_bytes()).hexdigest(),
            "membership_rows": len(rows), "analyses": summaries,
            "notes": ["Metadata-only participants excluded from evaluation.",
                      "Candidate derivative lineage remains unverified.",
                      "No model was trained and no clinical predictions were generated."],
        }
        (staged / "fixture_metadata.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        staged.rename(args.output)
    print(json.dumps({k: v for k, v in summary.items() if k != "source_manifest_hashes"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
