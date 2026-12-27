"""Runtime reporting checks using invented/constructed small fixtures."""
from pathlib import Path
import json
import sys
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import report_runtime_rcis_v2 as m


class RuntimeTests(unittest.TestCase):
    def test_distinct_worker_and_core(self):
        r=m.timing(dict(core_audit_seconds=.5,candidate_load_seconds=.3),("core_audit_seconds","candidate_load_seconds"),1.)
        self.assertEqual(r["core_audit_seconds"],.5)
        self.assertEqual(r["worker_wall_seconds"],1.)
        self.assertAlmostEqual(r["unallocated_worker_seconds"],.2)

    def test_invalid_measurements(self):
        for v in (True,-1,float("nan"),float("inf")):
            with self.subTest(v=v),self.assertRaises(ValueError):m.number(v,"time")
        with self.assertRaisesRegex(ValueError,"exceed"):
            m.timing(dict(a=1,b=2),("a","b"),2)

    def test_empty_stats_not_zero_time(self):
        self.assertEqual(m.stats([]),dict(n=0,median=None,min=None,max=None,q1=None,q3=None))
        self.assertEqual(m.stats([1,2,3])["median"],2)

    def test_tsv_quoted_line_count(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"table.tsv";p.write_text('a\tb\n"hello\nworld"\tx\n')
            self.assertEqual(m.table_count(p),1)

    def make_fixture(self,root):
        target=100;case=root/"fixtures"/str(target)
        path=root/"builds"/str(target)/"build.json";path.parent.mkdir(parents=True)
        t=time.perf_counter();m.e6.build_worker(target,case,path)
        b=dict(target_records=target,status="completed",measurement=m.read(path),elapsed_seconds=time.perf_counter()-t+.01)
        result=root/"runs"/str(target)/"1"/"measurement.json";result.parent.mkdir(parents=True)
        t=time.perf_counter();m.e6.audit_worker(case,result,path)
        j=dict(target_records=target,repetition=1,status="completed",measurement=m.read(result),elapsed_seconds=time.perf_counter()-t+.01)
        return b,j

    def test_e6_worker_and_build_raw_verification(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);b,j=self.make_fixture(root)
            bv=m.verify_build(root,b,m.load_schema(m.e6.CONFIG/"manifest_schema_v2.json"))
            rv=m.verify_worker(root,j,bv)
            self.assertEqual(rv["actual_records"],179)
            self.assertEqual(rv["finding_count"],39)
            self.assertAlmostEqual(rv["build_plus_one_worker_seconds"],bv["worker_wall_seconds"]+rv["worker_wall_seconds"])
            (root/"runs/100/1/findings.jsonl").write_text("altered")
            with self.assertRaisesRegex(ValueError,"digest"):m.verify_worker(root,j,bv)

    def test_formal_schedule_retains_unattempted_and_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);b,j=self.make_fixture(root)
            jobs=[j if (target,rep)==(100,1) else dict(target_records=target,repetition=rep,status="not_attempted",reason="fixture-only test")
                  for target in m.TARGETS for rep in range(1,6)]
            jobs[1].update(status="bounded_stop",reason="fixture-only test")
            index=dict(mode="formal",status="finished",auditor_freeze=m.FREEZE,device="CPU",seed=m.e6.SEED,profile=m.e6.PROFILE,
                harness_commit="fixture",platform="test",python="test",logical_cpus=1,initial_memory={},limits={},jobs=jobs,builds=[b])
            m.write_json(root/"execution_index.json",index)
            m.write_json(root/"summary.json",dict(mode="formal",status="finished",rows=m.e6.aggregate(jobs)))
            report=m.scalability(root,check_source=False)
            self.assertEqual(report["status_counts"],{"verified":1,"bounded_stop":1,"not_attempted":23})
            self.assertEqual(report["groups"][0]["metrics"]["core_audit_seconds"]["n"],1)
            self.assertIsNone(report["groups"][-1]["metrics"]["core_audit_seconds"]["median"])
            self.assertIsNone(report["groups"][-1]["actual_records"])
            self.assertEqual(report["groups"][-1]["planned_actual_records"],1000012)

    def test_saved_build_row_count_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);b,_=self.make_fixture(root)
            b["measurement"]["actual_records"]+=1
            m.write_json(root/"builds/100/build.json",b["measurement"])
            with self.assertRaisesRegex(ValueError,"shape"):
                m.verify_build(root,b,m.load_schema(m.e6.CONFIG/"manifest_schema_v2.json"))


if __name__=="__main__":unittest.main()
