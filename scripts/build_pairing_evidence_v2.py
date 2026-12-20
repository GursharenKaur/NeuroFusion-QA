"""Extract candidate identity evidence from pinned BIDS Git trees, not audit inputs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from neurofusion_qa.identity_v2 import stable_id
from neurofusion_qa.pairing_v2 import parse_identity_evidence


def git(repo, *args):
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return result.stdout.decode("utf-8")


def extract_snapshot(repo, spec):
    accession, ns, version, commit = (
        spec[k] for k in ("dataset_accession", "dataset_namespace",
                          "dataset_version", "git_commit")
    )
    if not re.fullmatch(r"ds\d+", accession) or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Invalid accession or pinned Git commit")
    if git(repo, "rev-parse", "HEAD").strip() != commit:
        raise ValueError(f"Local Git snapshot does not match pinned commit: {accession}")
    if git(repo, "describe", "--tags", "--exact-match", commit).strip() != version:
        raise ValueError(f"Local Git tag does not match pinned version: {accession}")
    description = json.loads(git(repo, "show", f"{commit}:dataset_description.json"))
    actual_doi = description.get("DatasetDOI", "").removeprefix("doi:").removeprefix("https://doi.org/")
    if actual_doi != spec["dataset_doi"]:
        raise ValueError(f"Dataset DOI differs from configured pinned source: {accession}")
    participant_rows = list(csv.DictReader(io.StringIO(
        git(repo, "show", f"{commit}:participants.tsv").lstrip("\ufeff")
    ), delimiter="\t"))
    labels = [r.get("participant_id", "") for r in participant_rows]
    if not labels or any(not label for label in labels) or len(labels) != len(set(labels)):
        raise ValueError("Participant reference metadata must have unique nonempty labels")
    label_set = set(labels)
    paths = git(repo, "ls-tree", "-r", "-z", "--name-only", commit).split("\0")
    assertions = []
    for path in filter(None, paths):
        parts = PurePosixPath(path).parts
        if len(parts) < 3 or not parts[0].startswith("sub-"):
            continue
        datatype, name = parts[-2:]
        if datatype == "eeg" and name.endswith("_eeg.vhdr"):
            suffix, extension, modality = "eeg", ".vhdr", "EEG"
        elif datatype == "func" and name.endswith("_bold.nii.gz"):
            suffix, extension, modality = "bold", ".nii.gz", "MRI"
        else:
            continue
        tokens = name.removesuffix(extension).split("_")
        if tokens[-1] != suffix:
            raise ValueError(f"Unexpected anchor suffix: {path}")
        entities = {}
        for token in tokens[:-1]:
            key, sep, value = token.partition("-")
            if not sep or not value or key in entities:
                raise ValueError(f"Invalid BIDS entity in anchor: {path}")
            entities[key] = value
        participant = "sub-" + entities.get("sub", "")
        session = "ses-" + entities["ses"] if "ses" in entities else ""
        if (participant not in label_set or parts[0] != participant
                or not entities.get("task")):
            raise ValueError(f"Anchor identity could not be bound to reference metadata: {path}")
        expected_parts = (participant, session, datatype, name) if session else (
            participant, datatype, name
        )
        if parts != expected_parts:
            raise ValueError(f"Anchor hierarchy disagrees with filename: {path}")
        assertions.append({
            "assertion_id": stable_id("I3", ns, version, commit, path),
            "acquisition_id": stable_id(ns, version, path),
            "dataset_namespace": ns,
            "dataset_version": version,
            "participant_id": participant,
            "participant_record_key": stable_id(ns, version, participant),
            "source_path": path,
            "modality": modality,
            "task": entities["task"],
            "session_id": session,
            "direction": entities.get("dir", ""),
            "evidence_source": "https://doi.org/" + actual_doi,
            "source_revision": commit,
        })
    if not assertions:
        raise ValueError(f"No configured EEG/MRI logical anchors found: {accession}")
    return assertions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--config", type=Path,
                        default=Path("config/pairing_evidence_sources_v2.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    config = json.loads(args.config.read_bytes())
    if config.get("source_version") != "1.0" or not config.get("datasets"):
        raise ValueError("Unsupported or empty evidence source configuration")
    entries = []
    for spec in config["datasets"]:
        entries.extend(extract_snapshot(args.dataset_root / spec["dataset_accession"], spec))
    artifact = {
        "evidence_version": "1.0",
        "origin": "version_pinned_bids_git_tree_and_participant_metadata",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "snapshots": config["datasets"],
        "assertions": sorted(entries, key=lambda r: r["acquisition_id"]),
    }
    # Check representation before writing; candidate evidence remains unapproved.
    payload = (json.dumps(artifact, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    parse_identity_evidence(artifact, digest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Do not silently overwrite the artifact a reviewer may already have received.
    with args.output.open("xb") as handle:
        handle.write(payload)
    from collections import Counter
    print(json.dumps({
        "assertions": len(entries),
        "modalities": dict(Counter(e["modality"] for e in entries)),
        "evidence_sha256": digest,
        "approved_assertions": 0,
        "review_status": "pending_external_review",
        "output": str(args.output),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
