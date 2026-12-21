import base64
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import run_external_real_bids_v2 as m


class TestRealExternal(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name)
        self.root=self.parent/"materialized"
        self.root.mkdir()
        self.data={}
        report=dict(status="materialized_verified_subsets",content_hashes_verified=True,datasets={})
        for acc,(ver,commit) in m.PINS.items():
            files={}
            for subject in ("sub-001","sub-002"):
                if acc=="ds004796":
                    stem=f"{subject}/func/{subject}_task-rest_dir-AP_bold"
                    files[stem+".nii.gz"]=b"fake nifti bytes"
                    obj=dict(TaskName="rest",EchoTime=0.03,RepetitionTime=2)
                else:
                    stem=f"{subject}/eeg/{subject}_task-rest_eeg"
                    files[stem+".set"]=b"fake eeg bytes"
                    obj=dict(TaskName="rest",SamplingFrequency=256)
                files[stem+".json"]=json.dumps(obj).encode()
            files["dataset_description.json"]=b'{"Name":"Fixture"}'
            files["participants.tsv"]=b"participant_id\nsub-001\nsub-002\n"
            d=self.root/"datasets"/acc
            expected={}
            for name,content in files.items():
                p=d/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(content)
                expected[name]=dict(bytes=len(content),sha256=m.hash_bytes(content))
            self.data[acc]=expected
            report["datasets"][acc]=dict(version=ver,git_commit=commit,
                files=[dict(path=k,output_bytes=v["bytes"],output_sha256=v["sha256"],materialization_status="verified") for k,v in expected.items()])
        m.write_json(self.root/"materialization_report.json",report)

    def cases(self):
        return {c["case_id"]:c for c in m.build_cases(self.root,self.data)}

    def test_plan_deterministic_and_all_controls(self):
        p,data=m.plan(self.root)
        self.assertEqual(p,m.plan(self.root)[0])
        self.assertEqual(len(p["cases"]),7)
        self.assertTrue(all(c["status"]=="planned" for c in p["cases"]))
        self.assertEqual(data,self.data)
        self.assertEqual(sum(c["kind"]=="reference" for c in p["cases"]),2)
        hetero=self.cases()["ds004796__echo_time_heterogeneity"]
        self.assertEqual(hetero["mutation"]["modified_value"],0.065)
        self.assertNotEqual(hetero["mutation"]["anchor"],hetero["peer_anchor"])

    def test_task_removal_ignores_inherited_fallback(self):
        d=self.root/"datasets"/"ds004796"
        f=d/"task-rest_bold.json"
        raw=b'{"TaskName":"rest"}'
        f.write_bytes(raw)
        self.data["ds004796"][f.name]=dict(bytes=len(raw),sha256=m.hash_bytes(raw))
        c=self.cases()["ds004796__missing_task_name"]
        self.assertEqual(c["status"],"not_eligible")
        self.assertIsNone(c["mutation"])

    def test_inheritance_respects_entities_and_scope(self):
        target="sub-001/func/sub-001_task-rest_dir-AP_bold.json"
        self.assertTrue(m.applicable_sidecar("task-rest_bold.json",target))
        self.assertTrue(m.applicable_sidecar("sub-001/sub-001_task-rest_bold.json",target))
        self.assertFalse(m.applicable_sidecar("task-rest_eeg.json",target))
        self.assertFalse(m.applicable_sidecar("task-rest_dir-PA_bold.json",target))
        self.assertFalse(m.applicable_sidecar("sub-002/sub-002_task-rest_bold.json",target))

    def test_plan_fails_when_base_changed(self):
        path=self.root/"datasets"/"ds004504"/"participants.tsv"
        path.write_text("changed")
        with self.assertRaisesRegex(ValueError,"File content changed"):
            m.plan(self.root)

    def test_grouping_applicability(self):
        cases=self.cases()
        self.assertIsNone(m.applicability(cases["ds004796__reference"],"cubids_group"))
        self.assertIsNotNone(m.applicability(cases["ds004504__reference"],"cubids_group"))
        self.assertIsNotNone(m.applicability(cases["ds004796__missing_task_name"],"cubids_group"))

    def test_mutations_exact_and_minimal(self):
        c=self.cases()["ds004504__invalid_numeric_type"]
        change=c["mutation"]
        path=self.root/"datasets"/"ds004504"/change["path"]
        obj=json.loads(path.read_bytes())
        after=json.loads(base64.b64decode(change["after_bytes_b64"]))
        self.assertEqual(after["SamplingFrequency"],"invalid_numeric_type_fixture")
        after["SamplingFrequency"]=obj["SamplingFrequency"]
        self.assertEqual(after,obj)
        self.assertEqual(m.hash_file(path),change["before_sha256"])

    def test_validator_status_and_issue_check(self):
        d=self.parent/"parse"
        d.mkdir()
        issue=dict(code="SIDECAR_KEY_REQUIRED",subCode="TaskName",location="/sub-001/eeg/x.set",severity="error")
        m.write_json(d/"report.json",dict(issues=dict(issues=[issue])))
        r=m.parse_result("bids_validator",d,16,{})
        self.assertEqual(r["severity_counts"],{"error":1})
        self.assertEqual(r["issues"][0]["location"],"sub-001/eeg/x.set")
        with self.assertRaises(ValueError):
            m.parse_result("bids_validator",d,0,{})

    def test_cubids_validation_parses_nonzero_findings_on_success(self):
        d=self.parent/"parse"
        d.mkdir()
        (d/"validation_validation.tsv").write_text("location\tcode\tissueMessage\tsubCode\tseverity\trule\n/sub-001/a\tX\tmessage\tX\terror\trule\n")
        r=m.parse_result("cubids_validate",d,0,{})
        self.assertEqual(r["severity_counts"],{"error":1})
        with self.assertRaises(ValueError):
            m.parse_result("cubids_validate",d,1,{})

    def test_comparison_subtracts_preexisting_warnings(self):
        c=self.cases()["ds004796__missing_task_name"]
        change=c["mutation"]
        old=m.normal_issue(dict(code="OTHER",severity="warning",location="/a",rule="r"))
        detected=m.normal_issue(dict(code="SIDECAR_KEY_REQUIRED",subCode="TaskName",severity="error",location=change["anchor"]))
        ref=dict(kind="validation",issues=[old])
        new=dict(kind="validation",issues=[old,detected])
        result=m.compare_result(c,new,ref)
        self.assertEqual(result["target_outcome"],"localized_expected_new_error")
        self.assertEqual(result["added_by_severity"],{"error":1})
        self.assertEqual(m.compare_result(c,new,new)["target_outcome"],"preexisting_target_issue_unscorable")

    def test_group_coverage_and_new_separation(self):
        d=self.parent/"parse"
        d.mkdir()
        c=self.cases()["ds004796__echo_time_heterogeneity"]
        a,b=c["mutation"]["anchor"],c["peer_anchor"]
        files=self.data["ds004796"]
        (d/"grouping_summary.tsv").write_text("KeyParamGroup\n1\n2\n")
        (d/"grouping_files.tsv").write_text(f"FilePath\tKeyParamGroup\tEchoTime\n/{a}\t2\t0.065\n/{b}\t1\t0.03\n")
        new=m.parse_result("cubids_group",d,0,files)
        self.assertEqual(new["nifti_grouped"],2)
        old=dict(kind="grouping", files={a:dict(group="1",echo_time="0.03"),b:dict(group="1",echo_time="0.03")},parameter_groups=1)
        self.assertTrue(m.compare_result(c,new,old)["localized_new_group_separation"])
        (d/"grouping_files.tsv").write_text(f"FilePath\tKeyParamGroup\tEchoTime\n/{a}\t2\t0.065\n")
        with self.assertRaisesRegex(ValueError,"coverage"):
            m.parse_result("cubids_group",d,0,files)

    def test_execute_job_preserves_source_and_artifacts_and_removes_copy(self):
        c=self.cases()["ds004504__missing_task_name"]
        output=self.parent/"run"
        output.mkdir()
        def fake_run(command,**_):
            work=Path(command[1])
            obj=json.loads((work/c["mutation"]["path"]).read_bytes())
            self.assertNotIn("TaskName",obj)
            dest=Path(command[-1])
            m.write_json(dest,dict(issues=dict(issues=[
                dict(code="SIDECAR_KEY_REQUIRED",subCode="TaskName",location="/"+c["mutation"]["anchor"],severity="error")])))
            return SimpleNamespace(returncode=16)
        with patch.object(m.shutil,"disk_usage",return_value=SimpleNamespace(free=100*m.RESERVE)),patch.object(m.subprocess,"run",side_effect=fake_run):
            row=m.execute_job(c,"bids_validator",self.root,self.data,output,"validator","cubids",10,dict(kind="validation",issues=[]))
        self.assertEqual(row["status"],"completed")
        self.assertEqual(row["comparison"]["target_outcome"],"localized_expected_new_error")
        self.assertFalse((output/"_single_working_copy").exists())
        self.assertTrue((output/"runs"/c["case_id"]/"bids_validator"/"execution.json").exists())
        m.verify_tree(self.root/"datasets"/"ds004504",self.data["ds004504"])

    def test_failed_job_retained_and_copy_cleanup(self):
        c=self.cases()["ds004796__reference"]
        output=self.parent/"run"
        output.mkdir()
        with patch.object(m.shutil,"disk_usage",return_value=SimpleNamespace(free=100*m.RESERVE)),patch.object(m.subprocess,"run",return_value=SimpleNamespace(returncode=1)):
            row=m.execute_job(c,"bids_validator",self.root,self.data,output,"validator","cubids",10,None)
        self.assertEqual(row["status"],"failed")
        self.assertEqual(row["return_code"],1)
        self.assertTrue((output/"runs"/c["case_id"]/"bids_validator"/"execution.json").exists())
        self.assertFalse((output/"_single_working_copy").exists())


    def test_reference_stage_preserves_all_scheduled_jobs(self):
        planned, expected = m.plan(self.root)
        output=self.parent/"reference"
        validator=self.parent/"validator"
        cubids=self.parent/"cubids"
        schema=self.parent/"schema.json"
        for path in (validator,cubids,schema):
            path.write_text("fixture")
        def fake_versions(command, **_):
            text=b"bids-validator 3.0.2" if command[0]==str(validator) else b"cubids v1.3.0"
            return SimpleNamespace(returncode=0,stdout=text,stderr=b"")
        def fake_job(c, method, *_):
            return dict(case_id=c["case_id"],accession=c["accession"],method=method,
                        status="failed" if c["accession"]=="ds004504" and method=="bids_validator" else "completed")
        versions={"cubids":"1.3.0","bids-validator-deno":"3.0.2","deno":"2.9.9"}
        with patch.object(m.platform,"platform",return_value="fixture"),patch.object(m.subprocess,"run",side_effect=fake_versions),patch.object(m,"version",side_effect=versions.__getitem__),patch.object(m,"distribution",return_value=SimpleNamespace(locate_file=lambda _:schema)),patch.object(m,"execute_job",side_effect=fake_job),patch("builtins.print"):
            rc=m.run_stage(self.root,output,planned,expected,"reference",str(validator),str(cubids),10)
        self.assertEqual(rc,1)
        index=m.read_json(output/"execution_index.json")
        self.assertTrue(index["base_unchanged"])
        self.assertEqual(len(index["jobs"]),6)
        counts=m.Counter(x["status"] for x in index["jobs"])
        self.assertEqual(counts,m.Counter(completed=4,failed=1,not_applicable=1))

    def test_fault_stage_rejects_unmatched_reference(self):
        planned, expected=m.plan(self.root)
        reference=self.parent/"reference"
        reference.mkdir()
        m.write_json(reference/"execution_index.json",dict(stage="reference",plan_sha256="wrong",base_unchanged=True,jobs=[]))
        with self.assertRaisesRegex(ValueError,"does not match"):
            m.run_stage(self.root,self.parent/"faults",planned,expected,"faults","validator","cubids",10,reference)
        self.assertFalse((self.parent/"faults").exists())


if __name__=="__main__":
    unittest.main()
