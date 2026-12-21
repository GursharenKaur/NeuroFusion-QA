"""Verify the selected OpenNeuro snapshot files; optionally retrieve exact bytes.

No checkout, git-annex modification, broad bucket sync, or ground-truth access.
S3 is a transport, not a version authority: pinned Git blobs and annex hashes
are the authority. If S3 cannot provide those bytes, fail closed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from urllib.request import Request, urlopen

GIB = 1024 ** 3
BUDGET = 7 * GIB
RESERVE = 10 * GIB
CHUNK = 1024 * 1024
PINS = {
    "ds004796": ("1.1.0", "43d5135ee242c4bb112274b9364eb4eb6e7ec69c"),
    "ds004504": ("1.0.9", "63b2ec152bc3cd4487d131124f10f767ebe543bc"),
}
ANNEX = re.compile(r"SHA256E-s([0-9]+)--([0-9a-f]{64})(?:\.[^/]+)?\Z")


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def save_json(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def safe_path(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError(f"Unsafe path: {value!r}")
    pieces = value.split("/")
    if any(p in ("", ".", "..") or p.lower() == ".git" or p.endswith((" ", ".")) for p in pieces):
        raise ValueError(f"Unsafe path: {value!r}")
    if PurePosixPath(value).is_absolute():
        raise ValueError(f"Absolute dataset path: {value!r}")
    return value


def tree(repo, commit):
    result = {}
    for raw in git(repo, "ls-tree", "-r", "-z", commit).split(b"\0"):
        if not raw:
            continue
        header, path = raw.decode("utf-8").split("\t", 1)
        mode, kind, oid = header.split()
        result[path] = (mode, kind, oid)
    return result


def read_blob(repo, oid, size):
    # Non-annex blobs in these snapshots are metadata. Do not read an
    # unexpected large blob into memory.
    if not isinstance(size, int) or not 0 <= size <= 64 * CHUNK:
        raise ValueError("Unexpected Git blob size")
    data = git(repo, "cat-file", "blob", oid)
    blob_oid = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
    if len(data) != size or blob_oid != oid:
        raise ValueError(f"Git blob verification failed: {oid}")
    return data


def annex_details(pointer):
    key = pointer.decode("utf-8").strip().rsplit("/", 1)[-1]
    match = ANNEX.fullmatch(key)
    if match is None:
        raise ValueError("Unsupported or malformed annex content key")
    size, digest = match.groups()
    if int(size) <= 0:
        raise ValueError("Nonpositive annex object size")
    return int(size), digest, key


def subset_participants(data, selected):
    text = io.StringIO(data.decode("utf-8-sig"), newline="")
    rows = csv.reader(text, delimiter="\t", strict=True)
    header = next(rows)
    if len(set(header)) != len(header) or "participant_id" not in header:
        raise ValueError("Invalid participants.tsv header")
    index = header.index("participant_id")
    chosen = []
    seen = set()
    for row in rows:
        if len(row) != len(header):
            raise ValueError("Malformed participants.tsv row")
        label = row[index]
        if label in seen or not label:
            raise ValueError("Duplicate or empty participant identifier in source")
        seen.add(label)
        if label in selected:
            chosen.append(row)
    if {r[index] for r in chosen} != selected:
        raise ValueError("Selected participant missing from pinned metadata")
    out = io.StringIO(newline="")
    writer = csv.writer(out, delimiter="\t", lineterminator="\n")
    writer.writerow(header)
    writer.writerows(chosen)
    return out.getvalue().encode("utf-8")


def inspect_dataset(repo, accession, spec):
    version, commit = PINS[accession]
    if (spec.get("status"), spec.get("version"), spec.get("git_commit")) != ("planned", version, commit):
        raise ValueError(f"{accession}: plan does not match pinned version")
    if git(repo, "rev-parse", "HEAD").decode().strip() != commit:
        raise ValueError(f"{accession}: local snapshot commit differs")
    if git(repo, "rev-parse", f"refs/tags/{version}^{{commit}}").decode().strip() != commit:
        raise ValueError(f"{accession}: local snapshot tag differs")

    participants = [p["participant"] for p in spec["selected_subjects"]]
    selected = set(participants)
    if len(participants) != 2 or len(selected) != 2 or any(
        not re.fullmatch(r"sub-[A-Za-z0-9]+", p) for p in participants
    ):
        raise ValueError("Expected exactly two distinct selected participants")

    entries = tree(repo, commit)
    files = spec["selected_files"]
    paths = [safe_path(f["path"]) for f in files]
    if len({p.casefold() for p in paths}) != len(paths):
        raise ValueError("Duplicated or case-colliding selected paths")
    required_raw = {p for p in entries if p.split("/")[0] in selected}
    if required_raw != {p for p in paths if p.split("/")[0] in selected}:
        raise ValueError("Plan does not contain complete chosen raw subject directories")
    if not {"dataset_description.json", "participants.tsv"}.issubset(paths):
        raise ValueError("Required root metadata missing from plan")
    for p in paths:
        if "/" in p and p.split("/")[0] not in selected:
            raise ValueError(f"Unexpected nested path outside selected subjects: {p}")

    results = []
    for f in files:
        p = f["path"]
        mode, kind, oid = entries[p]
        if (mode, kind, oid) != (f["mode"], f["kind"], f["oid"]) or kind != "blob":
            raise ValueError(f"Plan/Git tree mismatch: {p}")
        blob = read_blob(repo, oid, f["git_blob_bytes"])
        size = f["declared_content_bytes"]
        if mode == "120000":
            expected_size, digest, key = annex_details(blob)
            if expected_size != size:
                raise ValueError(f"Plan/annex size mismatch: {p}")
            url = "https://s3.amazonaws.com/openneuro.org/" + accession + "/" + quote(p, safe="/")
            row = dict(path=p, git_oid=oid, source="annex_s3_transport",
                       declared_bytes=size, source_sha256=digest, annex_key=key, url=url)
        elif mode in ("100644", "100755"):
            if size != len(blob):
                raise ValueError(f"Plan/Git blob size mismatch: {p}")
            transformed = subset_participants(blob, selected) if p == "participants.tsv" else blob
            row = dict(path=p, git_oid=oid, source="git_blob",
                       declared_bytes=size, source_sha256=sha256(blob),
                       output_sha256=sha256(transformed), output_bytes=len(transformed),
                       transformation="filter_selected_participants" if p == "participants.tsv" else "none")
        else:
            raise ValueError(f"Unsupported Git mode: {mode}")
        results.append(row)
    total = sum(r["declared_bytes"] for r in results)
    if total != spec["subset_declared_bytes"]:
        raise ValueError(f"{accession}: plan total mismatch")
    if total > BUDGET:
        raise ValueError(f"{accession}: exceeds 7 GiB cap")
    return dict(accession=accession, version=version, git_commit=commit,
                participants=participants, declared_bytes=total, files=results)


def response_length(response, expected):
    raw = response.headers.get("Content-Length")
    if raw is None or int(raw) != expected or response.status != 200:
        raise ValueError(f"Unexpected remote response: status={response.status}, length={raw}, expected={expected}")
    encoding = response.headers.get("Content-Encoding")
    if encoding not in (None, "", "identity"):
        raise ValueError(f"Unexpected content encoding: {encoding}")


def head_file(row, timeout):
    request = Request(row["url"], method="HEAD", headers={"Accept-Encoding": "identity"})
    with urlopen(request, timeout=timeout) as response:
        response_length(response, row["declared_bytes"])
        return dict(status="size_matched_not_content_verified",
                    content_length=int(response.headers["Content-Length"]),
                    etag=response.headers.get("ETag"),
                    last_modified=response.headers.get("Last-Modified"),
                    final_url=response.geturl())


def download_file(row, path, timeout):
    partial = path.with_name(path.name + ".partial")
    digest = hashlib.sha256()
    received = 0
    request = Request(row["url"], headers={"Accept-Encoding": "identity"})
    with urlopen(request, timeout=timeout) as response:
        response_length(response, row["declared_bytes"])
        with partial.open("xb") as out:
            while chunk := response.read(CHUNK):
                received += len(chunk)
                if received > row["declared_bytes"]:
                    raise ValueError("Remote file exceeds declared size")
                out.write(chunk)
                digest.update(chunk)
        actual = digest.hexdigest()
        if received != row["declared_bytes"] or actual != row["source_sha256"]:
            raise ValueError(f"Content verification failed: bytes={received}, sha256={actual}")
        details = dict(output_bytes=received, output_sha256=actual,
                       final_url=response.geturl(), etag=response.headers.get("ETag"))
    partial.rename(path)
    return details


def verify_materialized(path, row):
    expected_size = row.get("output_bytes", row["declared_bytes"])
    expected_hash = row.get("output_sha256", row["source_sha256"])
    if path.is_symlink() or not path.is_file() or path.stat().st_size != expected_size:
        raise ValueError(f"Materialized file size/type mismatch: {path.name}")
    with path.open("rb") as handle:
        actual = hashlib.file_digest(handle, "sha256").hexdigest()
    if actual != expected_hash:
        raise ValueError(f"Materialized content digest mismatch: {path.name}")


def run(args):
    source = args.dataset_root.resolve()
    output = args.output_root.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("Output and original snapshot root must be disjoint")
    plan_bytes = args.plan.read_bytes()
    plan = json.loads(plan_bytes.decode("utf-8-sig"))
    if plan.get("status") != "planned" or set(plan.get("datasets", {})) != set(PINS):
        raise ValueError("An approved-scope, successfully planned report is required")
    if plan.get("content_retrieved") is not False or plan.get("content_hashes_verified") is not False:
        raise ValueError("Expected an original planning report")
    if args.mode == "materialize" and not args.confirm_download:
        raise ValueError("Materialization requires --confirm-download")

    output.mkdir(parents=True, exist_ok=False)
    report_path = output / "materialization_report.json"
    report = dict(mode=args.mode, status="started", plan_sha256=sha256(plan_bytes),
                  started_utc=utc(), datasets={}, errors=[],
                  transport="public_openneuro_s3_exact_path",
                  content_hashes_verified=False, full_dataset=False)
    save_json(report_path, report)
    current_row = None
    try:
        for accession in PINS:
            report["datasets"][accession] = inspect_dataset(
                source / accession, accession, plan["datasets"][accession])
        totals = [r["declared_bytes"] for r in report["datasets"].values()]
        total, peak = sum(totals), sum(totals) + max(totals)
        if total > BUDGET or total != plan["combined_planned_bytes"] or peak != plan["estimated_peak_base_plus_one_largest_copy_bytes"]:
            raise ValueError("Combined storage scope or plan estimate differs")
        free = shutil.disk_usage(output).free
        report["storage"] = dict(base_bytes=total, estimated_peak_bytes=peak,
                                 free_bytes=free, reserve_bytes=RESERVE)
        save_json(report_path, report)
        if free < peak + RESERVE:
            raise ValueError("Insufficient storage for base, one largest copy, and 10 GiB reserve")

        failures = []
        for accession, dataset in report["datasets"].items():
            for row in dataset["files"]:
                if row["source"] != "annex_s3_transport":
                    continue
                try:
                    row["head"] = head_file(row, args.timeout_seconds)
                except Exception as exc:
                    row["head"] = dict(status="failed", error=f"{type(exc).__name__}: {exc}")
                    failures.append(f"{accession}/{row['path']}")
                print(f"HEAD {accession}/{row['path']}: {row['head']['status']}", flush=True)
                save_json(report_path, report)
        if failures:
            raise RuntimeError("Remote size preflight failed for " + ", ".join(failures))

        if args.mode == "preflight":
            report["status"] = "remote_size_preflight_passed"
        else:
            for accession, dataset in report["datasets"].items():
                repo = source / accession
                selected = set(dataset["participants"])
                for row in dataset["files"]:
                    current_row = row
                    row["materialization_status"] = "started"
                    save_json(report_path, report)
                    print(f"Materializing {accession}/{row['path']}", flush=True)
                    dest = output / "datasets" / accession / row["path"]
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if shutil.disk_usage(output).free < RESERVE + row["declared_bytes"]:
                        raise ValueError("Storage reserve would be exceeded")
                    if row["source"] == "git_blob":
                        size = row["declared_bytes"]
                        data = read_blob(repo, row["git_oid"], size)
                        if row["path"] == "participants.tsv":
                            data = subset_participants(data, selected)
                        with dest.open("xb") as handle:
                            handle.write(data)
                    else:
                        row.update(download_file(row, dest, args.timeout_seconds))
                    verify_materialized(dest, row)
                    row["materialization_status"] = "verified"
                    current_row = None
                    save_json(report_path, report)
                if git(repo, "rev-parse", "HEAD").decode().strip() != dataset["git_commit"]:
                    raise ValueError("Original snapshot revision changed")
            report["status"] = "materialized_verified_subsets"
            report["content_hashes_verified"] = True
    except (Exception, KeyboardInterrupt) as exc:
        report["status"] = "failed"
        if current_row is not None:
            current_row["materialization_status"] = "failed"
            current_row["materialization_error"] = f"{type(exc).__name__}: {exc}"
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        print(report["errors"][-1], file=sys.stderr)
    finally:
        report["finished_utc"] = utc()
        save_json(report_path, report)

    print(json.dumps(dict(status=report["status"], mode=report["mode"],
                          content_hashes_verified=report["content_hashes_verified"],
                          storage=report.get("storage"),
                          datasets={a: dict(files=len(d["files"]),
                                            verified=sum(r.get("materialization_status") == "verified" for r in d["files"]),
                                            remote_size_matched=sum(r.get("head", {}).get("status") == "size_matched_not_content_verified" for r in d["files"]))
                                    for a, d in report["datasets"].items()},
                          errors=report["errors"], report=str(report_path)), indent=2))
    return int(report["status"] == "failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--mode", choices=["preflight", "materialize"], default="preflight")
    parser.add_argument("--confirm-download", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=120)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("timeout must be positive")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
