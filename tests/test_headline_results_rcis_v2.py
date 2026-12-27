"""Verification-contract tests, not manuscript experimental measurements."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import verify_headline_results_rcis_v2 as m


class HeadlineTests(unittest.TestCase):
    def test_report_metadata_exclusions_are_top_level_only(self):
        a={"git_commit":"old","elapsed_recount_seconds":1,"metrics":{"git_commit":"prior","runtime":2}}
        b={"git_commit":"new","elapsed_recount_seconds":5,"metrics":{"git_commit":"prior","runtime":2}}
        m.equal(a,b,"report",("git_commit","elapsed_recount_seconds"))
        b["metrics"]["runtime"]=3
        with self.assertRaisesRegex(ValueError,"metrics"):
            m.equal(a,b,"report",("git_commit","elapsed_recount_seconds"))

    def test_duplicate_job_rejected(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            m.keyed([{"id":"X"},{"id":"X"}],lambda r:r["id"])

    def test_status_crosscheck_uses_emitted_findings_not_record_count(self):
        status={"groups":[],"jobs":[]};stratified={"benchmark_totals":[],"jobs":[]}
        for k,n in m.COUNTS.items():
            counts=dict(confirmed_violation=1,unverifiable=9,valid_relationship=0,not_applicable=2)
            status["groups"].append(dict(benchmark=k,invariant="ALL",dataset=None,applicable_emitted_findings=10,
                unverifiable_fraction=.9,**counts))
            stratified["benchmark_totals"].append(dict(benchmark=k,status_counts=counts,applicable_emitted_findings=10,
                unverifiable_fraction=.9))
            status["jobs"].append(dict(benchmark=k,experiment_id=k,status="verified",audit_sha256="audit",truth_sha256="truth",
                by_invariant={"I1":counts}))
            stratified["jobs"].append(dict(benchmark=k,experiment_id=k,status="verified",audit_sha256="audit",truth_sha256="truth",
                by_invariant={"I1":counts}))
        self.assertEqual(len(m.check_status(status,stratified)),4)
        bad=deepcopy(stratified);bad["jobs"][0]["by_invariant"]["I1"]={**bad["jobs"][0]["by_invariant"]["I1"],"unverifiable":10}
        with self.assertRaisesRegex(ValueError,"Per-invariant"):
            m.check_status(status,bad)
        bad=deepcopy(stratified);bad["benchmark_totals"][0]["applicable_emitted_findings"]=12
        with self.assertRaisesRegex(ValueError,"totals"):
            m.check_status(status,bad)

    def test_a2_synthetic_summary_from_actual_probe_outputs(self):
        lp,_=m.a2.lineage.load_lineage_policy(ROOT/"config/lineage_policy_v2.json")
        i4,i5,_=m.build_variants()
        rows=[]
        for depth in m.a2.DEPTHS:
            for scenario in m.a2.SCENARIOS:
                t,p,truth=m.a2.synthetic_case(depth,scenario)
                sp=m.a2.split.parse_split_policy(p)
                full,_=m.a2.audit(t,lp,sp)
                one,_=m.a2.audit(t,lp,sp,(i4,i5))
                m.a2.verify_synthetic(full,truth)
                rows.append(dict(depth=depth,scenario=scenario,full=m.a2.scope(full),one_hop=m.a2.scope(one)))
        r=m.a2_summary([],rows)
        self.assertEqual(r["synthetic_scheduled"],24)
        self.assertEqual(r["synthetic_summary"]["full"]["i5_positive_probes_confirmed"],8)
        self.assertEqual(r["synthetic_summary"]["one_hop"]["i5_positive_probes_confirmed"],3)
        self.assertEqual(r["synthetic_summary"]["one_hop"]["confirmed_i5_overlap_groups"],8)

    def test_replay_rejects_numerical_disagreement_and_retains_output(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);saved=root/"prior.json"
            m.write_json(saved,{"metric":100,"git_commit":"old"})
            def fake(cmd,**kwargs):
                m.write_json(Path(cmd[-1]),{"metric":99,"git_commit":"new"})
                return type("Process",(),{"returncode":0})()
            with patch.object(m.subprocess,"run",side_effect=fake):
                with self.assertRaisesRegex(ValueError,"metric"):
                    m.replay_command(root,"replayed","report_assessment_status_v2.py",[],saved,ignore=("git_commit",))
            self.assertEqual(m.read(root/"replayed.json")["metric"],99)
            self.assertEqual(m.read(saved)["metric"],100)

    def test_replay_failure_keeps_log(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);saved=root/"prior.json"
            m.write_json(saved,{"metric":100})
            with patch.object(m.subprocess,"run",return_value=type("Process",(),{"returncode":1})()):
                with self.assertRaisesRegex(ValueError,"replay failed"):
                    m.replay_command(root,"replayed","report_assessment_status_v2.py",[],saved)
            self.assertTrue((root/"replayed.log").is_file())

    def test_replay_success_checks_saved_and_recount_digest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);saved=root/"prior.json"
            m.write_json(saved,{"metric":100,"git_commit":"old"})
            def fake(cmd,**kwargs):
                m.write_json(Path(cmd[-1]),{"metric":100,"git_commit":"new"})
                return type("Process",(),{"returncode":0})()
            with patch.object(m.subprocess,"run",side_effect=fake):
                actual,bindings=m.replay_command(root,"replayed","report_assessment_status_v2.py",[],saved,ignore=("git_commit",))
            self.assertEqual(actual["metric"],100)
            self.assertEqual(bindings["saved"]["sha256"],m.digest(saved))
            self.assertEqual(bindings["replay"]["sha256"],m.digest(root/"replayed.json"))

if __name__=="__main__":
    unittest.main()
