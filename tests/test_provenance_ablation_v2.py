"""Targeted A2 regression tests, not independent formal experimental results."""
import json
import sys
import unittest
from copy import deepcopy
from pathlib import Path

from neurofusion_qa import lineage_v2 as l, split_v2 as s
from neurofusion_qa.provenance_local_ablation_v2 import build_variants, source_sha, SOURCE_HASHES
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from run_provenance_ablation_v2 import (synthetic_case, verify_synthetic, topology, scope, audit,
                                      SCENARIOS, DEPTHS, TRUNCATED, comparable)

LP,_=l.load_lineage_policy(ROOT/"config/lineage_policy_v2.json")
I4,I5,SOURCES=build_variants()
VARIANTS=(I4,I5)


def pair(depth,name):
    t,p,truth=synthetic_case(depth,name);before=deepcopy(t)
    policy=s.parse_split_policy(p)
    full,_=audit(t,LP,policy); local,_=audit(t,LP,policy,VARIANTS)
    if before!=t: raise AssertionError("Auditing changed candidate artifacts")
    verify_synthetic(full,truth)
    return scope(full),scope(local)


class ProvenanceAblationTest(unittest.TestCase):
    def test_full_probes_reproduce_predeclared_truth(self):
        for depth in DEPTHS:
            for scenario in SCENARIOS:
                with self.subTest(depth=depth,scenario=scenario):
                    pair(depth,scenario)

    def test_depth_one_direct_checks_unchanged(self):
        for name in SCENARIOS:
            with self.subTest(name=name):
                a,b=pair(1,name)
                self.assertEqual(a,b)

    def test_shared_root_multihop_loses_only_confirmations(self):
        a,b=pair(3,"shared_source")
        self.assertEqual(a["i5_status"],"confirmed_violation")
        self.assertEqual(b["i5_status"],"unverifiable")
        self.assertIn("I5.source_overlap",a["confirmed_i5_rules"])
        self.assertEqual(b["confirmed_i5_rules"],[])
        self.assertEqual(b["i5_traversal_limited_memberships"],["m_test"])

    def test_shared_immediate_ancestor_still_detected(self):
        a,b=pair(2,"shared_ancestor")
        self.assertIn("I5.derivative_overlap",b["confirmed_i5_rules"])
        self.assertNotIn("I5.source_overlap",b["confirmed_i5_rules"])
        self.assertEqual(b["i5_status"],"confirmed_violation")

    def test_subject_overlap_is_not_disabled_by_intervention(self):
        t,p,_=synthetic_case(3,"shared_source")
        p["analyses"][0]["subject_independence"]=True
        for variant in (None,VARIANTS):
            findings,_=audit(t,LP,s.parse_split_policy(p),variant)
            self.assertIn("I5.participant_overlap",scope(findings)["confirmed_i5_rules"])

    def test_upstream_contradiction_local_and_recursive(self):
        a,b=pair(4,"upstream_hash_conflict")
        self.assertEqual(a["i4_derivative_status"]["d1"],"confirmed_violation")
        self.assertEqual(b["i4_derivative_status"]["d1"],"confirmed_violation")
        self.assertEqual(a["i4_upstream_reason_records"],["d2","d3","d4"])
        self.assertEqual(b["i4_upstream_reason_records"],["d2"])
        self.assertEqual(b["i4_traversal_limited_records"],["d3","d4"])

    def test_missing_parent_candidate_not_promoted(self):
        a,b=pair(4,"withheld_shared")
        self.assertEqual(a["i5_status"],"unverifiable")
        self.assertEqual(b["i5_status"],"unverifiable")
        self.assertEqual(a["confirmed_i5_rules"],b["confirmed_i5_rules"])

    def test_topology_includes_i4_conflicting_aliases(self):
        t,_,_=synthetic_case(3,"independent_source")
        t["derivatives"][2]["parent_source_ids"]='["a1"]'
        count=topology(t)
        self.assertEqual(count["declared_derivative_edges"],2)
        self.assertEqual(count["i5_declared_derivative_edges"],1)
        self.assertEqual(count["conflicting_parent_rows"],1)
        self.assertEqual(count["split_memberships_requiring_ancestry"],0)

    def test_cycle_remains_confirmed(self):
        t,p,_=synthetic_case(2,"independent_source")
        t["derivatives"][0]["declared_parent_ids"]='["d2"]'
        t["derivatives"][0]["parent_source_ids"]='["d2"]'
        # Hash claim deliberately left inconsistent, but cycle checks must remain.
        full,_=audit(t,LP,s.parse_split_policy(p))
        local,_=audit(t,LP,s.parse_split_policy(p),VARIANTS)
        for r in (full,local):
            cycle=[f for f in r["findings"] if "derivative_lineage_cycle" in f["evidence"].get("violations",[])]
            self.assertEqual(len(cycle),2)
            self.assertTrue(all(f["status"]=="confirmed_violation" for f in cycle))

    def test_unordered_digest_lists_only(self):
        f=[dict(evidence=dict(shared_signal_digests=["b","a"],other=[1,2]))]
        g=deepcopy(f);g[0]["evidence"]["shared_signal_digests"].reverse()
        self.assertEqual(comparable(f),comparable(g))
        g[0]["evidence"]["other"].reverse()
        self.assertNotEqual(comparable(f),comparable(g))

    def test_source_transform_pinned_and_original_unchanged(self):
        import inspect
        self.assertEqual(source_sha(inspect.getsource(l.audit_lineage_v2).replace("\r\n","\n")),SOURCE_HASHES["audit_lineage_v2"])
        self.assertEqual(source_sha(inspect.getsource(s.audit_split_v2).replace("\r\n","\n")),SOURCE_HASHES["audit_split_v2"])
        self.assertTrue(all(TRUNCATED in x for x in SOURCES.values()))
        self.assertIsNot(I4,l.audit_lineage_v2)
        self.assertIsNot(I5,s.audit_split_v2)


if __name__=="__main__":
    unittest.main()
