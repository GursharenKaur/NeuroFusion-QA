"""E3 inventory-level controlled mutations and independent positive expectations.

No auditor imports. Expected labels follow mutation-specific contracts and
original row/relationship identities, never an audit report.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from copy import deepcopy

from .clean_controls_v2 import encode

SCOPE = {"ds004796": ("openneuro:ds004796", "1.1.0"),
         "ds004504": ("openneuro:ds004504", "1.0.9")}
FAMILIES = ("C1", "C2", "C3")
C3_VARIANTS = ("duplicate_acquisition", "duplicate_anchor_edge",
               "misassigned_anchor_reference", "duplicate_acquisition",
               "duplicate_derivative_or_anchor")
ID_FIELD = {"participants":"version_record_key", "acquisitions":"acquisition_id",
            "derivatives":"derivative_id", "file_references":"file_ref_id"}


def scope(row):
    return row["dataset_namespace"], row["dataset_version"]


def numeric_label(row):
    # The pinned real datasets use numeric BIDS labels. Restrict the oracle
    # to that documented population rather than reproduce a general canonicalizer.
    m = re.fullmatch(r"sub-([0-9]+)", row["participant_id"])
    if not m:
        raise ValueError("Reference contains non-numeric original participant label")
    return int(m.group(1))


def digest_text(x):
    return hashlib.sha256(encode(x).encode("utf-8")).hexdigest()


def edge_key(row):
    return json.dumps([row["acquisition_id"],row["file_ref_id"]],ensure_ascii=False,separators=(",",":"))


def verify_reference(tables):
    """Narrow prerequisites for these positive-label contracts, not cleanliness proof."""
    registries = {scope(r):r for r in tables["dataset_registry"]}
    if set(registries)!=set(SCOPE.values()) or len(tables["dataset_registry"])!=2:
        raise ValueError("Expected both exact dataset versions in the combined inventory")
    keyed={}
    for name,key in ID_FIELD.items():
        rows=tables[name]
        keyed[name]={r[key]:r for r in rows}
        if len(keyed[name])!=len(rows) or any(not r[key] for r in rows):
            raise ValueError(f"Nonunique or blank reference identity in {name}")
    people=keyed["participants"]
    numeric=[(*scope(p),numeric_label(p)) for p in people.values()]
    if len(numeric)!=len(set(numeric)):
        raise ValueError("Reference has pre-existing canonicalization collisions")
    for a in tables["acquisitions"]:
        p=people[a["participant_record_key"]]
        if (*scope(a),a["participant_id"])!=(*scope(p),p["participant_id"]):
            raise ValueError("Reference acquisition ownership inconsistent")
    for table in ("splits","metric_population","metric_summary","participant_equivalence"):
        if tables[table]:
            raise ValueError("C1-C3 require base combined inventory, not analytical fixtures")
    anchors=defaultdict(list)
    for i,r in enumerate(tables["acquisition_files"]):
        if r["file_role"]=="anchor":
            anchors[r["acquisition_id"]].append((i,r))
    refs=Counter(r["file_ref_id"] for rows in anchors.values() for _,r in rows)
    if any(len(anchors[a["acquisition_id"]])!=1 or
           anchors[a["acquisition_id"]][0][1]["file_ref_id"]!=a["source_file_ref_id"] or
           refs[a["source_file_ref_id"]]!=1 for a in tables["acquisitions"]):
        raise ValueError("Reference must have one exclusive anchor edge per acquisition")
    return anchors


class Mutation:
    def __init__(self, tables):
        self.reference=tables
        self.tables=deepcopy(tables)
        self.changes=[]
        self.expected=[]
        self.targets=[]

    def edit(self,table,index,**changes):
        row=self.tables[table][index]
        before=deepcopy(row)
        row.update(changes)
        self.changes.append(dict(table=table,row_index=index,operation="modify",before=before,after=deepcopy(row)))

    def duplicate(self,table,index):
        row=deepcopy(self.tables[table][index])
        new=len(self.tables[table])
        self.tables[table].append(row)
        self.changes.append(dict(table=table,row_index=new,source_row_index=index,operation="insert_duplicate",
                                 before=None,after=deepcopy(row)))
        return new

    def finding(self,rule,table,indices,context=None,*,ids=None):
        indices=sorted(indices)
        if ids is None:
            ids=[self.tables[table][i][ID_FIELD[table]] for i in indices]
        self.expected.append(dict(invariant=rule.split(".")[0],rule_id=rule,status="confirmed_violation",
                                  table=table,record_ids=list(ids),row_indices=indices,evidence=context or {}))

    def acquisition_dependents(self,person_key):
        for i,row in enumerate(self.reference["acquisitions"]):
            if row["participant_record_key"]==person_key:
                self.finding("I1.acquisition_participant_consistency","acquisitions",[i])

    def duplicate_acquisition(self,i):
        row=self.reference["acquisitions"][i]
        j=self.duplicate("acquisitions",i)
        self.finding("I1.record_id_uniqueness","acquisitions",[i,j])
        self.finding("I1.acquisition_key_uniqueness","acquisitions",[i,j])
        self.finding("I2.duplicate_relationship","acquisitions",[i,j],{
            "relationship":"participant_acquisition","left":row["participant_record_key"],
            "right":row["acquisition_id"]})

    def duplicate_derivative(self,i):
        row=self.reference["derivatives"][i]
        j=self.duplicate("derivatives",i)
        self.finding("I2.duplicate_relationship","derivatives",[i,j],{
            "relationship":"participant_derivative","left":row["participant_record_key"],
            "right":row["derivative_id"]})
        for k in (i,j):
            self.finding("I4.derivative_lineage","derivatives",[k])

    def duplicate_anchor(self,i):
        row=self.reference["acquisition_files"][i]
        j=self.duplicate("acquisition_files",i)
        for relationship in ("acquisition_file","acquisition_anchor"):
            self.finding("I2.duplicate_relationship","acquisition_files",[i,j],{
                "relationship":relationship,"left":row["acquisition_id"],"right":row["file_ref_id"]},
                ids=[edge_key(row),edge_key(row)])

    def misassign_anchor(self,victim,donor,anchors):
        va=self.reference["acquisitions"][victim]
        da=self.reference["acquisitions"][donor]
        vi=anchors[va["acquisition_id"]][0][0]
        di=anchors[da["acquisition_id"]][0][0]
        self.edit("acquisitions",victim,source_file_ref_id=da["source_file_ref_id"])
        self.edit("acquisition_files",vi,file_ref_id=da["source_file_ref_id"])
        indices=sorted([vi,di])
        self.finding("I2.maximum_cardinality","acquisition_files",indices,{
            "relationship":"acquisition_anchor","side":"right","endpoint":da["source_file_ref_id"]},
            ids=[edge_key(self.tables["acquisition_files"][i]) for i in indices])
        self.finding("I4.source_integrity","acquisitions",[victim])


def choose_pairs(indices, rows, count, rng, *, require_different_owner=False):
    """Disjoint victims/donors. For source reuse, same modality and different participant."""
    remaining=sorted(indices)
    rng.shuffle(remaining)
    result=[]
    while len(result)<count:
        if not remaining:
            break
        a=remaining.pop()
        if require_different_owner:
            candidates=[i for i in remaining if rows[i]["modality"]==rows[a]["modality"]
                        and rows[i]["participant_record_key"]!=rows[a]["participant_record_key"]]
        else:
            candidates=remaining
        if not candidates:
            continue
        b=rng.choice(candidates)
        remaining.remove(b)
        result.append((a,b))
    if len(result)!=count:
        raise ValueError(f"Only {len(result)} distinct disjoint pairs feasible; requested {count}")
    return result


def mutate(tables, dataset, family, severity, seed, variant):
    anchors=verify_reference(tables)
    if dataset not in SCOPE or family not in FAMILIES or not 0<severity<=0.2:
        raise ValueError("Unsupported dataset/family/severity")
    rng=random.Random(seed)
    match=lambda r:scope(r)==SCOPE[dataset]
    m=Mutation(tables)
    if family in ("C1","C2"):
        indices=[i for i,row in enumerate(tables["participants"]) if match(row)]
        eligible=len(indices)
        k=max(1,math.ceil(eligible*severity))
        if family=="C1":
            select=sorted(rng.sample(indices,k))
            other=next(s[0] for d,s in SCOPE.items() if d!=dataset)
            for i in select:
                p=tables["participants"][i]
                ns="" if variant=="strip_namespace" else other
                m.edit("participants",i,dataset_namespace=ns)
                m.finding("I1.namespace_completeness" if not ns else "I1.registry_consistency","participants",[i])
                if ns:
                    m.finding("I1.participant_key_consistency","participants",[i])
                m.acquisition_dependents(p["version_record_key"])
                m.targets.append(p["version_record_key"])
        else:
            for victim,anchor in choose_pairs(indices,tables["participants"],k,rng):
                vp,ap=(tables["participants"][i] for i in (victim,anchor))
                # Unique raw alias of an existing distinct participant's numeric value.
                alias="SUB_"+ap["participant_id"][4:]
                m.edit("participants",victim,participant_id=alias)
                m.finding("I1.participant_key_consistency","participants",[victim])
                m.finding("I1.canonicalization_collision","participants",[victim,anchor])
                m.acquisition_dependents(vp["version_record_key"])
                m.targets.append(vp["version_record_key"])
    else:
        if variant=="duplicate_derivative_or_anchor":
            variant="duplicate_derivative" if any(match(r) for r in tables["derivatives"]) else "duplicate_anchor_edge"
        if variant=="duplicate_derivative":
            indices=[i for i,row in enumerate(tables["derivatives"]) if match(row)]
            eligible=len(indices)
            k=max(1,math.ceil(eligible*severity))
            for i in sorted(rng.sample(indices,k)):
                m.duplicate_derivative(i)
                m.targets.append(tables["derivatives"][i]["derivative_id"])
        else:
            rows=tables["acquisitions"]
            indices=[i for i,row in enumerate(rows) if match(row)]
            eligible=len(indices)
            k=max(1,math.ceil(eligible*severity))
            if variant=="misassigned_anchor_reference":
                for v,d in choose_pairs(indices,rows,k,rng,require_different_owner=True):
                    m.misassign_anchor(v,d,anchors)
                    m.targets.append(rows[v]["acquisition_id"])
            else:
                for i in sorted(rng.sample(indices,k)):
                    aid=rows[i]["acquisition_id"]
                    if variant=="duplicate_acquisition":
                        m.duplicate_acquisition(i)
                    elif variant=="duplicate_anchor_edge":
                        m.duplicate_anchor(anchors[aid][0][0])
                    else:
                        raise ValueError("Unknown C3 variant")
                    m.targets.append(aid)
    # Mutation signatures exclude seed/experiment IDs and preserve which original
    # rows were modified or duplicated and their actual replacement fields.
    signature=digest_text(sorted(encode({k:v for k,v in ch.items() if k!="row_index" or ch["operation"]!="insert_duplicate"})
                                 for ch in m.changes))
    if len(m.targets)!=len(set(m.targets)) or len(m.targets)!=k:
        raise ValueError("Duplicated or missing targeted units")
    return m, dict(variant=variant,eligible_count=eligible,actual_affected_count=k,
                   actual_severity=k/eligible,mutation_signature=signature,target_ids=m.targets)


def jobs(protocol,mode):
    if mode=="development":
        # Disjoint seeds, and different severities from the formal grid.
        return [(d,c,0.03,61+11*i+7*j,v) for i,d in enumerate(SCOPE)
                for j,(c,v) in enumerate((("C1","strip_namespace"),("C1","replace_namespace"),
                    ("C2","numeric_label_alias"),("C3","duplicate_acquisition"),
                    ("C3","duplicate_anchor_edge"),("C3","misassigned_anchor_reference"),
                    ("C3","duplicate_derivative_or_anchor")))]
    if mode!="formal":
        raise ValueError("Unknown mode")
    e3=protocol["E3"]
    if len(e3["seeds"])!=5:
        raise ValueError("C3 variant allocation requires five formal seeds")
    return [(d,c,sev,seed,("strip_namespace" if i%2==0 else "replace_namespace") if c=="C1"
             else "numeric_label_alias" if c=="C2" else C3_VARIANTS[i])
            for d in SCOPE for c in FAMILIES for sev in e3["requested_severities"]
            for i,seed in enumerate(e3["seeds"])]
