"""E4 file-level baseline feasibility: immutable verified subsets, controlled cases.

Plan independently of validator results. Execute reference and fault stages
separately in WSL. Keep all execution artifacts, never give a truth file to a
baseline, and retain at most one disposable dataset copy.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from collections import Counter
from importlib.metadata import distribution, version
from pathlib import Path, PurePosixPath

PINS = {"ds004796": ("1.1.0", "43d5135ee242c4bb112274b9364eb4eb6e7ec69c"),
        "ds004504": ("1.0.9", "63b2ec152bc3cd4487d131124f10f767ebe543bc")}
METHODS = ("bids_validator", "cubids_validate", "cubids_group")
RESERVE = 10 * 1024**3


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def hash_file(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def write_json(path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def relpath(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError(f"Unsafe path: {value!r}")
    if any(x in ("", ".", "..") for x in value.split("/")) or PurePosixPath(value).is_absolute():
        raise ValueError(f"Unsafe path: {value!r}")
    return value


def inventory(root):
    """Enumerate regular files, refusing symlinks anywhere in the input tree."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"Missing or symlink dataset: {root}")
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = path
        elif not path.is_dir():
            raise ValueError(f"Unexpected special file: {path}")
    return result


def verify_tree(root, expected):
    files = inventory(root)
    if set(files) != set(expected):
        raise ValueError("Materialized file inventory differs from the verified report")
    for name, path in files.items():
        row = expected[name]
        if path.stat().st_size != row["bytes"] or hash_file(path) != row["sha256"]:
            raise ValueError(f"File content changed: {name}")


def read_verified(root):
    report_path = root / "materialization_report.json"
    report = read_json(report_path)
    if report.get("status") != "materialized_verified_subsets" or report.get("content_hashes_verified") is not True:
        raise ValueError("Materialized subsets are not fully verified")
    if set(report.get("datasets", {})) != set(PINS):
        raise ValueError("Unexpected dataset scope")
    expected = {}
    for accession, (ver, commit) in PINS.items():
        dataset = report["datasets"][accession]
        if (dataset["version"], dataset["git_commit"]) != (ver, commit):
            raise ValueError("Dataset pin mismatch")
        rows = dataset["files"]
        files = {}
        for row in rows:
            name = relpath(row["path"])
            if name in files or row.get("materialization_status") != "verified":
                raise ValueError("Duplicate or unverified materialized file")
            size, digest = row["output_bytes"], row["output_sha256"]
            if not isinstance(size, int) or size < 0 or len(digest) != 64:
                raise ValueError("Invalid materialized digest or size")
            files[name] = dict(bytes=size, sha256=digest)
        expected[accession] = files
        verify_tree(root / "datasets" / accession, files)
    return hash_file(report_path), expected


def anchor_sidecar(name):
    if name.endswith(".nii.gz"):
        return name[:-7] + ".json"
    if name.endswith(".set"):
        return name[:-4] + ".json"
    return None


def entities(name):
    bits = PurePosixPath(name).stem.split("_")
    if not bits or any("-" not in x for x in bits[:-1]):
        return None
    pairs = [x.split("-", 1) for x in bits[:-1]]
    if len(set(k for k, _ in pairs)) != len(pairs):
        return None
    return bits[-1], dict(pairs)


def applicable_sidecar(candidate, target):
    """Conservative inheritance check: ancestor + same suffix + entity subset."""
    cp, tp = PurePosixPath(candidate), PurePosixPath(target)
    if cp.parent != tp.parent and cp.parent not in tp.parents:
        return False
    c, t = entities(candidate), entities(target)
    return bool(c and t and c[0] == t[0] and all(t[1].get(k) == v for k, v in c[1].items()))


def valid_json_objects(root, files):
    def reject_constant(value):
        raise ValueError(f"Non-JSON constant: {value}")
    result = {}
    for name in sorted(files):
        if not name.endswith(".json"):
            continue
        try:
            value = json.loads((root / name).read_text(encoding="utf-8-sig"), parse_constant=reject_constant)
        except (ValueError, UnicodeError):
            # Existing malformed metadata stays in the reference dataset;
            # no mutations are selected from it.
            continue
        if isinstance(value, dict):
            result[name] = value
    return result


def mutation(root, sidecar, value, field, before, after, anchor):
    raw = (root / sidecar).read_bytes()
    changed = (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    if raw == changed:
        raise ValueError("Mutation did not change bytes")
    return dict(path=sidecar, anchor=anchor, field=field, original_value=before,
                modified_value=after, before_sha256=hash_bytes(raw),
                after_sha256=hash_bytes(changed),
                after_bytes_b64=base64.b64encode(changed).decode("ascii"))


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def case(accession, name, kind, change=None, reason=None, peer=None):
    expected = None
    if change and kind in ("required_field_removal", "invalid_field_type"):
        expected = dict(severity="error",
                        code="SIDECAR_KEY_REQUIRED" if kind == "required_field_removal" else "JSON_SCHEMA_VALIDATION_ERROR",
                        subCode=change["field"], eligible_locations=sorted({change["path"],change["anchor"]}))
    elif change and kind == "valid_metadata_variation":
        expected = dict(type="allowed_numeric_metadata_variation",grouping_review=True)
    return dict(case_id=f"{accession}__{name}", accession=accession, name=name,
                kind=kind, status="planned" if change is not None or kind == "reference" else "not_eligible",
                reason=reason, mutation=change, peer_anchor=peer, expected=expected)


def build_cases(root, expected):
    cases = []
    for accession in PINS:
        dataset = root / "datasets" / accession
        files = expected[accession]
        objects = valid_json_objects(dataset, files)
        candidates = []
        for anchor in sorted(files):
            if accession == "ds004796" and not anchor.endswith("_bold.nii.gz"):
                continue
            if accession == "ds004504" and not anchor.endswith("_eeg.set"):
                continue
            sidecar = anchor_sidecar(anchor)
            if sidecar in objects:
                candidates.append((anchor, sidecar, objects[sidecar]))
        cases.append(case(accession, "reference", "reference"))

        change = None
        for anchor, sidecar, obj in candidates:
            if not isinstance(obj.get("TaskName"), str) or not obj["TaskName"]:
                continue
            # Check for an inherited fallback. If an applicable JSON is not
            # parseable, conservatively do not select this missing-field case.
            possible = [n for n in files if n.endswith(".json") and n != sidecar
                        and applicable_sidecar(n, sidecar)]
            if any(n not in objects or "TaskName" in objects[n] for n in possible):
                continue
            edited = dict(obj)
            before = edited.pop("TaskName")
            change = mutation(dataset, sidecar, edited, "TaskName", before, None, anchor)
            break
        cases.append(case(accession, "missing_task_name", "required_field_removal",
                          change, None if change else "No exact sidecar with a nonempty TaskName and no inherited fallback"))

        field = "EchoTime" if accession == "ds004796" else "SamplingFrequency"
        change = None
        for anchor, sidecar, obj in candidates:
            if not is_number(obj.get(field)) or obj[field] <= 0:
                continue
            edited = dict(obj)
            edited[field] = "invalid_numeric_type_fixture"
            change = mutation(dataset, sidecar, edited, field, obj[field], edited[field], anchor)
            break
        cases.append(case(accession, "invalid_numeric_type", "invalid_field_type",
                          change, None if change else f"No positive numeric {field} in an exact sidecar"))

        if accession == "ds004796":
            change, peer = None, None
            # Match across participant labels by all other BIDS entities.
            for i, (a, s, obj) in enumerate(candidates):
                ae = entities(s)
                if not ae or not is_number(obj.get("EchoTime")) or not 0 < obj["EchoTime"] <= 0.1:
                    continue
                for b, t, other in candidates[i+1:]:
                    be = entities(t)
                    if not be or ae[1].get("sub") == be[1].get("sub"):
                        continue
                    if {k:v for k,v in ae[1].items() if k != "sub"} != {k:v for k,v in be[1].items() if k != "sub"}:
                        continue
                    if not is_number(other.get("EchoTime")) or other["EchoTime"] != obj["EchoTime"]:
                        continue
                    value = round(other["EchoTime"] + 0.035, 6)
                    if is_number(other.get("RepetitionTime")) and value >= other["RepetitionTime"]:
                        continue
                    edited = dict(other)
                    edited["EchoTime"] = value
                    change = mutation(dataset, t, edited, "EchoTime", other["EchoTime"], value, b)
                    peer = a
                    break
                if change:
                    break
            cases.append(case(accession, "echo_time_heterogeneity", "valid_metadata_variation",
                              change, None if change else "No matched cross-subject BOLD pair with equal usable EchoTime",
                              peer=peer))
    return cases


def plan(root):
    digest, expected = read_verified(root)
    return dict(version="1.0", dataset_scope="two_size_selected_raw_subjects_per_dataset",
                materialization_report_sha256=digest,
                selection_rule="lexicographic eligible exact sidecar, no validator outputs used",
                cases=build_cases(root, expected)), expected


def applicability(c, method):
    if method != "cubids_group":
        return None
    if c["accession"] != "ds004796":
        return "MRI grouping not applicable to EEG-only subset"
    if c["kind"] not in ("reference", "valid_metadata_variation"):
        return "Grouping evaluated for acquisition-parameter heterogeneity, not metadata compliance"
    return None


def normal_location(value):
    return str(value or "").replace("\\", "/").lstrip("/")


def normal_issue(row):
    return dict(severity=str(row.get("severity") or "").lower(),
                code=str(row.get("code") or ""), subCode=str(row.get("subCode") or ""),
                location=normal_location(row.get("location")),
                rule=str(row.get("rule") or ""))


def issue_key(row):
    return tuple(row[k] for k in ("severity", "code", "subCode", "location", "rule"))


def read_tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise ValueError(f"Missing TSV header: {path}")
        return list(reader), reader.fieldnames


def parse_result(method, dest, rc, expected):
    schema_version = None
    if method == "bids_validator":
        if rc not in (0, 16):
            raise ValueError(f"Unexpected validator return code: {rc}")
        report = read_json(dest / "report.json")
        rows = report["issues"]["issues"]
        if isinstance(report.get("summary"), dict):
            schema_version = report["summary"].get("schemaVersion")
        if not isinstance(rows, list):
            raise ValueError("Validator issues are not a list")
        if bool(any(r.get("severity") == "error" for r in rows)) != (rc == 16):
            raise ValueError("Validator status and issue severity disagree")
    elif method == "cubids_validate":
        if rc != 0:
            raise ValueError(f"CuBIDS validation command failed: {rc}")
        rows, columns = read_tsv(dest / "validation_validation.tsv")
        if not {"severity", "code", "location", "subCode"}.issubset(columns):
            raise ValueError("Unexpected CuBIDS validation columns")
    else:
        if rc != 0:
            raise ValueError(f"CuBIDS grouping command failed: {rc}")
        rows, columns = read_tsv(dest / "grouping_files.tsv")
        if not {"FilePath", "KeyParamGroup", "EchoTime"}.issubset(columns):
            raise ValueError("Unexpected CuBIDS grouping columns")
        groups = {}
        for row in rows:
            name = normal_location(row["FilePath"])
            if name in groups:
                raise ValueError("Duplicate grouping file row")
            groups[name] = dict(group=row["KeyParamGroup"], echo_time=row["EchoTime"])
        expected_nifti = {p for p in expected if p.endswith(".nii.gz") or p.endswith(".nii")}
        if set(groups) != expected_nifti:
            raise ValueError("CuBIDS grouping coverage differs from NIfTI inventory")
        summary, _ = read_tsv(dest / "grouping_summary.tsv")
        return dict(kind="grouping", nifti_expected=len(expected_nifti),
                    nifti_grouped=len(groups), parameter_groups=len(summary), files=groups)
    issues = [normal_issue(row) for row in rows]
    if any(not r["severity"] or not r["code"] for r in issues):
        raise ValueError("Malformed validator issue record")
    return dict(kind="validation", severity_counts=dict(Counter(r["severity"] for r in issues)),
                schema_version=schema_version, issues=issues)


def compare_result(c, result, reference):
    if reference is None:
        return dict(status="reference_unavailable")
    if result["kind"] == "grouping":
        a, b = c["mutation"]["anchor"], c["peer_anchor"]
        old, new = reference["files"], result["files"]
        before_equal = old[a]["group"] == old[b]["group"]
        after_equal = new[a]["group"] == new[b]["group"]
        return dict(status="grouping_observed", baseline_same_group=before_equal,
                    fault_same_group=after_equal, localized_new_group_separation=before_equal and not after_equal,
                    original_echo_time=old[a]["echo_time"], observed_echo_time=new[a]["echo_time"],
                    reference_parameter_groups=reference["parameter_groups"],
                    experimental_parameter_groups=result["parameter_groups"])
    old = Counter(issue_key(r) for r in reference["issues"])
    new = Counter(issue_key(r) for r in result["issues"])
    added = list((new-old).elements())
    removed = list((old-new).elements())
    keys = ("severity", "code", "subCode", "location", "rule")
    out = dict(status="compared", added_by_severity=dict(Counter(r[0] for r in added)),
               removed_by_severity=dict(Counter(r[0] for r in removed)),
               added_errors=[dict(zip(keys,r)) for r in added if r[0] == "error"])
    if c["kind"] == "valid_metadata_variation":
        out["target_outcome"] = "valid_metadata_fixture_review_new_errors"
        return out
    change = c["mutation"]
    code = c["expected"]["code"]
    locations = set(c["expected"]["eligible_locations"])
    def matches(r):
        return r[0] == "error" and r[1] == code and r[2] == change["field"] and r[3] in locations
    out["expected_issue"] = dict(code=code, subCode=change["field"], eligible_locations=sorted(locations))
    if any(matches(r) for r in old):
        out["target_outcome"] = "preexisting_target_issue_unscorable"
    elif any(matches(r) for r in added):
        out["target_outcome"] = "localized_expected_new_error"
    else:
        out["target_outcome"] = "expected_error_not_observed_review_raw_findings"
    return out


def command_for(method, work, dest, validator, cubids):
    if method == "bids_validator":
        return [validator, str(work), "--json", "--outfile", str(dest / "report.json")]
    if method == "cubids_validate":
        return [cubids, "validate", str(work), str(dest / "validation"), "--local-validator", "--n-cpus", "1"]
    return [cubids, "group", str(work), str(dest / "grouping")]


def execute_job(c, method, root, expected, output, validator, cubids, timeout, reference):
    dest = output / "runs" / c["case_id"] / method
    dest.mkdir(parents=True, exist_ok=False)
    work = output / "_single_working_copy"
    if work.exists():
        raise RuntimeError("Previous working copy remains; stop before another copy")
    data = expected[c["accession"]]
    if shutil.disk_usage(output).free < sum(r["bytes"] for r in data.values()) + RESERVE:
        raise RuntimeError("Insufficient disk space for one copy plus safety reserve")
    row = dict(case_id=c["case_id"], accession=c["accession"], method=method, status="failed",
               return_code=None, error=None)
    started = time.perf_counter()
    try:
        shutil.copytree(root / "datasets" / c["accession"], work)
        verify_tree(work, data)
        change = c["mutation"]
        if change:
            target = work / relpath(change["path"])
            payload = base64.b64decode(change["after_bytes_b64"], validate=True)
            if hash_file(target) != change["before_sha256"] or hash_bytes(payload) != change["after_sha256"]:
                raise ValueError("Mutation bytes do not match the independently frozen plan")
            target.write_bytes(payload)
            if hash_file(target) != change["after_sha256"]:
                raise ValueError("Applied mutation verification failed")
        command = command_for(method, work, dest, validator, cubids)
        write_json(dest / "command.json", command)
        core_started = time.perf_counter()
        with (dest / "stdout.log").open("wb") as out, (dest / "stderr.log").open("wb") as err:
            proc = subprocess.run(command, stdout=out, stderr=err, timeout=timeout, check=False,
                                  env={**os.environ, "DENO_NO_PROMPT": "1"})
        row.update(return_code=proc.returncode, tool_seconds=time.perf_counter()-core_started)
        result = parse_result(method, dest, proc.returncode, data)
        write_json(dest / "parsed.json", result)
        row["status"] = "completed"
        row["result"] = {k:v for k,v in result.items() if k not in ("issues", "files")}
        if c["kind"] != "reference":
            row["comparison"] = compare_result(c, result, reference)
    except (Exception, KeyboardInterrupt) as exc:
        row["status"] = "failed"
        row["error"] = f"{type(exc).__name__}: {exc}"
        if isinstance(exc, (subprocess.TimeoutExpired, KeyboardInterrupt)):
            row["retain_working_copy"] = True
    row["elapsed_seconds"] = time.perf_counter()-started
    # All result artifacts, failures, plan and mutations survive. Delete only
    # the disposable copy; never delete the materialized source or reports.
    write_json(dest / "execution.json", row)
    if work.exists() and not row.get("retain_working_copy"):
        try:
            shutil.rmtree(work)
            row["working_copy_removed"] = True
        except Exception as exc:
            row["working_copy_removed"] = False
            row["cleanup_error"] = str(exc)
    write_json(dest / "execution.json", row)
    return row


def run_stage(root, output, planned, expected, stage, validator, cubids, timeout, reference_root=None):
    plan_hash = hash_bytes(json.dumps(planned, sort_keys=True).encode())
    ref_jobs = {}
    if stage == "faults":
        if reference_root is None:
            raise ValueError("Fault stage requires a completed reference execution index")
        ref_index = read_json(reference_root / "execution_index.json")
        if ref_index["stage"] != "reference" or ref_index["plan_sha256"] != plan_hash or not ref_index.get("base_unchanged"):
            raise ValueError("Reference run does not match verified base and plan")
        ref_jobs = {(r["accession"],r["method"]):r for r in ref_index["jobs"]}
    output.mkdir(parents=True, exist_ok=False)
    index = dict(stage=stage, plan_sha256=plan_hash, base_unchanged=False,
                 status="running", jobs=[], environment=dict(platform=platform.platform(),
                 python=sys.version, script_sha256=hash_file(Path(__file__)),
                 validator=validator, cubids=cubids))
    write_json(output / "execution_index.json", index)
    # Schedule all cases first; a blocked/interrupted job never disappears.
    cases = {c["case_id"]:c for c in planned["cases"]
             if (c["kind"] == "reference") == (stage == "reference")}
    for c in cases.values():
        for method in METHODS:
            reason = applicability(c, method)
            state = "not_applicable" if reason else "not_eligible" if c["status"] != "planned" else "scheduled"
            index["jobs"].append(dict(case_id=c["case_id"], accession=c["accession"], method=method, status=state,
                                      reason=reason or c["reason"]))
    def save():
        write_json(output / "execution_index.json", index)
    save()
    try:
        for tool, expected_ver in ((validator,"3.0.2"),(cubids,"1.3.0")):
            proc = subprocess.run([tool,"--version"],capture_output=True,timeout=60,check=False,
                                  env={**os.environ,"DENO_NO_PROMPT":"1"})
            name = "validator_version" if tool == validator else "cubids_version"
            details = dict(return_code=proc.returncode, stdout=proc.stdout.decode(errors="replace"),
                           stderr=proc.stderr.decode(errors="replace"), executable_sha256=hash_file(Path(tool)))
            index["environment"][name] = details
            save()
            if proc.returncode != 0 or expected_ver not in details["stdout"]:
                raise RuntimeError(f"Unexpected tool version: {tool}")
        for pkg, wanted in (("cubids", "1.3.0"), ("bids-validator-deno", "3.0.2"), ("deno", "2.9.9")):
            index["environment"][pkg] = version(pkg)
            if index["environment"][pkg] != wanted:
                save()
                raise RuntimeError(f"Unexpected package version: {pkg}")
        schema = Path(distribution("cubids").locate_file("cubids/data/schema.json"))
        index["environment"]["cubids_schema_sha256"] = hash_file(schema)
        save()
        for i, job in enumerate(index["jobs"]):
            if job["status"] != "scheduled":
                continue
            c = cases[job["case_id"]]
            reference = None
            if reference_root:
                ref = ref_jobs.get((c["accession"],job["method"]), {})
                if ref.get("status") == "completed":
                    reference = read_json(reference_root / "runs" / ref["case_id"] / job["method"] / "parsed.json")
            try:
                row = execute_job(c, job["method"], root, expected, output, validator, cubids, timeout, reference)
            except (Exception, KeyboardInterrupt) as exc:
                row = {**job, "status":"failed", "error":f"{type(exc).__name__}: {exc}"}
            index["jobs"][i] = row
            save()
            print(c["case_id"],job["method"],row["status"],row.get("result",{}),flush=True)
            if (output / "_single_working_copy").exists() or str(row.get("error","")).startswith("KeyboardInterrupt"):
                raise RuntimeError("Stopped with retained working copy or user interruption")
        for accession, data in expected.items():
            verify_tree(root / "datasets" / accession, data)
        index["base_unchanged"] = True
        index["status"] = "finished"
    except (Exception, KeyboardInterrupt) as exc:
        index["status"] = "failed"
        index["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        save()
    print(json.dumps(dict(status=index["status"], stage=stage, base_unchanged=index["base_unchanged"],
                          job_counts=dict(Counter(r["status"] for r in index["jobs"])),
                          jobs=index["jobs"],index=str(output/"execution_index.json")),indent=2))
    return int(index["status"]!="finished" or any(r["status"]=="failed" for r in index["jobs"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--materialized-root",type=Path,required=True)
    parser.add_argument("--output-root",type=Path,required=True)
    parser.add_argument("--stage",choices=["plan","reference","faults"],required=True)
    parser.add_argument("--plan",type=Path)
    parser.add_argument("--reference-root",type=Path)
    parser.add_argument("--validator")
    parser.add_argument("--cubids")
    parser.add_argument("--timeout-seconds",type=int,default=1800)
    args=parser.parse_args()
    root, output=args.materialized_root.resolve(),args.output_root.resolve()
    if root==output or root in output.parents or output in root.parents or output.exists():
        parser.error("Output must be new and separate from materialized root")
    if args.timeout_seconds<=0:
        parser.error("timeout must be positive")
    planned,expected=plan(root)
    if args.stage=="plan":
        output.mkdir(parents=True,exist_ok=False)
        write_json(output/"case_plan.json",planned)
        summary=[{**c,"mutation":{k:v for k,v in c["mutation"].items() if k!="after_bytes_b64"} if c["mutation"] else None}
                 for c in planned["cases"]]
        print(json.dumps(dict(cases=summary,plan=str(output/"case_plan.json")),indent=2))
        return 0
    if not args.plan or not args.validator or not args.cubids:
        parser.error("Reference/fault stages require frozen --plan and explicit tool executables")
    if not Path(args.validator).is_absolute() or not Path(args.cubids).is_absolute():
        parser.error("Use absolute paths from the pinned isolated Linux environment")
    if read_json(args.plan)!=planned:
        raise ValueError("Frozen plan does not match independent deterministic regeneration")
    return run_stage(root,output,planned,expected,args.stage,args.validator,args.cubids,
                     args.timeout_seconds,args.reference_root.resolve() if args.reference_root else None)


if __name__=="__main__":
    sys.exit(main())
