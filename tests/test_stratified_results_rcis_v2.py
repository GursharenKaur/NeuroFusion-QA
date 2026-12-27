"""Reporting checks on constructed fixtures, not formal benchmark results."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import report_stratified_results_rcis_v2 as m
from generate_combined_faults_v2 import mutate, GROUPS


class StratificationTests(unittest.TestCase):
    def test_repeated_field_operations_count_once(self):
        pristine={"t":[{"a":"a","b":"b"},{"a":"c","b":"d"}]}
        mutations=[dict(table="t",row=0,field="a",before="a",after="x"),
                   dict(table="t",row=0,field="b",before="b",after="y")]
        candidate={"t":[{"a":"x","b":"y"},{"a":"c","b":"d"}]}
        r=m.replay(pristine,mutations,candidate)
        self.assertEqual(r["mutation_operations"],2)
        self.assertEqual(r["net_directly_affected"],1)
        self.assertEqual(r["candidate_coordinates"],[("t",0)])

    def test_edit_shift_and_delete_identity(self):
        pristine={"t":[{"v":"a"},{"v":"b"},{"v":"c"}]}
        edits=[dict(table="t",row=0,before={"v":"a"},after=None),
               dict(table="t",row=0,field="v",before="b",after="B"),
               dict(table="t",row=2,before=None,after={"v":"d"})]
        r=m.replay(pristine,edits,{"t":[{"v":"B"},{"v":"c"},{"v":"d"}]})
        self.assertEqual((r["modified_existing"],r["inserted"],r["deleted"],r["net_directly_affected"]),(1,1,1,3))
        self.assertEqual(r["candidate_coordinates"],[("t",0),("t",2)])

    def test_reverted_change_not_net(self):
        r=m.replay({"x":[{"v":"a"}]},[dict(table="x",row=0,field="v",before="a",after="b"),
            dict(table="x",row=0,field="v",before="b",after="a")],{"x":[{"v":"a"}]})
        self.assertEqual(r["distinct_touched"],1)
        self.assertEqual(r["net_directly_affected"],0)

    def test_duplicate_appended_row_not_original(self):
        old={"t":[{"key":"same"}]}
        r=m.replay(old,[dict(table="t",row_index=1,source_row_index=0,operation="insert_duplicate",before=None,after={"key":"same"})],
                   {"t":[{"key":"same"},{"key":"same"}]})
        self.assertEqual(r["candidate_coordinates"],[("t",1)])
        self.assertEqual(r["inserted"],1)

    def test_replay_rejects_unlogged_mutation_and_wrong_before(self):
        with self.assertRaisesRegex(ValueError,"Replayed candidate differs"):
            m.replay({"x":[{"v":"a"}]},[],{"x":[{"v":"b"}]})
        with self.assertRaisesRegex(ValueError,"before value"):
            m.replay({"x":[{"v":"a"}]},[dict(table="x",row=0,field="v",before="bad",after="b")],{"x":[{"v":"b"}]})

    def test_denominator_error_is_not_number_of_changed_rows(self):
        old={"metric_summary":[{"reported_denominator":"10"}]}
        new={"metric_summary":[{"reported_denominator":"50"}]}
        edits=[dict(table="metric_summary",row_index=0,operation="modify",before=old["metric_summary"][0],after=new["metric_summary"][0])]
        r=m.replay(old,edits,new)
        truth=dict(corruption_family="C6",variant="window_count_as_participants",requested_severity=None,
                   actual_severity=4.,eligible_count=10,actual_affected_count=40,
                   severity_kind="absolute_denominator_error_fraction",target_ids=["m"],mutations=edits)
        sev=m.severity_metadata("E3B",truth,r)
        self.assertEqual(sev["absolute_denominator_error"],40)
        self.assertIsNone(sev["affected_target_units"])
        self.assertEqual(r["net_directly_affected"],1)
        truth["actual_affected_count"]=50
        with self.assertRaisesRegex(ValueError,"severity/affected count"):
            m.severity_metadata("E3B",truth,r)

    def test_real_inventory_target_unit_different_from_direct_edits(self):
        truth=dict(corruption_family="C3",variant="misassigned_anchor_reference",requested_severity=.05,
                   eligible_count=7,actual_affected_count=1,actual_severity=1/7,target_ids=["a"])
        s=m.severity_metadata("E3A",truth,{"net_directly_affected":2})
        self.assertEqual(s["target_unit"],"acquisition_record")
        self.assertEqual(s["affected_target_units"],1)
        self.assertEqual(s["actual_severity"],1/7)

    def test_all_e5_edit_contracts(self):
        schema=m.load_schema(ROOT/"config/manifest_schema_v2.json")
        for i,(family,profile) in enumerate(GROUPS):
            with self.subTest(family=family):
                control=m.build_control(54+i,profile,11001+i,schema)
                pristine=deepcopy({**control["tables"],"prediction_membership":control["predictions"]})
                edits,_=mutate(control,family,11001+i)
                r=m.replay(pristine,edits,{**control["tables"],"prediction_membership":control["predictions"]})
                self.assertEqual(r["net_directly_affected"],[2,2,3,2,4,4][i])
                self.assertEqual(r["mutation_operations"],[2,2,3,2,4,5][i])
                if i==4:self.assertEqual(r["deleted"],2)

    def test_failed_schedule_is_not_dropped(self):
        x=m.grouped([dict(benchmark="E3A",status="failed",dataset="d",family="C1")],["benchmark","dataset","family"])[0]
        self.assertEqual((x["scheduled"],x["verified"],x["failed"]),(1,0,1))
        self.assertIsNone(x["unverifiable_fraction"])

    def test_pairing_severity_separate_evidence_levels(self):
        counts=lambda n,s:dict(n=n,status_counts={k:n if k==s else 0 for k in m.STATUSES})
        rows=[dict(dataset="ds004796",corruption_family="C4",requested_severity=.01,condition="permuted",level=level,
            eligible_pairs=72,actual_affected_pairs=2,correct_incorrect={"correct":counts(70,"valid_relationship" if level else "unverifiable"),
             "incorrect":counts(2,"confirmed_violation" if level else "unverifiable")}) for level in (0,100)]
        with patch.object(m,"pairing_recount",return_value=dict(scheduled_jobs=20,verified_jobs=20,failed_jobs=0,per_job_conditions=rows)):
            result=m.pairing_strata(Path("unused"))["by_severity_and_evidence"]
        self.assertEqual([r["actual_affected_pair_occurrences"] for r in result],[2,2])
        self.assertEqual([r["decided_fraction"] for r in result],[0.,1.])


if __name__=="__main__":
    unittest.main()
