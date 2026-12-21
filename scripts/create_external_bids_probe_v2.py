"""Create small synthetic MRI tool-integration cases, not biomedical data."""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(folder):
    return {p.relative_to(folder).as_posix():digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def write_json(path,obj):
    path.write_text(json.dumps(obj,indent=2,sort_keys=True)+"\n",encoding="utf-8")


def create(output):
    # Import here so the read-only planner and normal project tests do not
    # require any external-tool dependencies.
    import nibabel as nib
    import numpy as np
    output=output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    clean=output/"clean"
    clean.mkdir()
    write_json(clean/"dataset_description.json",{"Name":"IdentityGuard synthetic MRI integration probe",
                                                     "BIDSVersion":"1.10.0","DatasetType":"raw",
                                                     "Authors":["Synthetic research fixture"]})
    (clean/"README").write_text("Invented MRI volumes for external-tool integration. No biological recordings or identities.\n",encoding="utf-8")
    (clean/"participants.tsv").write_text("participant_id\nsub-001\nsub-002\nsub-003\n",encoding="utf-8")
    common={"TaskName":"rest","RepetitionTime":2.0,"EchoTime":0.03,
            "FlipAngle":70.0,"MagneticFieldStrength":3.0,"PhaseEncodingDirection":"j",
            "TotalReadoutTime":0.04}
    affine=np.diag([2.0,2.0,2.0,1.0])
    rng=np.random.default_rng(20261221)
    for subject in ("sub-001","sub-002","sub-003"):
        anat=clean/subject/"anat";func=clean/subject/"func"
        anat.mkdir(parents=True);func.mkdir()
        img=nib.Nifti1Image(rng.integers(1,200,size=(8,8,8),dtype=np.int16),affine)
        img.header.set_xyzt_units("mm")
        img.set_qform(affine,code=1);img.set_sform(affine,code=1)
        nib.save(img,anat/(subject+"_T1w.nii.gz"))
        write_json(anat/(subject+"_T1w.json"),{"MagneticFieldStrength":3.0})
        for run in (1,2):
            stem=f"{subject}_task-rest_run-{run}_bold"
            img=nib.Nifti1Image(rng.integers(1,100,size=(8,8,8,12),dtype=np.int16),affine)
            img.header.set_xyzt_units("mm","sec")
            img.header.set_zooms((2.0,2.0,2.0,2.0))
            img.set_qform(affine,code=1);img.set_sform(affine,code=1)
            nib.save(img,func/(stem+".nii.gz"))
            write_json(func/(stem+".json"),common)
    initial=snapshot(clean)
    target="sub-003/func/sub-003_task-rest_run-1_bold.json"
    cases=[dict(case_id="clean",kind="candidate_clean_control_before_validation",expected="No intentionally injected BIDS fault",
                mutations=[],file_sha256=initial)]
    for name,field,value,expected,kind in (
        ("missing_task_name","TaskName",None,"Missing required TaskName for a functional acquisition",
         "injected_BIDS_metadata_fault"),
        ("echo_time_heterogeneity","EchoTime",0.065,"Valid parameter variation; grouping may distinguish this acquisition",
         "valid_heterogeneity_negative_control"),
    ):
        dest=output/name
        shutil.copytree(clean,dest)
        meta=json.loads((dest/target).read_bytes());before=meta[field]
        if value is None:
            del meta[field]
        else:
            meta[field]=value
        write_json(dest/target,meta)
        h=snapshot(dest)
        if set(h)!=set(initial) or [k for k in h if h[k]!=initial[k]]!=[target]:
            raise RuntimeError("Unexpected mutation extent")
        cases.append(dict(case_id=name,kind=kind,expected=expected,
                          mutations=[dict(path=target,field=field,before=before,after=value)],file_sha256=h))
    if snapshot(clean)!=initial:
        raise RuntimeError("Original synthetic control changed")
    plan=dict(plan_version="1.0",scope="external_tool_smoke_only",synthetic=True,seed=20261221,
              cases=cases,notes=["No clinical data or predictions", "No formal research result until tools have run"])
    write_json(output/"probe_index.json",plan)
    print(json.dumps({"cases":len(cases),"raw_subject_count":3,"nifti_files_per_case":9,
                      "copied_dataset_bytes":sum(p.stat().st_size for p in output.rglob("*") if p.is_file()),
                      "output":str(output)},indent=2))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output-root",type=Path,required=True)
    a=p.parse_args()
    create(a.output_root)


if __name__=="__main__":
    main()
