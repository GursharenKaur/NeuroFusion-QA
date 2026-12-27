"""Matched C4 evidence-withholding experiment on an independently reviewed cohort.

Requires two real reviewer decisions: endpoint assertions and original pair IDs.
Never generates or approves review records. Scores only the pre-reviewed cohort.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
import random

from neurofusion_qa.analytical_corruptions_v2 import permutation, reviewed_pairs, pair_reference
from neurofusion_qa.clean_controls_v2 import digest
from neurofusion_qa.manifest_v2 import load_manifest_bundle, load_schema
from neurofusion_qa.pairing_v2 import IdentityEvidence, load_identity_evidence, load_pairing_policy, audit_pairing_v2
from run_clean_controls_v2 import git_info
from run_enhanced_relational_baseline_v2 import verify_frozen_source

LEVELS = (0, 25, 50, 75, 100)
SEVERITIES = (.01, .05, .10, .20)
SEEDS = (503, 607, 701, 809, 907)


def read(path):
    return json.loads(path.read_bytes())


def validate_pair_review(review, pairs, evidence_path, assertion_review_path, pairing_path):
    required = {"review_version": "1.0", "evidence_sha256": digest(evidence_path),
                "assertion_review_sha256": digest(assertion_review_path),
                "pairing_manifest_sha256": digest(pairing_path)}
    if any(review.get(k) != v for k, v in required.items()):
        raise ValueError("Pair review does not bind original pairing, evidence and assertion review bytes")
    for key in ("reviewer", "review_date", "review_method"):
        if not isinstance(review.get(key), str) or not review[key].strip():
            raise ValueError(f"Missing pair review {key}")
    date.fromisoformat(review["review_date"])
    if any("synthetic" in review[key].lower() for key in ("reviewer", "review_method")):
        raise ValueError("Real pairing approvals cannot be synthetic")
    ids = review.get("approved_pair_ids")
    if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)):
        raise ValueError("Expected explicit unique approved original pair IDs")
    indexed = {p["pair_id"]: i for i, p in enumerate(pairs)}
    if len(indexed) != len(pairs) or not set(ids) <= set(indexed):
        raise ValueError("Unknown or ambiguous approved pair ID")
    return {indexed[k] for k in ids}


def expected_status(wrong, left_available, right_available):
    # For this controlled mutation ONLY, the original owner claim is unchanged,
    # the MRI endpoint is exchanged, and all task/structural constraints hold.
    # A reviewed wrong MRI owner contradicts the claim even if EEG is withheld.
    if wrong and right_available:
        return "confirmed_violation"
    if not wrong and left_available and right_available:
        return "valid_relationship"
    return "unverifiable"


def masked_evidence(evidence, ids):
    """Genuine withholding: remove assertions from the auditor's view, not from the source."""
    if not set(ids) <= evidence.approved_ids:
        raise ValueError("Mask contains unapproved assertion IDs")
    return IdentityEvidence({aid: row for aid, row in evidence.assertions.items()
                             if row["assertion_id"] in ids},
                            frozenset(ids), evidence.evidence_sha256, evidence.review_sha256)


def score(tables, policies, evidence, cohort, wrong_indices, available):
    masked = masked_evidence(evidence, available)
    findings = audit_pairing_v2(tables, policies, masked)
    observed = {f.row_indices[0]: f for f in findings if f.rule_id == "I3.cross_modal_pairing"}
    if len(observed) != len(tables["pairings"]):
        raise ValueError("Pair-level assessment must be complete and unique")
    rows = []
    for i in sorted(cohort):
        pair = tables["pairings"][i]
        a,b = (evidence.assertions[pair[k]]["assertion_id"] for k in
               ("left_acquisition_id", "right_acquisition_id"))
        left, right = a in available, b in available
        wrong = i in wrong_indices
        expected = expected_status(wrong, left, right)
        actual = observed[i].status.value
        rows.append(dict(row_index=i, pair_id=pair["pair_id"], controlled_incorrect=wrong,
                         left_available=left, right_available=right, expected=expected, observed=actual))
    counts = Counter(r["observed"] for r in rows)
    states = ("valid_relationship", "confirmed_violation", "unverifiable", "not_applicable")
    matrix = Counter((str(r["controlled_incorrect"]), str(r["left_available"]),
                      str(r["right_available"]), r["expected"], r["observed"]) for r in rows)
    n = len(rows)
    return dict(reviewed_cohort_rows=n, correct_statuses=sum(r["expected"] == r["observed"] for r in rows),
                observed_counts={s:counts[s] for s in states},
                applicable_decision_coverage=(counts["valid_relationship"] + counts["confirmed_violation"])
                    / (n - counts["not_applicable"]) if n != counts["not_applicable"] else None,
                all_pair_status_counts=dict(Counter(f.status.value for f in observed.values())),
                dataset_applicability_counts=dict(Counter(f.status.value for f in findings
                                                           if f.rule_id == "I3.dataset_applicability")),
                status_matrix=[dict(incorrect=k[0]=="True",left_available=k[1]=="True",right_available=k[2]=="True",
                                    expected=k[3], observed=k[4], count=v) for k,v in sorted(matrix.items())],
                pair_assessments=rows, full_i3_findings=[asdict(f) for f in findings])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("manifest-dir", "schema", "pairing-policy", "pairing-evidence",
              "assertion-review", "pair-review", "output-root"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--frozen-commit", required=True)
    a = p.parse_args()
    if a.frozen_commit != "35cd181b01c4ba536cc9df528d69a0a7d5ea55ee":
        raise ValueError("Use the original frozen auditor commit")
    commit, status = git_info()
    if not commit or status != "":
        raise ValueError("Run on a committed, clean revision branch")
    verify_frozen_source(a.frozen_commit)
    if a.manifest_dir.resolve() in (a.output_root.resolve(), *a.output_root.resolve().parents):
        raise ValueError("Output must be separate from the original manifest directory")
    inputs = [a.schema, a.pairing_policy, a.pairing_evidence, a.assertion_review, a.pair_review]
    schema = load_schema(a.schema)
    inputs += [a.manifest_dir/(name+".tsv") for name in schema["tables"]]
    hashes = {str(path.resolve()):digest(path) for path in inputs}
    tables = load_manifest_bundle(a.manifest_dir,schema)
    pair_reference(tables)  # validates scope, owners, task, direction and graph contract
    policy, _ = load_pairing_policy(a.pairing_policy)
    evidence = load_identity_evidence(a.pairing_evidence,a.assertion_review)
    review = read(a.assertion_review)
    if any("synthetic" in review[k].lower() for k in ("reviewer","review_method")):
        raise ValueError("Real corpus cannot use synthetic authority")
    eligible = reviewed_pairs(tables,read(a.pairing_evidence),review)
    cohort = validate_pair_review(read(a.pair_review),tables["pairings"],a.pairing_evidence,
                                  a.assertion_review,a.manifest_dir/"pairings.tsv")
    if not cohort <= eligible:
        raise ValueError("Every independently reviewed pair must have two approved endpoint assertions")
    a.output_root.mkdir(parents=True,exist_ok=False)
    ids = sorted({evidence.assertions[tables["pairings"][i][key]]["assertion_id"]
                  for i in cohort for key in ("left_acquisition_id","right_acquisition_id")})
    # Restrict approval availability to endpoints of the pre-reviewed cohort;
    # additional source assertions must not leak into the experimental mask.
    jobs = []
    signatures = set()
    index = dict(design="reviewed_C4_coverage_v2", input_hashes=hashes,
                 git_commit=commit, frozen_code_commit=a.frozen_commit,
                 reviewed_pair_indices=sorted(cohort), approved_cohort_assertion_ids=ids,
                 levels=list(LEVELS), severities=list(SEVERITIES), seeds=list(SEEDS), jobs=jobs)
    def save():
        path=a.output_root/"execution_index.json"
        tmp=path.with_suffix(".tmp")
        tmp.write_text(json.dumps(index,indent=2),encoding="utf-8")
        tmp.replace(path)
    save()
    for severity in SEVERITIES:
        for seed in SEEDS:
            job = dict(requested_severity=severity,seed=seed,status="scheduled")
            jobs.append(job)
            save()
            try:
                for offset in range(100):
                    case,meta=permutation(tables,[],severity,seed+1000003*offset,cohort)
                    if meta["mutation_signature"] not in signatures:
                        break
                else:
                    raise ValueError("No distinct feasible corruption found")
                signatures.add(meta["mutation_signature"])
                wrong={m["row_index"] for m in case.changes}
                job.update(meta=meta,effective_seed=seed+1000003*offset,conditions=[])
                # A nested independent assertion-level mask reused across clean and corrupt candidates.
                shuffled=list(ids)
                random.Random(seed+2000003).shuffle(shuffled)
                stem=f"sev{int(severity*100):02d}_seed{seed}"
                mutations=a.output_root/(stem+"_mutations.json")
                mutations.write_text(json.dumps(case.changes,indent=2),encoding="utf-8")
                job["mutation_sha256"]=digest(mutations)
                for level in LEVELS:
                    available=frozenset(shuffled[:len(shuffled)*level//100])
                    for condition,candidate,wrong_indices in (
                            ("original",tables,set()),("permuted",case.tables,wrong)):
                        result=score(candidate,policy,evidence,cohort,wrong_indices,available)
                        result.update(condition=condition,requested_availability_percent=level,
                                      supplied_assertion_ids=sorted(available),supplied_assertions=len(available),
                                      total_reviewed_cohort_assertions=len(ids))
                        artifact=a.output_root/(f"{stem}_{level}_{condition}.json")
                        artifact.write_text(json.dumps(result,indent=2),encoding="utf-8")
                        job["conditions"].append(dict(condition=condition,level=level,
                            report=artifact.name,sha256=digest(artifact),
                            observed_counts=result["observed_counts"],correct_statuses=result["correct_statuses"],
                            reviewed_cohort_rows=result["reviewed_cohort_rows"],
                            decision_coverage=result["applicable_decision_coverage"]))
                if any(digest(Path(path))!=sha for path,sha in hashes.items()):
                    raise ValueError("Input changed during evaluation")
                job["status"]="completed"
            except Exception as exc:
                job.update(status="failed",reason=f"{type(exc).__name__}: {exc}")
            save()
    summaries = []
    for level in LEVELS:
        for condition in ("original","permuted"):
            completed = [c for j in jobs if j["status"]=="completed"
                         for c in j["conditions"] if c["level"]==level and c["condition"]==condition]
            n = sum(c["reviewed_cohort_rows"] for c in completed)
            totals = sum((Counter(c["observed_counts"]) for c in completed),Counter())
            denominator = n - totals["not_applicable"]
            summaries.append(dict(condition=condition,level=level,scheduled=len(jobs),
                completed=len(completed),pair_assessment_occurrences=n,
                observed_counts=dict(totals),correct_statuses=sum(c["correct_statuses"] for c in completed),
                applicable_decision_coverage=(totals["valid_relationship"]+totals["confirmed_violation"])
                / denominator if denominator else None))
    index["summaries"]=summaries
    index["interpretation"]="Repeated masks/corruptions are paired assessments, not independent participants; only independently approved original pair cohort is scored."
    save()
    return int(any(j["status"]!="completed" for j in jobs))


if __name__=="__main__":
    raise SystemExit(main())
