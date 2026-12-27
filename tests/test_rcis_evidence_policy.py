"""Targeted synthetic engineering tests for RCIS decision semantics; no real data."""
import json
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from neurofusion_qa.canonical_policy_rcis_v2 import (LEGACY, LABEL_PRESERVING, CanonicalPolicy, Profile,
    canonical_label, canonical_findings, audit_identity_with_policy, load_policy, parse_policy)
from neurofusion_qa.identity import canonicalize_participant_id
from neurofusion_qa.identity_v2 import audit_identity_v2
from neurofusion_qa.findings_v2 import FindingStatus as S
from neurofusion_qa.split_v2 import parse_equivalence_evidence
from run_canonicalization_sensitivity_rcis_v2 import compare, summarize

# Reuse existing frozen fixture constructors. These helpers are invented
# records, not part of the real dataset or its evidence.
from test_identity_v2_edge_cases import registry, participant, acquisition
from test_split_v2 import version_case, evidence_objects, run as split_run
from test_pairing_v2 import bundle as pair_bundle, approved, outcomes, pairs, artifact, review_for
from neurofusion_qa.pairing_v2 import parse_identity_evidence

LEGACY_POLICY=CanonicalPolicy(LEGACY,())
ALT_POLICY=CanonicalPolicy(LABEL_PRESERVING,())


def fixture(labels=("sub-01","sub-001"), ns="test:A", ver="1"):
    r=registry(ns,ver)
    people=[participant(r,x) for x in labels]
    return dict(dataset_registry=[r],participants=people,acquisitions=[acquisition(p) for p in people])


def canonical_only(t,p):
    return [f for f in audit_identity_with_policy(t,p) if f.rule_id.endswith("canonicalization_collision")]


class EvidencePolicyTests(unittest.TestCase):
    def test_legacy_projection_parity(self):
        for label in ("sub-001","SUB__001"," sub-01 ","sub-a.b","sub-Ａ","sub-001a","sub-","sub__","sub-ª","sub-١٢","sub-²","sub-ß"):
            with self.subTest(label=label):
                try:
                    old=canonicalize_participant_id(label)
                except ValueError:
                    with self.assertRaises(ValueError):canonical_label(label,LEGACY)
                else:
                    self.assertEqual(canonical_label(label,LEGACY),old)

    def test_legacy_findings_exactly_reproduced(self):
        t=fixture(("sub-01","sub-001","sub-","sub-AB","sub-ab"))
        self.assertEqual(audit_identity_with_policy(t,LEGACY_POLICY),audit_identity_v2(t))

    def test_policy_preserves_legitimate_configured_identifier_differences(self):
        t=fixture(("sub-01","sub-001","sub-A","sub-a","sub-AB","sub-A-B"))
        before=deepcopy(t)
        self.assertEqual(len(canonical_only(t,LEGACY_POLICY)),3)
        self.assertEqual(canonical_only(t,ALT_POLICY),[])
        self.assertEqual(t,before) # no record key or raw ID rewrites

    def test_only_numeric_normalization_switch_changes_numeric_collision(self):
        t=fixture(("sub-01","sub-001","sub-A","sub-a"))
        selected=CanonicalPolicy(Profile(True,True,True,False),())
        self.assertEqual(len(canonical_only(t,selected)),1)
        self.assertEqual(canonical_only(t,selected)[0].evidence["original_identifiers"],["sub-A","sub-a"])

    def test_version_specific_policy_override_and_scope_separation(self):
        t=fixture()
        other=fixture(ver="2")
        third=fixture(ns="test:B")
        for k in t:t[k] += other[k]+third[k]
        selected=CanonicalPolicy(LEGACY,((("test:A","2"),LABEL_PRESERVING),))
        collisions=canonical_only(t,selected)
        self.assertEqual({(x.evidence["dataset_namespace"],x.evidence["dataset_version"]) for x in collisions},
                         {("test:A","1"),("test:B","1")})
        self.assertNotEqual(t["participants"][0]["version_record_key"],t["participants"][2]["version_record_key"])
        self.assertEqual(t["participants"][0]["dataset_participant_key"],t["participants"][2]["dataset_participant_key"])

    def test_invalid_policy_missing_toggle_duplicate_scope_and_type(self):
        base=json.loads((ROOT/"config/canonicalization_legacy_rcis_v2.json").read_bytes())
        for variant in ("missing","type","duplicate"):
            b=deepcopy(base)
            if variant=="missing":del b["default"]["normalize_numeric"]
            elif variant=="type":b["default"]["normalize_numeric"]=1
            else:
                d=dict(dataset_namespace="test:A",dataset_version="1",profile=b["default"])
                b["scope_overrides"]=[d,d]
            with self.subTest(variant=variant),self.assertRaises(ValueError):parse_policy(b)

    def test_noncanonical_findings_survive_alternate(self):
        t=fixture();t["participants"][0]["dataset_record_id"]="absent"
        old={"families_executed":["I1"],"findings":[asdict(f) for f in audit_identity_v2(t)]}
        result=compare(t,old,ALT_POLICY)
        self.assertTrue(result["noncanonical_unchanged"])
        self.assertEqual(result["legacy"]["collision_groups"],1)
        self.assertEqual(result["alternate"]["collision_groups"],0)
        self.assertTrue(result["canonical_findings_changed"])

    def test_wrong_saved_i1_report_rejected(self):
        t=fixture()
        with self.assertRaisesRegex(ValueError,"saved findings"):
            compare(t,{"families_executed":["I1"],"findings":[]},ALT_POLICY)

    def test_same_and_different_labels_across_versions_abstain(self):
        for label in ("sub-01","sub-001","sub-renamed"):
            t=version_case(label)
            f=split_run(t)
            self.assertTrue(any(x.rule_id=="I5.cross_version_independence" and x.status==S.UNVERIFIABLE for x in f))
            self.assertFalse(any(x.rule_id=="I5.participant_overlap" and x.status==S.CONFIRMED_VIOLATION for x in f))

    def test_reviewed_crosswalk_not_canonical_text_confirms_overlap(self):
        t=version_case("sub-different")
        obj,rev=evidence_objects(t)
        u=split_run(t,evidence=parse_equivalence_evidence(obj,"fixture-sha"))
        self.assertTrue(any(f.rule_id=="I5.candidate_equivalence_overlap" and f.status==S.UNVERIFIABLE for f in u))
        a=split_run(t,evidence=parse_equivalence_evidence(obj,"fixture-sha",rev,"fixture-review"))
        self.assertTrue(any(f.rule_id=="I5.participant_overlap" and f.status==S.CONFIRMED_VIOLATION for f in a))

    def test_equivalence_review_cannot_approve_label_similarity(self):
        obj,rev=evidence_objects(version_case(),"label_similarity")
        with self.assertRaises(ValueError):parse_equivalence_evidence(obj,"fixture-sha",rev,"fixture-review")

    def test_pairing_contradiction_dominates_missing_evidence(self):
        original=pair_bundle(); candidate=deepcopy(original)
        # Review only the wrong MRI endpoint; EEG evidence is missing.
        obj=artifact(original)
        wrong=original["acquisitions"][3]["acquisition_id"]
        candidate["pairings"][0]["right_acquisition_id"]=wrong
        sid="assert-"+wrong
        rev=review_for(obj,[sid])
        from test_pairing_v2 import digest
        ev=parse_identity_evidence(obj,digest(obj),rev,digest(rev))
        f=pairs(outcomes(candidate,ev))[0]
        self.assertEqual(f.status,S.CONFIRMED_VIOLATION)
        self.assertIn("pair_claim_disagrees_with_right_reviewed_identity",f.evidence["violations"])
        self.assertIn("left_identity_evidence_unreviewed",f.evidence["unverifiable_reasons"])

    def test_policy_file_presets(self):
        for name,p in (("legacy",LEGACY),("preserve_labels",LABEL_PRESERVING)):
            actual,h=load_policy(ROOT/f"config/canonicalization_{name}_rcis_v2.json")
            self.assertEqual(actual.default,p)
            self.assertEqual(len(h),64)

    def test_failure_retained_in_groups(self):
        rows=[dict(benchmark="E2",dataset="synthetic",family="clean",requested_severity=0,status="failed")]
        self.assertTrue(all(g["scheduled"]==1 and g["failed"]==1 for g in summarize(rows)))


if __name__=="__main__":
    unittest.main()
