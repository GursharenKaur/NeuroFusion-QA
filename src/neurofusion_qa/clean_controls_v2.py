"""Synthetic E2 construction. No audit functions are imported or used as an oracle."""
from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import Counter
from pathlib import Path

PROFILES = ("balanced_multimodal", "optional_modalities", "repeated_acquisitions",
            "multiple_derivatives", "independent_namespaces")
FAMILIES = ["I1", "I2", "I3", "I4", "I5", "I6"]
FOLDS = ("0", "1", "2")
ORIGIN = "synthetic_e2_constructed_fixture_not_biomedical_data"
ROLE = {"train": "training", "validation": "model_selection", "test": "held_out_evaluation"}
VERSION = "synthetic-1"
ANALYSIS = "synthetic_e2_grouped_cv"


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def stable(*parts):
    # Same public ID convention as the snapshot adapters, not an audit check.
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_tsv(path, columns, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            if set(row) != set(columns) or any(not isinstance(v, str) for v in row.values()):
                raise ValueError(f"Row violates exact string-column contract in {path}")
            writer.writerow(row)


def scenario(n, profile, seed):
    """Construct a person-centric graph before creating any candidate manifest."""
    if type(n) is not int or n < 6 or profile not in PROFILES:
        raise ValueError("Unsupported synthetic control configuration")
    rng = random.Random(seed)
    # Randomly allocate subjects to nonempty rotating test groups.
    group = list(range(n))
    rng.shuffle(group)
    test_fold = {person: str(i % len(FOLDS)) for i, person in enumerate(group)}
    people = []
    for i in range(n):
        scope_index = i % 2 if profile == "independent_namespaces" else 0
        label_index = i // 2 if profile == "independent_namespaces" else i
        task = rng.choice(("rest", "memory", "attention"))
        has_mri = profile != "optional_modalities" or i % 3 == 0
        metadata_only = profile == "optional_modalities" and i >= 6 and i % 7 == 6
        if metadata_only:
            has_mri = False
        # Each profile varies actual task/relationship graphs, not only IDs.
        runs = 1 + (rng.randrange(2) if profile == "repeated_acquisitions" else 0)
        mri_repeats = 2 if profile == "repeated_acquisitions" else 1
        windows = 2 + rng.randrange(3) if profile == "multiple_derivatives" else 1
        people.append({"scope_index": scope_index, "label": f"sub-{label_index+1:04d}",
                       "task": task, "has_mri": has_mri, "metadata_only": metadata_only,
                       "runs": runs, "mri_repeats": mri_repeats, "windows": windows,
                       "test_fold": test_fold[i]})
    # Ensure all test folds have acquisition-bearing subjects, even with metadata-only rows.
    if {p["test_fold"] for p in people if not p["metadata_only"]} != set(FOLDS):
        raise ValueError("Fixture test group lacks an acquired participant")
    return people


def semantic_signature(people):
    """Ignore labels, experiment IDs, seed, and row order; retain actual graph characteristics."""
    # Even a change only to fold assignment is insufficient to establish a new
    # structural control in this design. Canonicalize the namespace ordering.
    by_scope = {}
    for person in people:
        shape = ({"metadata_only": True} if person["metadata_only"] else
                 {k: v for k, v in person.items() if k not in ("label", "test_fold", "scope_index")})
        by_scope.setdefault(person["scope_index"], Counter())[encode(shape)] += 1
    shapes = sorted(encode(sorted(counts.items())) for counts in by_scope.values())
    return hashlib.sha256(encode(shapes).encode()).hexdigest()


def build_control(n, profile, seed, schema):
    people = scenario(n, profile, seed)
    fingerprint = semantic_signature(people)
    tables = {name: [] for name in schema["tables"]}

    def add(name, **fields):
        columns = schema["tables"][name]["columns"]
        if not set(fields) <= set(columns):
            raise ValueError(f"Unexpected fields: {name} {set(fields)-set(columns)}")
        row = {key: str(fields.get(key, "")) for key in columns}
        tables[name].append(row)
        return row

    namespaces = sorted({f"synthetic:e2:{p['scope_index']}" for p in people})
    scopes = [[ns, VERSION] for ns in namespaces]
    registry = {}
    for ns in namespaces:
        registry[ns] = stable(ns, VERSION)
        add("dataset_registry", dataset_record_id=registry[ns], accession=ns,
            dataset_namespace=ns, dataset_version=VERSION, source=ORIGIN,
            license="synthetic_fixture", bids_version="synthetic_manifest_only")
    assertions, population_units = [], {"participant": [], "acquisition": [], "derivative": [], "window": []}
    for person in people:
        ns = f"synthetic:e2:{person['scope_index']}"
        label, task, test = person["label"], person["task"], person["test_fold"]
        pkey = stable(ns, VERSION, label)
        scoped = dict(dataset_namespace=ns, dataset_version=VERSION, dataset_record_id=registry[ns])
        owned = dict(**scoped, participant_id=label, participant_record_key=pkey)
        add("participants", **scoped, participant_id=label, dataset_participant_key=stable(ns, label),
            version_record_key=pkey, has_subject_directory="false" if person["metadata_only"] else "true",
            identity_evidence=ORIGIN, cross_version_equivalence="unavailable",
            persistent_identity_status="unverified")
        if person["metadata_only"]:
            continue
        acquisitions, derivatives = [], []
        def asset(path, role):
            # Deterministic SHA-256 of explicitly synthetic in-memory bytes, not a file retrieval.
            payload = encode([ORIGIN, ns, VERSION, path]).encode("utf-8")
            sha = hashlib.sha256(payload).hexdigest()
            ref = stable(ns, VERSION, path)
            add("file_references", **scoped, file_path=path, file_roles=role,
                hash_algorithm="SHA256", declared_content_hash=sha, verified_content_hash=sha,
                declared_size_bytes=len(payload), declared_hash_status="synthetic_declaration",
                content_verification_status="verified", file_ref_id=ref)
            return ref, sha
        def acquisition(modality, run, direction="", echo=""):
            datatype, suffix, extension = ("eeg", "eeg", ".edf") if modality == "EEG" else ("func", "bold", ".nii.gz")
            entities = {"sub": label[4:], "ses": "01" if modality == "EEG" else "02",
                        "task": task, "run": str(run)}
            if direction:
                entities["dir"] = direction
            if echo:
                entities["echo"] = echo
            path = f"{label}/ses-{entities['ses']}/{datatype}/" + "_".join(f"{k}-{v}" for k, v in entities.items()) + "_" + suffix + extension
            ref, sha = asset(path, "anchor")
            aid = stable(ns, VERSION, path)
            row = add("acquisitions", **owned, acquisition_id=aid, session_id="ses-"+entities["ses"],
                      modality=modality, datatype=datatype, task=task, run=str(run), echo=echo,
                      direction=direction, suffix=suffix, source_path=path, bids_entities=encode(entities),
                      companion_paths="[]", missing_companions="[]", source_hash=sha,
                      source_hash_status="verified", source_file_ref_id=ref)
            add("acquisition_files", acquisition_id=aid, file_ref_id=ref, file_role="anchor")
            acquisitions.append((aid, modality, ref, sha))
            # Trusted synthetic identity assertion is constructed from the scenario,
            # not inferred by comparing the candidate pairing endpoints.
            assertions.append({"acquisition_id": aid, "assertion_id": stable("synthetic_assertion", aid),
                               "dataset_namespace": ns, "dataset_version": VERSION,
                               "participant_id": label, "participant_record_key": pkey,
                               "source_path": path, "modality": modality, "task": task,
                               "session_id": "ses-"+entities["ses"], "direction": direction,
                               "evidence_source": ORIGIN, "source_revision": fingerprint})
            return row
        for run in range(1, person["runs"]+1):
            eeg = acquisition("EEG", run)
            if person["has_mri"]:
                for m in range(person["mri_repeats"]):
                    direction = "AP" if m == 0 else "PA"
                    # Extra repeat distinguishes both direction and echo where appropriate.
                    mri = acquisition("MRI", run, direction, str(m+1) if profile == "repeated_acquisitions" else "")
                    add("pairings", **owned, pair_id=stable("pair", eeg["acquisition_id"], mri["acquisition_id"]),
                        left_acquisition_id=eeg["acquisition_id"], right_acquisition_id=mri["acquisition_id"],
                        task=task, mri_direction=direction, pairing_policy="same_dataset_participant_and_task",
                        session_policy="separate_acquisition_sessions_allowed", expected_cardinality="one_to_many",
                        evidence_source=ORIGIN, identity_evidence_status="synthetic_constructed",
                        review_status="synthetic_fixture_authority")
            # Multiple derivative logical windows may share a physical container.
            aid, _, parent_ref, parent_sha = next(a for a in acquisitions if a[0] == eeg["acquisition_id"])
            path = f"derivatives/{label}/run-{run}_synthetic_windows.tsv"
            ref, sha = asset(path, "derivative")
            for w in range(person["windows"]):
                did = stable("derivative", ns, VERSION, path, str(w))
                configuration = {"pipeline": "synthetic_window_fixture",
                                 "parameters": {"window_slot": w},
                                 "output_selector": {"kind": "sample_interval", "start": w*100, "stop": (w+1)*100},
                                 "parent_hashes": {aid: [{"file_ref_id": parent_ref, "sha256": parent_sha}]}}
                add("derivatives", **owned, derivative_id=did, derivative_path=path,
                    candidate_parent_ids=encode([aid]), declared_parent_ids=encode([aid]), parent_source_ids=encode([aid]),
                    lineage_status="synthetic_declared", processing_configuration=encode(configuration),
                    pipeline_version=VERSION, derivative_hash=sha, derivative_hash_status="verified",
                    file_ref_id=ref, provenance_evidence_status=ORIGIN)
                derivatives.append(did)
            if profile == "multiple_derivatives":
                # Same source, different explicit processing configuration and physical output.
                for cfg in ("filter_a", "filter_b"):
                    path2 = f"derivatives/{label}/run-{run}_{cfg}.tsv"
                    fr2, sh2 = asset(path2, "derivative")
                    did = stable("derivative", ns, VERSION, path2)
                    add("derivatives", **owned, derivative_id=did, derivative_path=path2,
                        candidate_parent_ids=encode([aid]), declared_parent_ids=encode([aid]), parent_source_ids=encode([aid]),
                        lineage_status="synthetic_declared", processing_configuration=encode({
                            "pipeline": "synthetic_repeat", "parameters": {"config": cfg},
                            "parent_hashes": {aid: [{"file_ref_id": parent_ref, "sha256": parent_sha}]}}),
                        pipeline_version=VERSION, derivative_hash=sh2, derivative_hash_status="verified",
                        file_ref_id=fr2, provenance_evidence_status=ORIGIN)
                    derivatives.append(did)
        for fold in FOLDS:
            split = "test" if fold == test else "validation" if int(fold) == (int(test)+1)%3 else "train"
            for aid, did in [("", "")] + [(a[0], "") for a in acquisitions] + [("", d) for d in derivatives]:
                add("splits", membership_id=stable("membership", pkey, fold, aid, did),
                    participant_record_key=pkey, acquisition_id=aid, derivative_id=did,
                    analysis_id=ANALYSIS, fold=fold, split=split, analysis_role=ROLE[split], evidence_origin=ORIGIN)
        # Independent population construction from the scenario, not from split rows or auditor reconstruction.
        population_units["participant"].append((pkey, pkey, test))
        population_units["acquisition"].extend((aid, pkey, test) for aid, _, _, _ in acquisitions)
        population_units["derivative"].extend((did, pkey, test) for did in derivatives)
        for aid, modality, _, _ in acquisitions:
            if modality == "EEG":
                population_units["window"].extend((stable("I6.synthetic_window_slot", aid, str(slot)), pkey, test)
                                                  for slot in range(3))
    pairing = {"policy_version": "1.0", "datasets": [
        dict(dataset_namespace=ns, dataset_version=VERSION, applicable=True,
             pairing_policy="same_dataset_participant_and_task", session_policy="separate_acquisition_sessions_allowed",
             left_modality="EEG", right_modality="MRI", task_rule="same_task", session_rule="allow_separate")
        for ns in namespaces]}
    split = {"policy_version": "1.0", "analyses": [
        dict(analysis_id=ANALYSIS, allowed_scopes=scopes, allowed_folds=list(FOLDS), context_rule="per_fold",
             split_roles={k:[v] for k,v in ROLE.items()}, incompatible_splits=[["train","validation"],["train","test"],["validation","test"]],
             subject_independence=True, source_independence=True, derivative_independence=True,
             verified_content_independence=False)]}
    metrics, predictions = [], []
    for level, units in population_units.items():
        pid, mid = "synthetic_" + level, "synthetic_metric_" + level
        kind = "synthetic_window" if level == "window" else level
        metrics.append(dict(population_id=pid, analysis_id=ANALYSIS, aggregation_level=level, unit_kind=kind,
                            selected_split="test", selected_role=ROLE["test"], folds=list(FOLDS), fold_aggregation="unique_unit",
                            aggregation_policy="pooled_unique_test_units", allowed_modalities=["EEG"] if level=="window" else [],
                            excluded_participant_record_keys=[], slots_per_source=3 if level=="window" else 0,
                            metrics=[{"metric_id": mid, "metric_name": "synthetic_population_count"}]))
        for sample, owner, fold in units:
            add("metric_population", membership_id=stable(pid, sample), analysis_id=ANALYSIS,
                participant_record_key=owner, sample_id=sample, inclusion_status="included", aggregation_level=level,
                evidence_origin=ORIGIN)
            predictions.append(dict(prediction_id=stable(mid,sample), metric_id=mid,population_id=pid,
                                    analysis_id=ANALYSIS,participant_record_key=owner,sample_id=sample,
                                    evaluation_folds=encode([fold]),evidence_origin=ORIGIN))
        add("metric_summary", metric_id=mid, analysis_id=ANALYSIS, metric_name="synthetic_population_count",
            reported_denominator=len(units), aggregation_policy="pooled_unique_test_units", evidence_origin=ORIGIN)
    return dict(tables=tables, scenario=people, fingerprint=fingerprint, pairing_policy=pairing,
                split_policy=split, metric_policy={"policy_version":"1.0","populations":metrics},
                pairing_evidence={"evidence_version":"1.0","origin":ORIGIN,"assertions":assertions},
                predictions=predictions, expected_denominators={k:len(v) for k,v in population_units.items()})


def write_control(directory, control, schema, *, n, profile, seed, experiment_id, mode):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    candidate, ref, evidence = (directory / k for k in ("candidate", "reference", "audit_inputs"))
    for path in (candidate, ref, evidence):
        path.mkdir()
    for table, rows in control["tables"].items():
        cols = schema["tables"][table]["columns"]
        write_tsv(candidate / (table + ".tsv"), cols, rows)
        if table in ("participants", "acquisitions", "derivatives", "splits"):
            write_tsv(ref / (table + ".tsv"), cols, rows)
    for key in ("pairing_policy", "split_policy", "metric_policy", "pairing_evidence"):
        write_json(evidence / (key+".json"), control[key])
    # This is explicitly automated fixture trust, not a human or second-author review.
    write_json(evidence / "pairing_review.json", {
        "review_version":"1.0", "evidence_sha256":digest(evidence/"pairing_evidence.json"),
        "reviewer":"synthetic_fixture_constructor_NOT_human_review", "review_date":"2000-01-01",
        "review_method":"constructed synthetic authority; no real identity claims; fixed placeholder date",
        "approved_assertion_ids":[a["assertion_id"] for a in control["pairing_evidence"]["assertions"]]})
    pred_columns = ["prediction_id","metric_id","population_id","analysis_id","participant_record_key","sample_id",
                    "evaluation_folds","evidence_origin"]
    write_tsv(evidence/"prediction_membership.tsv", pred_columns, control["predictions"])
    hashes = {p.relative_to(directory).as_posix(): digest(p) for p in sorted(directory.rglob("*")) if p.is_file()}
    truth = dict(truth_version="1.0", experiment_id=experiment_id, experiment_group="E2" if mode=="formal" else "development_E2",
                 dataset="synthetic_fixture", dataset_version=VERSION, corruption_family="clean", seed=seed,
                 requested_severity=0, actual_affected_count=0, eligible_count=None, actual_severity=0,
                 clean_control=True, families_required=FAMILIES, unverifiable_expected_complete=True,
                 expected_findings=[], mutations=[], profile=profile, participant_count=n,
                 semantic_fingerprint=control["fingerprint"], scenario=control["scenario"],
                 expected_denominators=control["expected_denominators"], input_hashes=hashes,
                 independent_review_status="pending_second_author_review",
                 evidence_origin=ORIGIN)
    write_json(directory/"truth.json", truth)
    return hashes, digest(directory/"truth.json")


def design(protocol, mode):
    if mode == "development":
        return [(8 + i, profile, 41 + i*2) for i, profile in enumerate(PROFILES)]
    if mode != "formal":
        raise ValueError("Unknown benchmark mode")
    e2 = protocol["E2"]
    if tuple(e2["profiles"]) != PROFILES:
        raise ValueError("Protocol profiles differ from implemented design")
    jobs = [(n, p, s) for n in e2["participant_counts"] for p in e2["profiles"] for s in e2["seeds"]]
    if len(jobs) < e2["minimum_distinct_synthetic_configurations"] or len(set(jobs)) != len(jobs):
        raise ValueError("Incomplete or duplicated E2 design")
    return jobs
