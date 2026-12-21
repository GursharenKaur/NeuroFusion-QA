"""Read-only, version-pinned BIDS subset budget planning.

Reads Git tree metadata and small annex pointer blobs, not biomedical content.
The report is a selection plan, not a validation or content-integrity result.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path, PurePosixPath

PINNED = {
    "ds004796": {"version": "1.1.0", "commit": "43d5135ee242c4bb112274b9364eb4eb6e7ec69c",
                 "required_modalities": ["eeg", "func"]},
    "ds004504": {"version": "1.0.9", "commit": "63b2ec152bc3cd4487d131124f10f767ebe543bc",
                 "required_modalities": ["eeg"]},
}
ANNEX = re.compile(r"(?:^|/)(SHA256E?|SHA512E?)-s([0-9]+)--([0-9a-fA-F]+)(?:\.[^/]+)?(?:$|/)")
SUBJECT = re.compile(r"sub-[a-zA-Z0-9]+")
ROOT_METADATA = {"dataset_description.json", "README", "README.md", "CHANGES", "LICENSE",
                 "participants.tsv", "participants.json"}
IMAGE_SUFFIXES = (".nii", ".nii.gz")
EEG_SUFFIXES = (".vhdr", ".set", ".edf", ".bdf", ".fif")


def git(repo, *args, data=None):
    run = subprocess.run(["git", "-C", str(repo), *args], input=data, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, check=False)
    if run.returncode:
        raise RuntimeError(run.stderr.decode("utf-8", "replace").strip())
    return run.stdout


def parse_tree(raw):
    entries = []
    for record in raw.split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        path = path.decode("utf-8")
        p = PurePosixPath(path)
        if p.is_absolute() or ".." in p.parts or not p.parts:
            raise ValueError("Unsafe repository path")
        entries.append({"path": path, "mode": mode.decode(), "kind": kind.decode(),
                        "oid": oid.decode(), "git_blob_bytes": None if size == b"-" else int(size)})
    if len({e["path"] for e in entries}) != len(entries):
        raise ValueError("Duplicate tracked path")
    return entries


def parse_batch(raw, oids):
    result, pos = {}, 0
    for oid in oids:
        end = raw.find(b"\n", pos)
        if end < 0:
            raise ValueError("Truncated cat-file response")
        header = raw[pos:end].split()
        if len(header) != 3 or header[0].decode() != oid or header[1] != b"blob":
            raise ValueError("Unexpected cat-file response")
        size = int(header[2]); start = end + 1; finish = start + size
        if finish >= len(raw) or raw[finish:finish+1] != b"\n":
            raise ValueError("Truncated blob")
        result[oid] = raw[start:finish]
        pos = finish + 1
    if pos != len(raw):
        raise ValueError("Unexpected trailing cat-file data")
    return result


def annex_details(blob):
    # The committed symlink or annex pointer contains a declared content key,
    # which is not an independently measured file size or digest.
    try:
        text = blob.decode("utf-8").strip().replace("\\", "/")
    except UnicodeError:
        return None
    m = ANNEX.search(text)
    if not m:
        return None
    alg, size, sha = m.groups()
    if len(sha) != (64 if alg.startswith("SHA256") else 128):
        return None
    return {"declared_content_bytes": int(size), "declared_hash_algorithm": alg.rstrip("E"),
            "declared_hash": sha.lower()}


def relevant(entry):
    p = PurePosixPath(entry["path"])
    if len(p.parts) > 1:
        return bool(SUBJECT.fullmatch(p.parts[0]))
    return p.name in ROOT_METADATA or (p.name.startswith("task-") and p.suffix == ".json")


def inspect_entries(entries, pointer_blobs, required_modalities, count, max_bytes):
    roots, all_subjects = [], defaultdict(list)
    for e in entries:
        if not relevant(e):
            continue
        r = dict(e)
        # Git tree mode 120000 is a symlink, not the content it represents.
        if r["mode"] == "120000":
            details = annex_details(pointer_blobs.get(r["oid"], b""))
            r.update(details or dict(declared_content_bytes=None, declared_hash_algorithm=None, declared_hash=None))
            r["size_source"] = "annex_key" if details else "unresolved_symlink"
        elif r["kind"] == "blob" and r["mode"] in ("100644", "100755"):
            r["declared_content_bytes"] = r["git_blob_bytes"]
            r["size_source"] = "git_blob"
        else:
            r["declared_content_bytes"] = None
            r["size_source"] = "unsupported_git_entry"
        parts = PurePosixPath(r["path"]).parts
        if len(parts) == 1:
            roots.append(r)
        else:
            all_subjects[parts[0]].append(r)
    def summary(subject, files):
        modalities = set()
        for f in files:
            path = PurePosixPath(f["path"])
            if "func" in path.parts[1:-1] and path.name.endswith(IMAGE_SUFFIXES):
                modalities.add("func")
            if "eeg" in path.parts[1:-1] and path.name.endswith(EEG_SUFFIXES):
                modalities.add("eeg")
        unknown = sum(f["declared_content_bytes"] is None for f in files)
        return dict(participant=subject, tracked_raw_entries=len(files), modalities=sorted(modalities),
                    unknown_size_entries=unknown, declared_total_bytes=sum(f["declared_content_bytes"] or 0 for f in files),
                    eligible=not unknown and set(required_modalities)<=modalities)
    participants = [summary(subject, files) for subject, files in sorted(all_subjects.items())]
    candidates = sorted((p for p in participants if p["eligible"]),key=lambda p:(p["declared_total_bytes"],p["participant"]))
    selected = candidates[:count]
    root_unknown = sum(f["declared_content_bytes"] is None for f in roots)
    root_bytes = sum(f["declared_content_bytes"] or 0 for f in roots)
    totals = root_bytes + sum(p["declared_total_bytes"] for p in selected)
    problems = []
    if not {"dataset_description.json", "participants.tsv"} <= {f["path"] for f in roots}:
        problems.append("required_root_metadata_missing")
    if root_unknown:
        problems.append("root_metadata_size_unresolved")
    if len(selected) != count:
        problems.append("insufficient_eligible_complete_subject_directories")
    if totals > max_bytes:
        problems.append("scope_exceeds_predeclared_storage_cap")
    return dict(status="planned" if not problems else "blocked", problems=problems,
                requested_subject_count=count, eligible_subject_count=len(candidates),
                all_subject_count=len(participants), root_metadata_entries=len(roots),
                root_metadata_bytes=root_bytes, root_unknown_size_entries=root_unknown,
                selected_subjects=selected, subset_declared_bytes=totals,
                subset_declared_gib=totals/(1024**3),
                max_subset_bytes=max_bytes, subject_sizes=participants,
                selected_files=roots+[f for p in selected for f in all_subjects[p["participant"]]])


def plan(repo, accession, count, cap):
    pin=PINNED[accession]
    rev=git(repo,"rev-parse","HEAD").decode().strip()
    tag=git(repo,"describe","--tags","--exact-match","HEAD").decode().strip()
    if rev!=pin["commit"] or tag!=pin["version"]:
        raise ValueError(f"{accession}: unexpected snapshot {tag}@{rev}")
    entries=parse_tree(git(repo,"ls-tree","-r","-l","-z","HEAD"))
    pointers=sorted({e["oid"] for e in entries if relevant(e) and e["mode"]=="120000"})
    blobs=parse_batch(git(repo,"cat-file","--batch",data=("".join(x+"\n" for x in pointers)).encode()),pointers) if pointers else {}
    result=inspect_entries(entries,blobs,pin["required_modalities"],count,cap)
    result.update(accession=accession,version=tag,git_commit=rev,source_scope="raw_subject_directories_plus_selected_root_metadata",
                  required_modalities=pin["required_modalities"])
    if git(repo,"rev-parse","HEAD").decode().strip()!=rev:
        raise RuntimeError("Snapshot revision changed during inspection")
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dataset-root",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--subjects-per-dataset",type=int,default=2)
    p.add_argument("--max-subset-gib",type=float,default=3)
    a=p.parse_args()
    if a.subjects_per_dataset<1 or not 0<a.max_subset_gib<=10:
        p.error("Choose a positive subject count and a subset cap of at most 10 GiB")
    if a.output.exists():
        raise FileExistsError("Choose a new output report")
    root=a.dataset_root.resolve()
    out=a.output.resolve()
    if root==out or root in out.parents:
        raise ValueError("Write the selection report outside the immutable dataset root")
    results={}
    for accession in PINNED:
        try:
            results[accession]=plan(root/accession,accession,a.subjects_per_dataset,int(a.max_subset_gib*1024**3))
        except Exception as exc:
            results[accession]=dict(accession=accession,status="blocked",problems=[f"{type(exc).__name__}: {exc}"])
    totals=[r.get("subset_declared_bytes",0) for r in results.values()]
    report=dict(report_version="1.0",status="planned" if all(r["status"]=="planned" for r in results.values()) else "blocked",
                selection_rule="lowest_declared_size_then_subject_label_before_any_tool_validation",
                content_retrieved=False,content_hashes_verified=False,
                scope_note="Raw BIDS subset planning only. No derivatives, sourcedata, or complete-dataset validation. Root participants.tsv must be filtered in a later isolated copy.",
                datasets=results,combined_planned_bytes=sum(totals),
                estimated_peak_base_plus_one_largest_copy_bytes=sum(totals)+max(totals))
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    summary={k:{x:r[x] for x in ("status","problems","eligible_subject_count","selected_subjects","subset_declared_gib") if x in r} for k,r in results.items()}
    print(json.dumps({"status":report["status"],"datasets":summary,
                      "combined_planned_GiB":sum(totals)/1024**3,
                      "estimated_peak_base_plus_one_copy_GiB":report["estimated_peak_base_plus_one_largest_copy_bytes"]/1024**3,
                      "output":str(a.output)},indent=2))
    return int(report["status"]!="planned")


if __name__=="__main__":
    sys.exit(main())
