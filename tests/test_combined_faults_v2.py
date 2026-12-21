"""E5 harness integrity tests; auditor unchanged, formal audits not executed here."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import generate_combined_faults_v2 as g
from neurofusion_qa.clean_controls_v2 import build_control,digest
from neurofusion_qa.evaluation_v2 import _checked_groups
from run_clean_controls_v2 import command


class CombinedFaultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema=g.load_schema(ROOT/"config/manifest_schema_v2.json")
        cls.protocol=json.loads((ROOT/"config/benchmark_protocol_v2.json").read_bytes())

    def test_design_and_disjoint_development(self):
        formal=g.design("formal",self.protocol)
        dev=g.design("development",self.protocol)
        self.assertEqual(len(formal),33)
        self.assertEqual(sum(x[0]!="clean" for x in formal),30)
        self.assertFalse({x[3] for x in formal}&{x[3] for x in dev})
        e2_counts = (
            set(self.protocol["E2"]["participant_counts"])
            | {8, 9, 10, 11, 12}
        )
        self.assertFalse(
            {x[2] for x in formal + dev} & e2_counts
        )
        self.assertFalse(
            {x[2] for x in formal} & {x[2] for x in dev}
        )
        signs=[g.semantic_signature(g.scenario(n,p,s)) for _,p,n,s in formal+dev]
        self.assertEqual(len(signs),len(set(signs)))

    def test_mutations_deterministic_and_valid_truth(self):
        for group,p,n,s in g.design("development",self.protocol):
            with self.subTest(group=group):
                a=build_control(n,p,s,self.schema)
                pristine=copy.deepcopy(a)
                b=copy.deepcopy(a)
                edits,expected=g.mutate(a,group,s)
                self.assertEqual((edits,expected),g.mutate(b,group,s))
                self.assertEqual(a,b)
                _checked_groups(expected)
                if group=="clean":
                    self.assertEqual(a,pristine)
                    self.assertFalse(expected)
                else:
                    self.assertGreaterEqual(len({f["invariant"] for f in expected if f["status"]==g.POS}),2)
                if "withheld" in group:
                    self.assertEqual(sum(f["status"]==g.UNKNOWN for f in expected),1)

    def test_bundle_preserves_independent_reference_and_hidden_truth(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/"bundle"
            report=g.generate(root,"development",ROOT/"config")
            self.assertEqual(report["failed"],0)
            index=json.loads((root/"generation_index.json").read_bytes())
            self.assertEqual(index["auditor_freeze"],g.FREEZE)
            for j in index["jobs"]:
                case=root/j["directory"]
                self.assertEqual(digest(case/"truth.json"),j["truth_sha256"])
                for rel,sha in j["input_hashes"].items():
                    self.assertEqual(digest(case/rel),sha)
                truth=json.loads((case/"truth.json").read_bytes())
                self.assertEqual(truth["input_hashes"],j["input_hashes"])
                self.assertEqual(truth["independent_review_status"],"pending_second_author_review")
                cmd=command(root,case,Path(temp)/"audit.json")
                self.assertFalse(any("truth.json" in x for x in cmd))
                for name in ("participants","acquisitions","derivatives","splits"):
                    self.assertTrue((case/"reference"/(name+".tsv")).is_file())
                if j["corruption_family"].startswith("C5+C6"):
                    self.assertNotEqual(digest(case/"candidate/splits.tsv"),digest(case/"reference/splits.tsv"))
                if "omission" in j["corruption_family"]:
                    missing=[f for f in truth["expected_findings"] if f["rule_id"].startswith("I6.")]
                    self.assertEqual(len(missing),3)
                    self.assertTrue(all(f["evidence"]["missing_sample_ids"] for f in missing))


if __name__=="__main__":
    unittest.main()
