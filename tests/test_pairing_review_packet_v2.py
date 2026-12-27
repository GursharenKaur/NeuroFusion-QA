"""Development tests on invented records. No real assertions are approved here."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from prepare_pairing_review_v2 import select, validate_decisions, COLUMNS, REVIEW_FIELDS, read_sheet
from summarize_reviewed_pairing_coverage_v2 import inspect_rows, STATUSES
from neurofusion_qa.clean_controls_v2 import write_tsv


def fixture():
    tables={"acquisitions":[],"pairings":[]}
    rows={}
    scope=dict(dataset_namespace="openneuro:ds004796",dataset_version="1.1.0")
    for i in range(20):
        p=f"fake-{i}"
        for direction in ("AP","PA"):
            a=f"left-{i}";b=f"right-{i}-{direction}"
            for aid,mod,d in ((a,"EEG",""),(b,"MRI",direction)):
                if aid in rows:continue
                row=dict(**scope,acquisition_id=aid,participant_record_key=p,participant_id=p,
                         modality=mod,task="test",direction=d,session_id="",assertion_id="id-"+aid,
                         source_path=f"synthetic/{aid}",source_revision="synthetic",evidence_source="synthetic")
                rows[aid]=row
                tables["acquisitions"].append(row)
            tables["pairings"].append(dict(**scope,pair_id=f"pair-{i}-{direction}",left_acquisition_id=a,
                    right_acquisition_id=b,participant_record_key=p,participant_id=p,task="test",
                    mri_direction=direction,expected_cardinality="one_to_many"))
    return tables,rows


def reviewed_fixture():
    template,_=select(*fixture());reviewed=copy.deepcopy(template)
    for r in reviewed:
        for k in ("left","right","pair"):
            # Explicit fake decisions in unit tests only.
            r[k+"_decision"]="approve";r[k+"_source_reference"]="synthetic test"
        r["review_notes"]="synthetic unit-test rationale"
    return template,reviewed


class ReviewPacketTest(unittest.TestCase):
    def test_selection_deterministic_balanced_and_blank(self):
        t,rows=fixture();a,population=select(t,rows)
        self.assertEqual(len(a),24)
        self.assertEqual(population,{"test|AP":20,"test|PA":20})
        self.assertTrue(all(not r[k] for r in a for k in REVIEW_FIELDS))
        t["pairings"].reverse();b,_=select(t,rows)
        self.assertEqual(a,b)

    def test_blank_not_approval(self):
        a,_=reviewed_fixture()
        with self.assertRaisesRegex(ValueError,"explicit reviewer decision"):
            validate_decisions(a,a)

    def test_explicit_decisions_and_rejected_retained(self):
        a,b=reviewed_fixture();b[0]["pair_decision"]="unverifiable"
        ids,pairs,counts,_=validate_decisions(a,b)
        self.assertEqual(len(pairs),23)
        self.assertEqual(counts,{"approve":23,"unverifiable":1})
        self.assertNotIn(b[0]["pair_id"],pairs)
        self.assertIn(b[0]["left_assertion_id"],ids)

    def test_all_uncertain_remain_zero_approvals(self):
        a,b=reviewed_fixture()
        for r in b:
            for s in ("left","right","pair"):r[s+"_decision"]="unverifiable"
        ids,pairs,counts,_=validate_decisions(a,b)
        self.assertEqual((ids,pairs),([],[]));self.assertEqual(counts,{"unverifiable":24})

    def test_modified_immutable_field_rejected(self):
        a,b=reviewed_fixture();b[0]["left_source_path"]="changed"
        with self.assertRaisesRegex(ValueError,"Immutable"):
            validate_decisions(a,b)

    def test_missing_sample_row_rejected(self):
        a,b=reviewed_fixture()
        with self.assertRaisesRegex(ValueError,"Every sampled pair"):
            validate_decisions(a,b[1:])

    def test_review_requires_two_explicit_endpoint_approvals(self):
        a,b=reviewed_fixture();b[0]["right_decision"]="reject"
        with self.assertRaisesRegex(ValueError,"TWO explicit"):
            validate_decisions(a,b)

    def test_shared_assertion_inconsistent_decisions_rejected(self):
        a,b=reviewed_fixture();seen={}
        for r in b:
            if r["left_assertion_id"] in seen:
                r["left_decision"]="unverifiable";r["pair_decision"]="unverifiable";break
            seen[r["left_assertion_id"]]=r
        else:self.fail("Expected a repeated endpoint in test")
        with self.assertRaisesRegex(ValueError,"Inconsistent"):
            validate_decisions(a,b)

    def test_review_requires_source_notes(self):
        a,b=reviewed_fixture();b[0]["pair_source_reference"]=""
        with self.assertRaisesRegex(ValueError,"source reference"):
            validate_decisions(a,b)

    def test_tsv_round_trip(self):
        a,_=reviewed_fixture()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"review.tsv";write_tsv(p,COLUMNS,a)
            self.assertEqual(read_sheet(p),a)


class RecountTest(unittest.TestCase):
    def test_recount_reviewed_statuses_not_assumed_positives(self):
        rows=[dict(row_index=0,pair_id="p",controlled_incorrect=True,left_available=False,
                   right_available=True,expected="confirmed_violation",observed="confirmed_violation"),
              dict(row_index=1,pair_id="q",controlled_incorrect=False,left_available=True,
                   right_available=False,expected="unverifiable",observed="unverifiable")]
        a=dict(condition="permuted",requested_availability_percent=50,pair_assessments=rows,
               supplied_assertion_ids=["id1","id2"],supplied_assertions=2,total_reviewed_cohort_assertions=4,
               observed_counts={s:int(s in ("confirmed_violation","unverifiable")) for s in STATUSES},
               correct_statuses=2)
        self.assertEqual(inspect_rows(a,"permuted",50,[0,1],["id1","id2","id3","id4"],1),rows)
        a["correct_statuses"]=1
        with self.assertRaisesRegex(ValueError,"counts disagree"):
            inspect_rows(a,"permuted",50,[0,1],["id1","id2","id3","id4"],1)


if __name__=="__main__":
    unittest.main()
