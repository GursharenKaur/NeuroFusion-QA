"""Development tests on invented arrays and manifests, not real EEG findings."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

import numpy as np
from scipy.io import savemat

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from run_real_eeg_workflow_v2 import (eeg_measure, metric_from_events, planned_reference,
    split_policy,metric_policy,new_row,add_qc_derivative,membership,positional_controls,audit_case,
    write_bundle,check_control,NS,VERSION,ORIGIN)
from neurofusion_qa.clean_controls_v2 import digest,write_json
from neurofusion_qa.manifest_v2 import load_schema,validate_reference_integrity
from neurofusion_qa.identity_v2 import stable_id

SCHEMA=load_schema(ROOT/"config/manifest_schema_v2.json")


def fixture(out):
    t={k:[] for k in SCHEMA["tables"]};reg=stable_id(NS,VERSION)
    t["dataset_registry"].append(new_row(SCHEMA,"dataset_registry",dataset_record_id=reg,accession="ds004504",dataset_namespace=NS,dataset_version=VERSION))
    files=[];events=[];qc_ids={};measurements={}
    for i,p in enumerate(("sub-901","sub-902")):
        owner=stable_id(NS,VERSION,p)
        common=dict(dataset_namespace=NS,dataset_version=VERSION,dataset_record_id=reg,participant_id=p)
        t["participants"].append(new_row(SCHEMA,"participants",**common,version_record_key=owner,dataset_participant_key=stable_id(NS,p)))
        for kind in ("raw","published_derivative"):
            path=f"{p}/eeg/{p}_task-eyesclosed_eeg.set"
            if kind!="raw":path="derivatives/"+path
            rid=stable_id(NS,VERSION,path);fid=stable_id(NS,VERSION,path,"file")
            local=out/(p+"_"+kind+".set")
            savemat(local,dict(EEG=dict(data=np.array([[1.,2.,np.nan],[3.,4.,5.]]),nbchan=2,pnts=3,trials=1,srate=100)))
            sha=digest(local)
            t["file_references"].append(new_row(SCHEMA,"file_references",dataset_namespace=NS,dataset_version=VERSION,
                dataset_record_id=reg,file_ref_id=fid,file_path=path,hash_algorithm="SHA256",declared_content_hash=sha,
                verified_content_hash=sha,content_verification_status="verified",file_roles="[]"))
            if kind=="raw":
                t["acquisitions"].append(new_row(SCHEMA,"acquisitions",**common,participant_record_key=owner,
                    acquisition_id=rid,source_file_ref_id=fid,source_path=path,source_hash=sha,source_hash_status="verified",
                    modality="EEG",task="eyesclosed",datatype="eeg"))
                t["acquisition_files"].append(dict(acquisition_id=rid,file_ref_id=fid,file_role="anchor"))
            else:
                t["derivatives"].append(new_row(SCHEMA,"derivatives",**common,participant_record_key=owner,
                    derivative_id=rid,file_ref_id=fid,derivative_path=path,derivative_hash=sha,derivative_hash_status="verified",
                    declared_parent_ids="[]",parent_source_ids="[]",candidate_parent_ids=json.dumps([stable_id(NS,VERSION,path.removeprefix("derivatives/"))])))
            entry=dict(record_id=rid,file_ref_id=fid,owner=owner,participant_id=p,kind=kind,source_sha256=sha,path=path)
            files.append(entry)
            measurements[rid]=eeg_measure(local)
    plan=dict(files=files,folds=[dict(fold="0",evaluation_participant="sub-901",reference_participant="sub-902"),
                                dict(fold="1",evaluation_participant="sub-902",reference_participant="sub-901")])
    ref=planned_reference(t,plan)
    for x in files:
        dest=out/(x["participant_id"]+"_"+x["kind"]+"_qc.json")
        write_json(dest,dict(input_sha256=x["source_sha256"],**measurements[x["record_id"]]))
        qc_ids[x["record_id"]]=add_qc_derivative(t,SCHEMA,x,dest,out)
        measurements[x["record_id"]]["qc_sha256"]=digest(dest)
    for fold in plan["folds"]:
        for role in ("reference","evaluation"):
            p=fold[role+"_participant"]
            selected=[x for x in files if x["participant_id"]==p];owner=selected[0]["owner"]
            t["splits"].append(membership(owner,fold["fold"],role))
            for x in selected:
                rid=x["record_id"]
                events.append(dict(**x,role=role,fold=fold["fold"],**measurements[rid]))
                t["splits"].append(membership(owner,fold["fold"],role,aid=rid if x["kind"]=="raw" else "",
                                               did=rid if x["kind"]!="raw" else ""))
                t["splits"].append(membership(owner,fold["fold"],role,did=qc_ids[rid]))
    t["metric_population"],t["metric_summary"],ledger,value=metric_from_events(events)
    return t,ref,events,ledger,qc_ids,value


class EEGWorkflowTest(unittest.TestCase):
    def test_real_numeric_reader_on_invented_embedded_array(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fixture.set"
            savemat(p,dict(EEG=dict(data=np.array([[1,2,np.nan],[3,4,5]]),nbchan=2,pnts=3,trials=1,srate=100)))
            # scipy's savemat does not append .mat when passed a Path.
            result=eeg_measure(p)
            self.assertEqual(result["total_numeric_samples"],6)
            self.assertEqual(result["finite_numeric_samples"],5)
            self.assertAlmostEqual(result["finite_sample_fraction"],5/6)

    def test_external_payload_not_counted_as_numeric_data(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"fixture.set";savemat(p,dict(EEG=dict(data="fake.fdt",nbchan=2,pnts=3,trials=1,srate=100)))
            with self.assertRaisesRegex(ValueError,"non-embedded"):eeg_measure(p)

    def test_observed_population_not_prediction(self):
        with tempfile.TemporaryDirectory() as d:
            t,ref,events,ledger,qc_ids,value=fixture(Path(d))
            self.assertEqual(len(ledger),2)
            self.assertEqual(value["denominator"],2)
            self.assertTrue(all(r["evidence_origin"]==ORIGIN for r in ledger))
            self.assertAlmostEqual(value["mean_fraction"],5/6)
            self.assertEqual(len(ref["derivatives"]),2)
            self.assertEqual(len(t["derivatives"]),6)
            self.assertEqual(validate_reference_integrity(t,SCHEMA),[])

    def test_duplicate_or_invalid_actual_contribution_rejected(self):
        events=[dict(role="evaluation",kind="published_derivative",record_id="r",owner="o",fold="0",
                     finite_sample_fraction=1.,qc_sha256="x")]
        with self.assertRaisesRegex(ValueError,"unique"):metric_from_events(events+events)
        events[0]["finite_sample_fraction"]=1.1
        with self.assertRaisesRegex(ValueError,"Invalid observed"):metric_from_events(events)

    def test_controls_do_not_mutate_observed_or_reference(self):
        with tempfile.TemporaryDirectory() as d:
            t,ref,events,ledger,qc_ids,value=fixture(Path(d))
            snapshot=deepcopy((t,ref,events,ledger))
            cases=positional_controls(t,ledger,events,qc_ids)
            self.assertEqual(len(cases),5)
            self.assertEqual(snapshot,(t,ref,events,ledger))
            self.assertEqual(len(cases[3][1]["metric_population"]),1)
            self.assertFalse(cases[4][3])

    def test_frozen_full_workflow_control_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            t,ref,events,ledger,qc_ids,value=fixture(out)
            cfg=out/"config";cfg.mkdir()
            for name in ("schema","join_policy","lineage_policy","pairing_policy"):
                source="manifest_schema_v2.json" if name=="schema" else name+"_v2.json"
                shutil.copyfile(ROOT/"config"/source,cfg/(name+".json"))
            write_json(cfg/"split_policy.json",split_policy());write_json(cfg/"metric_policy.json",metric_policy())
            refdir=out/"ref";write_bundle(refdir,ref,SCHEMA)
            results=[audit_case(out,name,cand,contrib,with_ref,truth,SCHEMA,cfg,refdir)
                     for name,cand,contrib,with_ref,truth in positional_controls(t,ledger,events,qc_ids)]
            self.assertIsNone(results[0]["expected_control_observed"])
            self.assertTrue(all(r["expected_control_observed"] for r in results[1:]))
            self.assertEqual(results[0]["status_counts"]["I6"]["valid_relationship"],3)
            self.assertEqual(results[0]["status_counts"]["I3"]["not_applicable"],1)
            self.assertGreater(results[0]["status_counts"]["I4"]["unverifiable"],0)
            self.assertEqual(results[0]["status_counts"]["I4"]["confirmed_violation"],0)


if __name__=="__main__":
    unittest.main()
