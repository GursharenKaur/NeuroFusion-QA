"""Prepare and validate HUMAN decisions on original PEARL-Neuro record pairings.

No review or approval is generated from label equality, candidate pairs, or audit output.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import date
import hashlib
import io
import json
from pathlib import Path

from neurofusion_qa.analytical_corruptions_v2 import pair_reference, reviewed_pairs
from neurofusion_qa.clean_controls_v2 import digest, write_json, write_tsv
from neurofusion_qa.manifest_v2 import load_schema, load_manifest_bundle
from neurofusion_qa.pairing_v2 import load_identity_evidence
try:
    from scripts.build_pairing_evidence_v2 import extract_snapshot, git
    from scripts.run_metric_reference_ablation_v2 import FREEZE, check_plan, source_guard, read
    from scripts.run_clean_controls_v2 import git_info, verify_hashes
    from scripts.run_reviewed_pairing_coverage_v2 import validate_pair_review
except ModuleNotFoundError:
    from build_pairing_evidence_v2 import extract_snapshot, git
    from run_metric_reference_ablation_v2 import FREEZE, check_plan, source_guard, read
    from run_clean_controls_v2 import git_info, verify_hashes
    from run_reviewed_pairing_coverage_v2 import validate_pair_review

SEED = "RCIS-A1-review-cohort-20261227"
PER_BLOCK = 12
FROZEN_PAIRS = 412
DECISIONS = {"approve", "reject", "unverifiable"}
REVIEW_FIELDS = ("left_decision", "left_source_reference", "right_decision", "right_source_reference",
                 "pair_decision", "pair_source_reference", "review_notes")
IMMUTABLE_FIELDS = ("pair_id", "task", "mri_direction", "pair_claimed_participant", "dataset_version",
    "source_revision", "left_assertion_id", "left_acquisition_id", "left_source_path", "left_source_participant",
    "left_session", "right_assertion_id", "right_acquisition_id", "right_source_path", "right_source_participant",
    "right_session", "dataset_doi", "description_doi")
COLUMNS = [*IMMUTABLE_FIELDS, *REVIEW_FIELDS]


def select(tables, rows):
    """Fixed sample of up to 12 original pairs per task/direction block; no audit input."""
    _, blocks = pair_reference(tables)
    out = []
    for (task, direction), indices in sorted(blocks.items()):
        chosen = sorted(indices, key=lambda i: (hashlib.sha256(
            (SEED + "|" + tables["pairings"][i]["pair_id"]).encode()).hexdigest(),
            tables["pairings"][i]["pair_id"]))[:PER_BLOCK]
        for i in chosen:
            p = tables["pairings"][i]
            a, b = (rows[p[k]] for k in ("left_acquisition_id", "right_acquisition_id"))
            row = dict(pair_id=p["pair_id"], task=task, mri_direction=direction,
                       pair_claimed_participant=p["participant_id"], dataset_version=p["dataset_version"],
                       source_revision=a["source_revision"], left_assertion_id=a["assertion_id"],
                       left_acquisition_id=a["acquisition_id"], left_source_path=a["source_path"],
                       left_source_participant=a["participant_id"], left_session=a["session_id"],
                       right_assertion_id=b["assertion_id"], right_acquisition_id=b["acquisition_id"],
                       right_source_path=b["source_path"], right_source_participant=b["participant_id"],
                       right_session=b["session_id"], dataset_doi=a["evidence_source"],
                       description_doi="https://doi.org/10.1038/s41597-024-03106-5")
            row.update({k:"" for k in REVIEW_FIELDS})
            out.append(row)
    return out, {f"{task}|{direction}": len(indices) for (task,direction),indices in sorted(blocks.items())}


def read_sheet(path):
    with Path(path).open(encoding="utf-8-sig",newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != COLUMNS:
            raise ValueError("Worksheet columns changed; preserve all headers and TSV format")
        rows = list(reader)
    if any(None in row or any(v is None for v in row.values()) for row in rows):
        raise ValueError("Malformed worksheet row")
    if not rows or len({r["pair_id"] for r in rows}) != len(rows):
        raise ValueError("Worksheet has missing or duplicate pair IDs")
    return rows


def validate_decisions(template, reviewed):
    """Convert only explicit recorded decisions, with no machine-inferred approvals."""
    original = {r["pair_id"]:r for r in template}
    if len(original)!=len(template) or len({r["pair_id"] for r in reviewed})!=len(reviewed):
        raise ValueError("Duplicate worksheet pair IDs")
    if {r["pair_id"] for r in reviewed} != set(original):
        raise ValueError("Every sampled pair must be recorded, including rejected/unverifiable rows")
    endpoint_decisions = {}
    approved_pairs, outcomes = [], Counter()
    for r in reviewed:
        pid = r["pair_id"]
        if any(r[k]!=original[pid][k] for k in IMMUTABLE_FIELDS):
            raise ValueError("Immutable original-record worksheet fields changed: "+pid)
        for key in ("left","right","pair"):
            if r[key+"_decision"] not in DECISIONS:
                raise ValueError("Missing/invalid explicit reviewer decision: "+pid+" "+key)
            if not r[key+"_source_reference"].strip():
                raise ValueError("Missing reviewer source reference: "+pid+" "+key)
        if not r["review_notes"].strip():
            raise ValueError("Reviewer must record a rationale for each original pair: "+pid)
        for side in ("left","right"):
            sid = r[side+"_assertion_id"]; decision = r[side+"_decision"]
            if sid in endpoint_decisions and endpoint_decisions[sid]!=decision:
                raise ValueError("Inconsistent reviewer decisions for a shared assertion: "+sid)
            endpoint_decisions[sid] = decision
        outcome = r["pair_decision"]; outcomes[outcome] += 1
        if outcome=="approve":
            if r["left_decision"]!="approve" or r["right_decision"]!="approve":
                raise ValueError("Pair approval requires TWO explicit endpoint approvals: "+pid)
            approved_pairs.append(pid)
    return sorted(s for s,d in endpoint_decisions.items() if d=="approve"), sorted(approved_pairs), dict(outcomes), endpoint_decisions


def prepare(bundle, old_index, dataset_repo, out):
    commit,status=git_info()
    source_guard(commit,status,FREEZE)
    bundle,old_index,dataset_repo,out=map(lambda p:p.resolve(),(bundle,old_index,dataset_repo,out))
    if any(root==out or root in out.parents for root in (bundle,old_index.parent,dataset_repo)):
        raise ValueError("Output directory must not be inside original artifacts or dataset")
    plan,_,index_meta=check_plan("E3B",bundle,old_index,"formal")
    verify_hashes(bundle,plan["immutable_hashes"])
    pristine,config=bundle/"pristine",bundle/"config"
    tables=load_manifest_bundle(pristine,load_schema(config/"schema.json"))
    if len(tables["pairings"])!=FROZEN_PAIRS:
        raise ValueError("Expected the original 412 PEARL-Neuro candidate pairs")
    ev=config/"pairing_evidence.json"; candidate=load_identity_evidence(ev)
    spec=json.loads(Path("config/pairing_evidence_sources_v2.json").read_bytes())["datasets"]
    if len(spec)!=1 or spec[0]["dataset_accession"]!="ds004796": raise ValueError("Unexpected pinned source specification")
    spec=spec[0]
    # Independently re-extract the candidate assertion bytes from Git objects,
    # not from candidate manifests or audit outputs. This is NOT review.
    fresh=extract_snapshot(dataset_repo,spec)
    fresh_by={r["acquisition_id"]:r for r in fresh}
    if fresh_by!=candidate.assertions:
        raise ValueError("Saved original evidence differs from the pinned dataset re-extraction")
    rows,population=select(tables,fresh_by)
    source_metadata=json.loads(git(dataset_repo,"show",f"{spec['git_commit']}:dataset_description.json"))
    participants=list(csv.DictReader(io.StringIO(git(dataset_repo,"show",f"{spec['git_commit']}:participants.tsv").lstrip("\ufeff")),delimiter="\t"))
    source_labels=sorted({r["participant_id"] for r in participants})
    verify_hashes(bundle,plan["immutable_hashes"])
    if digest(bundle/"generation_index.json")!=index_meta["generation_index_sha256"] or digest(old_index)!=index_meta["original_jobs_index_sha256"]:
        raise ValueError("Original indexes changed")
    out.mkdir(parents=True,exist_ok=False)
    write_tsv(out/"review_template.tsv",COLUMNS,rows)
    write_tsv(out/"source_participant_labels.tsv",["participant_id"],[{"participant_id":p} for p in source_labels])
    # Public metadata, no images/signals or demographic attributes required.
    write_json(out/"source_dataset_description.json",source_metadata)
    anchor_fields=["acquisition_id","assertion_id","participant_id","source_path","modality","task","session_id","direction"]
    write_tsv(out/"source_anchor_inventory.tsv",anchor_fields,
              [{k:r[k] for k in anchor_fields} for r in sorted(fresh,key=lambda r:r["acquisition_id"])])
    (out/"REVIEW_INSTRUCTIONS.md").write_text("""# Independent review of original PEARL-Neuro records

This packet is a deterministic sample of original, uncorrupted EEG–MRI
candidate relationships. It is not a ground-truth approval file.

Use the exact OpenNeuro version 1.1.0 and revision in the packet manifest.
Inspect original source acquisition records/path hierarchy and participant
metadata, and the dataset acquisition protocol (description DOI in the
worksheet). The exported source inventories are aids, not an independent
endorsement of the candidate relationship. Inspect original documentation
and relevant acquisition metadata independently. If evidence is insufficient
or contradictory, mark that outcome; do not infer biological identity or
simultaneous acquisition from matching labels.

Copy review_template.tsv to a new completed-review TSV; do not edit the
original. For EACH sampled pair, fill the seven blank reviewer columns:

* left_decision, right_decision: approve, reject, or unverifiable for the
  endpoint's dataset-record correspondence against independently inspected
  source evidence. The same assertion must receive a consistent decision
  wherever repeated.
* left_source_reference, right_source_reference: exact source file/record,
  version, relevant metadata or documentation reference used; state the
  attempted source and why it was insufficient if unverifiable.
* pair_decision: approve only if both endpoints are approved and the original
  relationship is supported under the dataset's participant/task/session
  protocol. Otherwise reject or mark unverifiable as warranted.
* pair_source_reference: source supporting (or failing to support) the
  original relationship, including protocol details as applicable.
* review_notes: rationale, conflicts, ambiguities, or limits for the decision.

Keep every sampled row and unchanged original columns; save as tab-separated
UTF-8. Record your real reviewer identifier, date and actual review method
alongside the worksheet. Do not approve any record solely on instruction
from the software or because its labels match. Do not look at injected
corruptions/audit results during this review.
""",encoding="utf-8")
    assets={p.name:digest(p) for p in out.iterdir()}
    info=dict(packet_version="1.0", status="awaiting_independent_human_review", git_commit=commit,
              frozen_commit=FREEZE, bundle=str(bundle), original_index=str(old_index), input_indexes=index_meta,
              immutable_input_hashes=plan["immutable_hashes"], dataset_repo=str(dataset_repo), dataset_snapshot=spec,
              selection_seed=SEED, per_task_direction=PER_BLOCK, original_pair_rows=len(tables["pairings"]),
              selected_pair_rows=len(rows), population_by_stratum=population,
              sample_by_stratum=dict(Counter(r["task"]+"|"+r["mri_direction"] for r in rows)),
              packet_asset_hashes=assets)
    write_json(out/"packet_manifest.json",info)
    print(json.dumps({k:info[k] for k in ("status","original_pair_rows","selected_pair_rows","population_by_stratum","sample_by_stratum")},indent=2))
    return 0


def finalize(packet, decisions, out, reviewer, review_date, method):
    commit,status=git_info()
    source_guard(commit,status,FREEZE)
    packet,decisions,out=map(lambda p:p.resolve(),(packet,decisions,out))
    if out==packet or packet in out.parents:
        raise ValueError("Keep review outputs separate from the immutable review packet")
    if not reviewer.strip() or not method.strip() or "synthetic" in (reviewer+" "+method).lower():
        raise ValueError("An actual independent human reviewer and method are required")
    date.fromisoformat(review_date)
    info=read(packet/"packet_manifest.json")
    if info["packet_version"]!="1.0" or info["status"]!="awaiting_independent_human_review" or info["frozen_commit"]!=FREEZE:
        raise ValueError("Invalid review packet")
    verify_hashes(packet,info["packet_asset_hashes"])
    bundle=Path(info["bundle"]); config=bundle/"config"; pristine=bundle/"pristine"
    if bundle==out or bundle in out.parents: raise ValueError("Review output must be outside the original generation bundle")
    verify_hashes(bundle,info["immutable_input_hashes"])
    for key in ("generation_index","original_jobs_index"):
        if digest(Path(info["input_indexes"][key+"_path"]))!=info["input_indexes"][key+"_sha256"]:
            raise ValueError("Original index changed after review packet creation")
    template=read_sheet(packet/"review_template.tsv")
    ev=config/"pairing_evidence.json"
    tables=load_manifest_bundle(pristine,load_schema(config/"schema.json"))
    regenerated,_=select(tables,load_identity_evidence(ev).assertions)
    if template!=regenerated or len(tables["pairings"])!=FROZEN_PAIRS:
        raise ValueError("Review template differs from the predeclared sample of the original manifest")
    reviewed=read_sheet(decisions)
    assertions,pairs,outcomes,endpoint_outcomes=validate_decisions(template,reviewed)
    # Finalize reviewed decisions even if nothing is approved; never silently
    # remove rejected/uncertain rows or substitute other candidates.
    out.mkdir(parents=True,exist_ok=False)
    payload=decisions.read_bytes()
    (out/"completed_human_review.tsv").write_bytes(payload)
    ar=dict(review_version="1.0",reviewer=reviewer,review_date=review_date,review_method=method,
            evidence_sha256=digest(ev),approved_assertion_ids=assertions)
    write_json(out/"assertion_review.json",ar)
    pr=dict(review_version="1.0",reviewer=reviewer,review_date=review_date,review_method=method,
            evidence_sha256=digest(ev),assertion_review_sha256=digest(out/"assertion_review.json"),
            pairing_manifest_sha256=digest(pristine/"pairings.tsv"),approved_pair_ids=pairs)
    write_json(out/"pair_review.json",pr)
    eligible=reviewed_pairs(tables,read(ev),ar)
    if pairs and not validate_pair_review(pr,tables["pairings"],ev,out/"assertion_review.json",pristine/"pairings.tsv")<=eligible:
        raise ValueError("Human approvals do not match original record binding")
    approved_rows=[r for r in reviewed if r["pair_decision"]=="approve"]
    blocks=Counter(r["task"]+"|"+r["mri_direction"] for r in approved_rows)
    result=dict(status="ready_for_reviewed_cohort_evaluation" if pairs and any(n>=2 for n in blocks.values()) else "insufficient_approved_pairs",
        sample_rows=len(reviewed),pair_decisions=outcomes,unique_assertion_decisions=dict(Counter(endpoint_outcomes.values())),
        approved_pairs=len(pairs),approved_assertions=len(assertions),approved_pairs_by_stratum=dict(blocks),
        reviewed_sheet_sha256=digest(out/"completed_human_review.tsv"),packet_manifest_sha256=digest(packet/"packet_manifest.json"),
        assertion_review_sha256=digest(out/"assertion_review.json"),pair_review_sha256=digest(out/"pair_review.json"),
        qualification="Reviewer-supplied dataset-record correspondence, not biological identity or automatic approval.")
    write_json(out/"review_summary.json",result)
    print(json.dumps(result,indent=2))
    return int(result["status"]!="ready_for_reviewed_cohort_evaluation")


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest="command",required=True)
    a=sub.add_parser("prepare")
    for key in ("bundle","original-index","dataset-repo","output-dir"): a.add_argument("--"+key,type=Path,required=True)
    b=sub.add_parser("finalize")
    for key in ("packet-dir","decisions","output-dir"): b.add_argument("--"+key,type=Path,required=True)
    for key in ("reviewer","review-date","review-method"): b.add_argument("--"+key,required=True)
    a=p.parse_args()
    if a.command=="prepare": return prepare(a.bundle,a.original_index,a.dataset_repo,a.output_dir)
    return finalize(a.packet_dir,a.decisions,a.output_dir,a.reviewer,a.review_date,a.review_method)


if __name__=="__main__":
    raise SystemExit(main())
