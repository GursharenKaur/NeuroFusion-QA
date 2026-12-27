"""Invented raw reports and generated small EEG workflow; not study results."""
import csv
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from report_complementary_coverage_rcis_v2 import (e4, eeg, FREEZE, E4_SCRIPT_SHA,
    external, matrix, verify_workflow_files, workflow_rows, status_counts, read, inventory_by)
from neurofusion_qa.clean_controls_v2 import digest, write_json
from test_real_eeg_workflow_v2 import fixture, SCHEMA


def build_e4(root):
    material = root / "material"
    report = dict(status="materialized_verified_subsets", content_hashes_verified=True, datasets={})
    for acc,(ver,commit) in e4.PINS.items():
        files = {}
        for p in ("sub-901", "sub-902"):
            if acc == "ds004796":
                stem = f"{p}/func/{p}_task-rest_dir-AP_bold"
                files[stem+".nii.gz"] = b"test NIfTI"
                obj = dict(TaskName="rest",EchoTime=.03,RepetitionTime=2)
            else:
                stem = f"{p}/eeg/{p}_task-eyesclosed_eeg"
                files[stem+".set"] = b"test EEG"
                obj = dict(TaskName="eyesclosed",SamplingFrequency=100)
            files[stem+".json"] = json.dumps(obj).encode()
        files["participants.tsv"] = b"participant_id\nsub-901\nsub-902\n"
        files["dataset_description.json"] = b'{"Name":"fixture"}'
        for name, data in files.items():
            path = material / "datasets" / acc / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        report["datasets"][acc] = dict(version=ver, git_commit=commit, participants=["sub-901","sub-902"],
             files=[dict(path=k,output_bytes=len(v),output_sha256=e4.hash_bytes(v),materialization_status="verified") for k,v in files.items()])
    write_json(material / "materialization_report.json",report)
    return material


def make_external_runs(root, material):
    plan, expected = e4.plan(material)
    plan_path = root / "plan.json"
    write_json(plan_path, plan)
    env = {"script_sha256":E4_SCRIPT_SHA,"bids-validator-deno":"3.0.2","deno":"2.9.9","cubids":"1.3.0",
           "validator_version":dict(return_code=0,stdout="3.0.2",executable_sha256="1"*64),
           "cubids_version":dict(return_code=0,stdout="1.3.0",executable_sha256="2"*64),
           "cubids_schema_sha256":"3"*64}
    ph = e4.hash_bytes(json.dumps(plan, sort_keys=True).encode())
    refs = {}
    roots = []
    for label, stage in (("prior","reference"),("ref","reference"),("fault","faults")):
        dest = root/label;dest.mkdir();roots.append(dest)
        jobs = []
        for c in plan["cases"]:
            if (c["kind"] == "reference") != (stage == "reference"):
                continue
            acc = c["accession"]
            for method in e4.METHODS:
                row = dict(case_id=c["case_id"], accession=acc, method=method)
                reason = e4.applicability(c, method)
                if reason:
                    jobs.append(dict(**row,status="not_applicable",reason=reason));continue
                if label == "prior":
                    jobs.append(dict(**row,status="failed" if not jobs else "scheduled"));continue
                jobdir = dest/"runs"/c["case_id"]/method
                jobdir.mkdir(parents=True)
                issues = []
                if c["kind"] in ("required_field_removal","invalid_field_type"):
                    issues = [dict(severity="error",code=c["expected"]["code"],subCode=c["mutation"]["field"],location=c["mutation"]["anchor"],rule="test")]
                if method == "bids_validator":
                    rc = 16 if issues else 0
                    write_json(jobdir/"report.json",dict(issues=dict(issues=issues),summary=dict(schemaVersion="test")))
                elif method == "cubids_validate":
                    rc = 0
                    with (jobdir/"validation_validation.tsv").open("w",newline="") as handle:
                        wr = csv.DictWriter(handle,fieldnames=["severity","code","subCode","location","rule"],delimiter="\t")
                        wr.writeheader();wr.writerows(issues)
                else:
                    rc = 0
                    files = [n for n in expected[acc] if n.endswith(".nii.gz")]
                    changed = c["mutation"]["anchor"] if c["mutation"] else None
                    (jobdir/"grouping_files.tsv").write_text("FilePath\tKeyParamGroup\tEchoTime\n"+"".join(
                        f"{f}\t{2 if f==changed else 1}\t{.065 if f==changed else .03}\n" for f in files))
                    (jobdir/"grouping_summary.tsv").write_text("KeyParamGroup\n1\n"+("2\n" if changed else ""))
                parsed=e4.parse_result(method,jobdir,rc,expected[acc])
                write_json(jobdir/"parsed.json",parsed)
                row.update(status="completed",return_code=rc,tool_seconds=.1,elapsed_seconds=.2,
                           result={k:v for k,v in parsed.items() if k not in ("issues","files")})
                if stage == "reference":
                    refs[acc,method]=parsed
                else:
                    row["comparison"]=e4.compare_result(c,parsed,refs[acc,method])
                write_json(jobdir/"execution.json",row);write_json(jobdir/"command.json",["fixture"])
                for log in ("stdout.log","stderr.log"):(jobdir/log).write_text("")
                jobs.append(row)
        write_json(dest/"execution_index.json",dict(stage=stage,plan_sha256=ph,status="failed" if label=="prior" else "finished",
            base_unchanged=label!="prior",environment=env,jobs=jobs))
    return plan_path, roots


class ComplementaryTests(unittest.TestCase):
    def test_external_recount_retains_failed_attempt_and_unsupported(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);material=build_e4(root);p,roots=make_external_runs(root,material)
            _,_,out=external(material,p,*roots)
            rows=out["rows"]
            self.assertEqual(len(rows),21)
            self.assertEqual(sum(r["applicability"]=="applicable" for r in rows),16)
            self.assertEqual(sum(r["outcome"]=="localized_expected_new_error" for r in rows),8)
            self.assertEqual(sum(r["outcome"]=="parameter_group_separation" for r in rows),1)
            self.assertEqual(out["prior_attempt"]["status_counts"],{"failed":1,"scheduled":4,"not_applicable":1})
            # Validation wrapper command success must not obscure actual findings.
            self.assertTrue(all(r["return_code"]==0 for r in rows if r["method"]=="cubids_validate"))
            mat=matrix(rows,dict(raw_projection_verified=True,rows=[dict(case="split_copy",outcome="localized_confirmed_violation")]))
            self.assertEqual(len(mat),8)
            self.assertEqual(mat[-1]["tools"]["bids_validator"]["applicability"],"not_applicable")
            self.assertEqual(mat[-1]["tools"]["bids_validator"]["execution"],"none")
            self.assertEqual(mat[-1]["tools"]["identityguard"]["execution"],"saved_workflow_audit")

    def test_external_raw_report_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);material=build_e4(root);p,roots=make_external_runs(root,material)
            raw=roots[-1]/"runs/ds004504__missing_task_name/bids_validator/report.json"
            r=read(raw);r["issues"]["issues"][0]["code"]="other";write_json(raw,r)
            with self.assertRaisesRegex(ValueError,"raw and saved parsed"):
                external(material,p,*roots)

    def test_wrong_base_or_plan_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);material=build_e4(root);p,roots=make_external_runs(root,material)
            (material/"datasets/ds004504/participants.tsv").write_text("different")
            with self.assertRaisesRegex(ValueError,"File content changed"):
                external(material,p,*roots)

    def test_matrix_rejects_unmatched_raw_projection(self):
        with self.assertRaisesRegex(ValueError,"Cannot link"):
            matrix([],dict(raw_projection_verified=False,rows=[]))

    def test_status_recount_rejects_mismatch(self):
        with self.assertRaisesRegex(ValueError,"count mismatch"):
            status_counts(dict(families_executed=list(eeg.FAMILIES),findings=[],finding_count=1,confirmed_violation_count=0,unverifiable_count=0))

    def test_duplicate_identity_rejected(self):
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            inventory_by([dict(a=1),dict(a=1)],lambda x:x["a"])

    def test_shared_workflow_recount_generated_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);material=build_e4(root);workflow=root/"workflow";workflow.mkdir()
            base,ref,events,ledger,qc_ids,value=fixture(workflow)
            # Reuse actual small invented EEG input files from fixture in the raw
            # projection and preserve its published derivative copies.
            report_path=material/"materialization_report.json";material_report=read(report_path)
            m=material_report["datasets"][eeg.ACCESSION]
            files=[]
            for r in base["acquisitions"]+ [r for r in base["derivatives"] if r["pipeline_version"]!="rcis_real_eeg_qc_1.0"]:
                kind="raw" if "acquisition_id" in r else "published_derivative"
                rid=r["acquisition_id"] if kind=="raw" else r["derivative_id"]
                fid=r["source_file_ref_id"] if kind=="raw" else r["file_ref_id"]
                name=r["source_path"] if kind=="raw" else r["derivative_path"]
                original=workflow/(r["participant_id"]+"_"+kind+".set")
                path=material/"datasets"/eeg.ACCESSION/name if kind=="raw" else workflow/"published_inputs"/name
                path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(original,path)
                sha=digest(path);size=path.stat().st_size
                if kind=="raw":
                    row=eeg.one([x for x in m["files"] if x["path"]==name],"material record")
                    row.update(output_sha256=sha,output_bytes=size)
                files.append(dict(record_id=rid,file_ref_id=fid,participant_id=r["participant_id"],kind=kind,
                                  source_sha256=sha,declared_bytes=size,path=name))
            write_json(report_path,material_report)
            _,expected=e4.read_verified(material)
            plan=dict(design="real_eeg_qc_v2",frozen_commit=FREEZE,git_commit="fixture",dataset=eeg.ACCESSION,
                version=eeg.VERSION,dataset_revision=eeg.REV,participants=m["participants"],files=files,
                materialization_report_sha256=digest(report_path))
            plan_path=root/"wf_plan.json";write_json(plan_path,plan)
            write_json(workflow/"verified_files.json",files)
            write_json(workflow/"observed_execution_events.json",events)
            cfg=workflow/"config";cfg.mkdir()
            for name in ("schema","join_policy","lineage_policy","pairing_policy"):
                source="manifest_schema_v2.json" if name=="schema" else name+"_v2.json"
                shutil.copyfile(ROOT/"config"/source,cfg/(name+".json"))
            write_json(cfg/"split_policy.json",eeg.split_policy());write_json(cfg/"metric_policy.json",eeg.metric_policy())
            refdir=workflow/"independent_reference";eeg.write_bundle(refdir,ref,SCHEMA)
            cases=[eeg.audit_case(workflow,name,t,contrib,ref_on,truth,SCHEMA,cfg,refdir)
                   for name,t,contrib,ref_on,truth in eeg.positional_controls(base,ledger,events,qc_ids)]
            summary=dict(status="completed",design=plan["design"],git_commit=plan["git_commit"],plan_sha256=digest(plan_path),cases=cases,
                         config_hashes={p.name:digest(p) for p in cfg.iterdir()},
                         reference_hashes={p.name:digest(p) for p in refdir.iterdir()},
                         observed_artifact_hashes={n:digest(workflow/n) for n in ("verified_files.json","observed_execution_events.json")})
            write_json(workflow/"summary.json",summary)
            result=workflow_rows(material,expected[eeg.ACCESSION],plan_path,workflow)
            self.assertTrue(result["raw_projection_verified"])
            self.assertEqual(len(result["rows"]),5)
            self.assertEqual(result["rows"][-1]["outcome"],"target_unverifiable")
            plan["participants"]=["sub-901","sub-999"]
            with self.assertRaisesRegex(ValueError,"different materialized cohorts"):
                verify_workflow_files(plan,material,expected[eeg.ACCESSION],workflow)


if __name__=="__main__":
    unittest.main()
