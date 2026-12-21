"""E3 C4-C6 controlled perturbations. No audit detector imports."""
from __future__ import annotations

import json
import math
import random
from collections import Counter, defaultdict
from copy import deepcopy

from .clean_controls_v2 import stable, encode
from .real_corruptions_v2 import SCOPE, digest_text

ANALYSIS={"ds004796":"pearl_subject_cv_fixture","ds004504":"alzheimer_subject_cv_fixture"}
IDS={"pairings":"pair_id","splits":"membership_id","metric_population":"membership_id",
     "metric_summary":"metric_id","prediction_membership":"prediction_id"}
EMPTY={"","unknown","unavailable","unverified","not_verified","not_retrieved","not_available","n/a","null","none"}
FAMILIES=["I1","I2","I3","I4","I5","I6"]


def present(v):
    return isinstance(v,str) and v.strip().lower() not in EMPTY


def count_for(n,s,minimum=1):
    if not n:
        raise ValueError("No eligible units")
    return max(minimum,math.ceil(n*s))


class Case:
    def __init__(self,tables,predictions):
        self.tables=deepcopy(tables)
        self.tables["prediction_membership"]=deepcopy(predictions)
        self.changes=[]
        self.expected=[]
        self.target_ids=[]
        self.pair_statuses=[]

    def edit(self,table,index,**changes):
        row=self.tables[table][index]
        before=deepcopy(row)
        row.update(changes)
        self.changes.append(dict(table=table,row_index=index,operation="modify",before=before,after=deepcopy(row)))

    def append(self,table,index,**changes):
        row=deepcopy(self.tables[table][index])
        row.update(changes)
        new=len(self.tables[table])
        self.tables[table].append(row)
        self.changes.append(dict(table=table,row_index=new,source_row_index=index,operation="insert",
                                 before=None,after=deepcopy(row)))
        return new

    def finding(self,rule,table,indices,context=None,status="confirmed_violation"):
        idx=sorted(set(indices))
        self.expected.append(dict(invariant=rule.split(".")[0],rule_id=rule,status=status,table=table,
                                  record_ids=[self.tables[table][i][IDS[table]] for i in idx],
                                  row_indices=idx,evidence=context or {}))

    def result(self,variant,n,k,severity_kind="affected_units"):
        # Signatures describe the actual changes, not the seed or run ID.
        signature=digest_text(sorted(encode({key:val for key,val in ch.items()
            if not (key=="row_index" and ch["operation"]=="insert")})
            for ch in self.changes))
        return self,dict(variant=variant,eligible_count=n,actual_affected_count=k,
                         actual_severity=k/n,severity_kind=severity_kind,
                         actual_mutated_rows=len(self.changes),mutation_signature=signature,
                         target_ids=self.target_ids)


def pair_reference(tables):
    """Restricted same-task/direction one-to-many graph, unique MRI endpoint."""
    acq={a["acquisition_id"]:a for a in tables["acquisitions"]}
    pairs=tables["pairings"]
    if not pairs or len({p["right_acquisition_id"] for p in pairs})!=len(pairs):
        raise ValueError("Need unique right acquisitions in reference pairings")
    blocks=defaultdict(list)
    for i,row in enumerate(pairs):
        left,right=(acq[row[k]] for k in ("left_acquisition_id","right_acquisition_id"))
        if (row["dataset_namespace"],row["dataset_version"])!=SCOPE["ds004796"]:
            raise ValueError("Only PEARL-Neuro is applicable to pairing permutation")
        if (left["participant_record_key"]!=row["participant_record_key"] or
            right["participant_record_key"]!=row["participant_record_key"] or
            left["task"]!=right["task"] or left["task"]!=row["task"] or
            right["direction"]!=row["mri_direction"] or
            (left["modality"],right["modality"])!=("EEG","MRI") or
            row["expected_cardinality"]!="one_to_many"):
            raise ValueError("Reference ownership/task/direction/cardinality inconsistent")
        blocks[(row["task"],row["mri_direction"])].append(i)
    for key,idx in blocks.items():
        if len({pairs[i]["participant_record_key"] for i in idx})!=len(idx):
            raise ValueError(f"Pairing block contains multiple right records for one owner: {key}")
    return acq,blocks


def reviewed_pairs(tables,evidence,review):
    """Only externally approved, matching original owner/path assertions."""
    if not review:
        return set()
    approved=set(review["approved_assertion_ids"])
    assertions={r["acquisition_id"]:r for r in evidence["assertions"] if r["assertion_id"] in approved}
    acq={r["acquisition_id"]:r for r in tables["acquisitions"]}
    fields=("dataset_namespace","dataset_version","participant_id","participant_record_key",
            "source_path","modality","task","session_id","direction")
    for aid,assertion in assertions.items():
        if aid not in acq or any(acq[aid].get(f,"")!=assertion[f] for f in fields):
            raise ValueError("Approved assertion does not match unmodified acquisition binding")
    return {i for i,p in enumerate(tables["pairings"]) if
            p["left_acquisition_id"] in assertions and p["right_acquisition_id"] in assertions}


def permutation(tables,predictions,severity,seed,eligible=None):
    """Cycle MRI endpoints within task/direction blocks, never changing degrees."""
    _,blocks=pair_reference(tables)
    if eligible is not None:
        blocks={b:[i for i in idx if i in eligible] for b,idx in blocks.items()}
    blocks={b:idx for b,idx in blocks.items() if len(idx)>=2}
    n=sum(map(len,blocks.values()))
    k=count_for(n,severity,2)
    rng=random.Random(seed)
    keys=sorted(blocks); rng.shuffle(keys)
    # Find integer allocation with no singleton block; deterministic randomized order.
    def allocate(pos,left):
        if pos==len(keys):
            return [] if left==0 else None
        cap=min(len(blocks[keys[pos]]),left)
        sizes=[0]+list(range(2,cap+1))
        rng.shuffle(sizes)
        for size in sizes:
            if sum(len(blocks[x]) for x in keys[pos+1:])<left-size:
                continue
            tail=allocate(pos+1,left-size)
            if tail is not None:
                return [size]+tail
        return None
    sizes=allocate(0,k)
    if sizes is None:
        raise ValueError("Requested distinct permutation size infeasible")
    case=Case(tables,predictions)
    pairs=tables["pairings"]
    for block,size in zip(keys,sizes):
        if not size:
            continue
        selected=rng.sample(blocks[block],size)
        for i,j in zip(selected,selected[1:]+selected[:1]):
            case.edit("pairings",i,right_acquisition_id=pairs[j]["right_acquisition_id"])
            case.target_ids.append(pairs[i]["pair_id"])
    if Counter(p["right_acquisition_id"] for p in case.tables["pairings"])!=Counter(p["right_acquisition_id"] for p in pairs):
        raise AssertionError("Permutation changed right endpoint degrees")
    return case.result("cardinality_preserving_permutation",n,k)


def pairing_truth(case,condition,evidence=None,review=None):
    """Explicit expected I3 statuses on the entire pair population."""
    case=deepcopy(case)
    selected=set(case.target_ids)
    approved=set(review["approved_assertion_ids"]) if condition=="reviewed" and review else set()
    by_aid={a["acquisition_id"]:a for a in (evidence or {}).get("assertions",[])
            if a["assertion_id"] in approved}
    if condition not in ("reviewed","withheld"):
        raise ValueError("Unknown pairing condition")
    for i,row in enumerate(case.tables["pairings"]):
        left,right=(by_aid.get(row[k]) for k in ("left_acquisition_id","right_acquisition_id"))
        if row["pair_id"] in selected and condition=="reviewed":
            if not left or not right:
                raise ValueError("Reviewed condition requires both approved endpoints for every mutation")
            status="confirmed_violation"
        elif left and right:
            status="valid_relationship"
        else:
            status="unverifiable"
        case.pair_statuses.append(dict(row_index=i,record_id=row["pair_id"],status=status,targeted=row["pair_id"] in selected))
        if status!="valid_relationship":
            case.finding("I3.cross_modal_pairing","pairings",[i],status=status)
    return case


def split_mutation(tables,predictions,dataset,severity,seed,variant,split_policy,lineage_policy):
    """Copy held-out memberships into incompatible training split, keeping test rows."""
    analysis=ANALYSIS[dataset]
    policy=next(p for p in split_policy["analyses"] if p["analysis_id"]==analysis)
    if (policy["context_rule"]!="per_fold" or policy["verified_content_independence"] or
        not all(policy[k] for k in ("subject_independence","source_independence","derivative_independence")) or
        not any(set(pair)=={"train","test"} for pair in policy["incompatible_splits"]) or
        len(policy["split_roles"]["train"])!=1 or tables["participant_equivalence"]):
        raise ValueError("Unsupported split policy or equivalence evidence for this mutation contract")
    rows=tables["splits"]
    if any(present(d["declared_parent_ids"]) and json.loads(d["declared_parent_ids"]) or
           present(d["parent_source_ids"]) and json.loads(d["parent_source_ids"]) for d in tables["derivatives"]):
        raise ValueError("This real-fixture contract requires unavailable declared derivative ancestry")
    by_owner=defaultdict(list)
    for i,r in enumerate(rows):
        if r["analysis_id"]==analysis:
            by_owner[(r["fold"],r["participant_record_key"])].append(i)
    if any(len({rows[i]["split"] for i in idx})!=1 for idx in by_owner.values()):
        raise ValueError("Reference already contains incompatible subject memberships")
    filt={"participant_copy":lambda r:not r["acquisition_id"] and not r["derivative_id"],
          "acquisition_copy":lambda r:bool(r["acquisition_id"]) and not r["derivative_id"],
          "derivative_copy":lambda r:bool(r["derivative_id"]) and not r["acquisition_id"]}
    if variant=="derivative_or_acquisition":
        variant="derivative_copy" if dataset=="ds004504" else "acquisition_copy"
    idx=[i for i,r in enumerate(rows) if r["analysis_id"]==analysis and r["split"]=="test" and filt[variant](r)]
    n=len(idx); k=count_for(n,severity)
    selected=random.Random(seed).sample(idx,k)
    case=Case(tables,predictions)
    acq={r["acquisition_id"]:r for r in tables["acquisitions"]}
    deriv={r["derivative_id"]:r for r in tables["derivatives"]}
    files={r["file_ref_id"]:r for r in tables["file_references"]}
    signal_refs=defaultdict(set)
    for edge in tables["acquisition_files"]:
        a,fr=edge["acquisition_id"],edge["file_ref_id"]
        if files[fr]["file_path"].lower().endswith(tuple(lineage_policy["signal_file_extensions"][acq[a]["modality"]])):
            signal_refs[a].add(fr)
    copied=defaultdict(list)
    for i in sorted(selected):
        row=rows[i]
        j=case.append("splits",i,membership_id=stable("E3.C5.copy",row["membership_id"],"train"),
                      split="train",analysis_role=policy["split_roles"]["train"][0],
                      evidence_origin="generated_corruption_fixture")
        case.target_ids.append(row["membership_id"])
        context={"analysis_id":analysis,"context":row["fold"]}
        copied[(row["fold"],row["participant_record_key"])].append(j)
        if variant=="acquisition_copy":
            aid=row["acquisition_id"]
            peers=[q for q in by_owner[(row["fold"],row["participant_record_key"])] if rows[q]["acquisition_id"]==aid]
            if peers!=[i] or not signal_refs[aid] or any(signal_refs[aid]&refs for a,refs in signal_refs.items() if a!=aid):
                raise ValueError("Source contract requires a unique source membership and exclusive signal references")
            case.finding("I5.source_overlap","splits",[i,j],{**context,"protected_identity":aid})
            for fr in sorted(signal_refs[aid]):
                case.finding("I5.source_signal_reference_overlap","splits",[i,j],{**context,"protected_identity":fr})
        elif variant=="derivative_copy":
            did=row["derivative_id"]
            d=deriv[did]
            if present(d["processing_configuration"]) or not present(d["derivative_path"]):
                raise ValueError("Expected missing legacy configuration with whole-file selector")
            if sum((r["dataset_namespace"],r["dataset_version"],r["derivative_path"])==
                   (d["dataset_namespace"],d["dataset_version"],d["derivative_path"]) for r in deriv.values())!=1:
                raise ValueError("Derivative output path is not unique")
            case.finding("I5.derivative_overlap","splits",[i,j],{**context,"protected_identity":did})
            token=[d["dataset_namespace"],d["dataset_version"],d["derivative_path"],'{"kind":"whole_file"}']
            case.finding("I5.logical_derivative_output_overlap","splits",[i,j],{**context,"protected_identity":token})
    for (fold,owner),indices in copied.items():
        case.finding("I5.participant_overlap","splits",by_owner[(fold,owner)]+indices,
                     {"analysis_id":analysis,"context":fold,"protected_identity":owner})
    return case.result(variant,n,k)


def metric_mutation(tables,predictions,dataset,severity,seed,variant,metric_policy):
    """Perturb declared population/summary or prediction membership, reference unchanged."""
    policy=[p for p in metric_policy["populations"] if p["analysis_id"]==ANALYSIS[dataset]]
    if not policy or any(len(p["metrics"])!=1 for p in policy):
        raise ValueError("Expected one metric per fixture population")
    rng=random.Random(seed)
    p=rng.choice(policy)
    if variant=="window_count_as_participants":
        p=next(v for v in policy if v["aggregation_level"]=="participant")
    pid,mid=p["population_id"],p["metrics"][0]["metric_id"]
    case=Case(tables,predictions)
    pops=case.tables["metric_population"]
    pr=case.tables["prediction_membership"]
    summaries=case.tables["metric_summary"]
    pop_idx=[i for i,r in enumerate(pops) if r["analysis_id"]==p["analysis_id"] and
             r["aggregation_level"]==p["aggregation_level"] and r["inclusion_status"]=="included"]
    pred_idx=[i for i,r in enumerate(pr) if r["metric_id"]==mid]
    matches=[i for i,r in enumerate(summaries) if r["metric_id"]==mid]
    if len(matches)!=1:
        raise ValueError("Reference summary must be unique")
    si=matches[0]
    n=len(pop_idx); k=count_for(n,severity or 0.01)
    if (n!=len(pred_idx) or n!=int(summaries[si]["reported_denominator"]) or
        len({pops[i]["sample_id"] for i in pop_idx})!=n or
        {pops[i]["sample_id"] for i in pop_idx}!={pr[i]["sample_id"] for i in pred_idx}):
        raise ValueError("Reference included memberships do not reconcile")
    kind="affected_units"
    if variant in ("count_offset","window_count_as_participants"):
        wrong=n+(k if rng.randrange(2) else -k)
        if variant=="window_count_as_participants":
            wrong=sum(r["analysis_id"]==p["analysis_id"] and r["aggregation_level"]=="window" and
                      r["inclusion_status"]=="included" for r in pops)
        if wrong==n:
            raise ValueError("Alternative count equals participant denominator")
        k=abs(wrong-n); kind="absolute_denominator_error_fraction"
        case.edit("metric_summary",si,reported_denominator=str(wrong))
        case.target_ids=[mid]
    elif variant in ("duplicate_population","flip_inclusion"):
        hit=[]; affected_samples=set()
        for i in sorted(rng.sample(pop_idx,k)):
            case.target_ids.append(pops[i]["membership_id"])
            affected_samples.add(pops[i]["sample_id"])
            if variant=="duplicate_population":
                hit.extend((i,case.append("metric_population",i)))
            else:
                case.edit("metric_population",i,inclusion_status="excluded")
                hit.append(i)
        case.finding("I6.population_traceability","metric_population",hit,{"population_id":pid})
        if variant=="flip_inclusion":
            case.finding("I6.prediction_traceability","prediction_membership",
                         [i for i in pred_idx if pr[i]["sample_id"] in affected_samples],
                         {"population_id":pid,"metric_id":mid})
    elif variant=="duplicate_prediction":
        hit=[]
        for i in sorted(rng.sample(pred_idx,k)):
            case.target_ids.append(pr[i]["prediction_id"])
            hit.extend((i,case.append("prediction_membership",i)))
        case.finding("I6.prediction_traceability","prediction_membership",hit,{"population_id":pid,"metric_id":mid})
    else:
        raise ValueError("Unsupported metric corruption")
    case.finding("I6.denominator_traceability","metric_summary",[si],{"population_id":pid,"metric_id":mid})
    return case.result(variant,n,k,kind)


def design(protocol,mode):
    if mode=="development":
        jobs=[("ds004796","C4",0.03,151,"permutation"),("ds004796","C4",0.07,157,"permutation")]
        for i,d in enumerate(SCOPE):
            variants=[("C5","participant_copy"),("C5","acquisition_copy")]
            if d=="ds004504":variants.append(("C5","derivative_copy"))
            variants += [("C6",v) for v in ("count_offset","duplicate_population","flip_inclusion",
                                             "duplicate_prediction","window_count_as_participants")]
            jobs += [(d,c,None if v=="window_count_as_participants" else 0.03,163+30*i+3*j,v)
                     for j,(c,v) in enumerate(variants)]
        return jobs
    if mode!="formal":
        raise ValueError("Unknown mode")
    e3=protocol["E3"]; seeds=e3["seeds"]
    if len(seeds)!=5:raise ValueError("Expected five formal seeds")
    result=[]
    for d in SCOPE:
        for c in (("C4","C5","C6") if d=="ds004796" else ("C5","C6")):
            variants={"C4":["permutation"]*5,"C5":["participant_copy","acquisition_copy","derivative_or_acquisition",
                      "participant_copy","acquisition_copy"],"C6":["count_offset","duplicate_population",
                      "flip_inclusion","duplicate_prediction","count_offset"]}[c]
            result.extend((d,c,s,seed,v) for s in e3["requested_severities"] for seed,v in zip(seeds,variants))
    return result
