import argparse
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import materialize_external_bids_subsets_v2 as m


def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), *args], input=data,
                          capture_output=True, check=True).stdout.decode().strip()


class Response(io.BytesIO):
    status = 200

    def __init__(self, data, size):
        super().__init__(data)
        self.headers = {"Content-Length": str(size), "ETag": '"example"'}

    def geturl(self):
        return "https://s3.amazonaws.com/openneuro.org/example"


class TestMaterialization(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        p = patch.object(m.shutil, "disk_usage", return_value=SimpleNamespace(free=100*m.GIB))
        p.start()
        self.addCleanup(p.stop)

    def fixture(self):
        self.source = self.root / "snapshots"
        self.source.mkdir()
        dig = hashlib.sha256(b"hello").hexdigest()
        pins, datasets = {}, {}
        for accession in ("ds004796", "ds004504"):
            repo = self.source / accession
            repo.mkdir()
            git(repo, "init")
            git(repo, "config", "user.name", "Fixture")
            git(repo, "config", "user.email", "fixture@example.invalid")
            git(repo, "config", "core.autocrlf", "false")
            for name, data in {
                "participants.tsv": b"participant_id\nsub-1\nsub-2\nsub-3\n",
                "dataset_description.json": b'{"Name":"Fixture"}',
                "sub-1/eeg/sub-1_task-rest_eeg.json": b"{}",
                "sub-2/eeg/sub-2_task-rest_eeg.json": b"{}",
                "sub-3/eeg/sub-3_task-rest_eeg.json": b"{}",
            }.items():
                path = repo / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            git(repo, "add", ".")
            key = f"SHA256E-s5--{dig}.set"
            pointer = f"../../.git/annex/objects/x/y/{key}/{key}".encode()
            oid = git(repo, "hash-object", "-w", "--stdin", data=pointer)
            git(repo, "update-index", "--add", "--cacheinfo", "120000", oid, "sub-1/eeg/sub-1_task-rest_eeg.set")
            git(repo, "commit", "-m", "fixture")
            git(repo, "tag", "1.0.0")
            commit = git(repo, "rev-parse", "HEAD")
            pins[accession] = ("1.0.0", commit)
            selected_files = []
            for path, (mode, kind, oid) in m.tree(repo, commit).items():
                if path.startswith("sub-3/"):
                    continue
                size = int(git(repo, "cat-file", "-s", oid))
                selected_files.append(dict(path=path, mode=mode, kind=kind, oid=oid,
                                           git_blob_bytes=size,
                                           declared_content_bytes=5 if mode == "120000" else size))
            datasets[accession] = dict(status="planned", version="1.0.0", git_commit=commit,
                                      selected_subjects=[{"participant": "sub-1"}, {"participant": "sub-2"}],
                                      selected_files=selected_files,
                                      subset_declared_bytes=sum(f["declared_content_bytes"] for f in selected_files))
        p = patch.object(m, "PINS", pins)
        p.start()
        self.addCleanup(p.stop)
        totals = [d["subset_declared_bytes"] for d in datasets.values()]
        self.plan = dict(status="planned", content_retrieved=False, content_hashes_verified=False,
                         combined_planned_bytes=sum(totals),
                         estimated_peak_base_plus_one_largest_copy_bytes=sum(totals)+max(totals),
                         datasets=datasets)
        self.plan_path = self.root / "plan.json"
        self.plan_path.write_text(json.dumps(self.plan))

    def args(self, mode="preflight", confirm=False):
        return argparse.Namespace(dataset_root=self.source, plan=self.plan_path,
                                  output_root=self.root / "output", mode=mode,
                                  confirm_download=confirm, timeout_seconds=10)

    def report(self, args):
        return json.loads((args.output_root / "materialization_report.json").read_text())

    def test_participants_filter_and_duplicate_rejection(self):
        source = b"participant_id\tage\nsub-1\t50\nsub-2\t60\nsub-3\t70\n"
        self.assertEqual(m.subset_participants(source, {"sub-1", "sub-3"}),
                         b"participant_id\tage\nsub-1\t50\nsub-3\t70\n")
        with self.assertRaises(ValueError):
            m.subset_participants(source + b"sub-1\t50\n", {"sub-1", "sub-3"})

    def test_unsafe_paths(self):
        for path in ["../a", "sub-1/../a", "/a", "C:/a", "sub-1\\a", ".git/config", "a//b"]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                m.safe_path(path)

    def test_annex_pointer(self):
        h = hashlib.sha256(b"hello").hexdigest()
        key = f"SHA256E-s5--{h}.nii.gz"
        self.assertEqual(m.annex_details(f"../../.git/annex/objects/x/y/{key}/{key}".encode()), (5, h, key))
        with self.assertRaises(ValueError):
            m.annex_details(b"SHA1-s5--123")

    def test_download_content_verified(self):
        data = b"hello"
        row = dict(url="https://example.invalid/file", declared_bytes=5,
                   source_sha256=hashlib.sha256(data).hexdigest())
        with patch.object(m, "urlopen", return_value=Response(data, 5)):
            out = self.root / "recording"
            result = m.download_file(row, out, 10)
        self.assertEqual(result["output_sha256"], row["source_sha256"])
        self.assertEqual(out.read_bytes(), data)
        self.assertFalse((self.root / "recording.partial").exists())

    def test_bad_hash_never_published(self):
        row = dict(url="https://example.invalid/file", declared_bytes=5,
                   source_sha256=hashlib.sha256(b"hello").hexdigest())
        out = self.root / "recording"
        with patch.object(m, "urlopen", return_value=Response(b"other", 5)), self.assertRaisesRegex(ValueError, "Content verification failed"):
            m.download_file(row, out, 10)
        self.assertFalse(out.exists())
        self.assertEqual((self.root / "recording.partial").read_bytes(), b"other")

    def test_head_does_not_read_body(self):
        class NoRead(Response):
            def read(self, *_):
                raise AssertionError("HEAD must not read content")
        def open_head(request, **kwargs):
            self.assertEqual(request.get_method(), "HEAD")
            return NoRead(b"", 5)
        with patch.object(m, "urlopen", side_effect=open_head):
            result = m.head_file(dict(url="https://example.invalid/file", declared_bytes=5), 10)
        self.assertEqual(result["status"], "size_matched_not_content_verified")

    def test_preflight_does_not_retrieve_content(self):
        self.fixture()
        def fake_urlopen(request, **kwargs):
            self.assertEqual(request.get_method(), "HEAD")
            return Response(b"", 5)
        args = self.args()
        with patch.object(m, "urlopen", side_effect=fake_urlopen):
            self.assertEqual(m.run(args), 0)
        self.assertEqual(self.report(args)["status"], "remote_size_preflight_passed")
        self.assertFalse(self.report(args)["content_hashes_verified"])
        self.assertFalse((args.output_root / "datasets").exists())

    def test_materialize_exact_and_filter(self):
        self.fixture()
        def fake_urlopen(request, **kwargs):
            return Response(b"" if request.get_method() == "HEAD" else b"hello", 5)
        args = self.args("materialize", True)
        with patch.object(m, "urlopen", side_effect=fake_urlopen):
            self.assertEqual(m.run(args), 0)
        report = self.report(args)
        self.assertTrue(report["content_hashes_verified"])
        for accession, dataset in report["datasets"].items():
            self.assertTrue(all(r["materialization_status"] == "verified" for r in dataset["files"]))
            d = args.output_root / "datasets" / accession
            self.assertEqual((d / "participants.tsv").read_bytes(), b"participant_id\nsub-1\nsub-2\n")
            self.assertEqual((d / "sub-1/eeg/sub-1_task-rest_eeg.set").read_bytes(), b"hello")
            self.assertFalse((d / "sub-3").exists())
            self.assertTrue((self.source / accession / "participants.tsv").read_bytes().endswith(b"sub-3\n"))

    def test_plan_tampering_blocked_before_remote_calls(self):
        self.fixture()
        self.plan["datasets"]["ds004796"]["selected_files"].pop()
        self.plan_path.write_text(json.dumps(self.plan))
        args = self.args()
        with patch.object(m, "urlopen", side_effect=AssertionError("Unexpected network call")) as mocked:
            self.assertEqual(m.run(args), 1)
            mocked.assert_not_called()
        self.assertEqual(self.report(args)["status"], "failed")

    def test_download_requires_opt_in(self):
        self.fixture()
        with self.assertRaisesRegex(ValueError, "confirm-download"):
            m.run(self.args("materialize", False))
        self.assertFalse((self.root / "output").exists())

    def test_low_disk_blocks_before_network(self):
        self.fixture()
        with patch.object(m.shutil, "disk_usage", return_value=SimpleNamespace(free=m.GIB)), patch.object(m, "urlopen") as mocked:
            self.assertEqual(m.run(self.args()), 1)
            mocked.assert_not_called()

    def test_remote_length_mismatch_blocks_all_downloads(self):
        self.fixture()
        def fake_urlopen(request, **kwargs):
            self.assertEqual(request.get_method(), "HEAD")
            return Response(b"", 6)
        args = self.args("materialize", True)
        with patch.object(m, "urlopen", side_effect=fake_urlopen) as mocked:
            self.assertEqual(m.run(args), 1)
            self.assertTrue(all(c.args[0].get_method() == "HEAD" for c in mocked.call_args_list))
        self.assertFalse((args.output_root / "datasets").exists())


if __name__ == "__main__":
    unittest.main()
