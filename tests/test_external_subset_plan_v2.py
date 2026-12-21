"""No network or dataset required; invented git pointers and tree records."""
from pathlib import Path
import importlib.util

SCRIPT=Path(__file__).resolve().parents[1]/"scripts"/"plan_external_bids_subsets_v2.py"
spec=importlib.util.spec_from_file_location("external_subset_plan",SCRIPT)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def tree_entry(path,oid,mode="100644",size=10):
    return dict(path=path,mode=mode,kind="blob",oid=oid,git_blob_bytes=size)


def pointer(n):
    return ("../../.git/annex/objects/a/b/SHA256E-s"+str(n)+"--"+"a"*64+".nii.gz/"+"SHA256E-s"+str(n)+"--"+"a"*64+".nii.gz").encode()


def test_tree_paths_and_annex_size():
    rows=m.parse_tree(b"120000 blob abc      103\tsub-01/func/sub-01_task-rest_bold.nii.gz\0")
    assert rows[0]["git_blob_bytes"]==103
    assert m.annex_details(pointer(100_000))["declared_content_bytes"]==100_000


def test_batch_blob_parsing_preserves_boundaries():
    raw=b"abc blob 3\none\ndef blob 4\ntwo\n\n"
    assert m.parse_batch(raw,["abc","def"])=={"abc":b"one","def":b"two\n"}


def test_subject_selection_keeps_complete_directories_and_uses_size_not_validation():
    entries=[tree_entry("dataset_description.json","root"),tree_entry("participants.tsv","p"),
             tree_entry("task-rest_eeg.json","json"),tree_entry("derivatives/sub-01/eeg/a.set","unwanted","120000"),
             tree_entry("sourcedata/sub-01/unwanted.txt","raw")]
    blobs={}
    for subject,size in (("sub-01",700),("sub-02",500),("sub-03",900)):
        for modality,ending in (("func","task-rest_bold.nii.gz"),("eeg","task-rest_eeg.set")):
            oid=subject+modality
            entries.append(tree_entry(f"{subject}/{modality}/{subject}_{ending}",oid,"120000",90))
            blobs[oid]=pointer(size)
        entries.append(tree_entry(f"{subject}/eeg/{subject}_task-rest_eeg.json",subject+"meta"))
    r=m.inspect_entries(entries,blobs,["eeg","func"],2,10_000)
    assert r["status"]=="planned"
    assert [x["participant"] for x in r["selected_subjects"]]==["sub-02","sub-01"]
    assert r["subset_declared_bytes"]==30+2*500+2*700+20
    assert not any(f["path"].startswith(("derivatives/","sourcedata/","sub-03/")) for f in r["selected_files"])


def test_unknown_symlink_is_not_treated_as_small_data_file():
    entries=[tree_entry("dataset_description.json","d"),tree_entry("participants.tsv","p"),
             tree_entry("sub-01/eeg/sub-01_task-rest_eeg.set","x","120000",42)]
    r=m.inspect_entries(entries,{"x":b"unresolved"},["eeg"],1,10_000)
    assert r["status"]=="blocked" and r["eligible_subject_count"]==0
    assert r["subject_sizes"][0]["unknown_size_entries"]==1


def test_storage_cap_blocks_without_silently_reducing_subject_count():
    entries=[tree_entry("dataset_description.json","d"),tree_entry("participants.tsv","p"),
             tree_entry("sub-01/eeg/sub-01_task-rest_eeg.set","x","120000"),tree_entry("sub-02/eeg/sub-02_task-rest_eeg.set","y","120000")]
    r=m.inspect_entries(entries,{"x":pointer(1000),"y":pointer(1100)},["eeg"],2,500)
    assert r["status"]=="blocked"
    assert len(r["selected_subjects"])==2
    assert "scope_exceeds_predeclared_storage_cap" in r["problems"]
