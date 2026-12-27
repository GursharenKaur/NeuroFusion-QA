import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from neurofusion_qa.benchmark import generate_benchmark_jobs, run_benchmark_job
from scripts.summarize_collision_benchmark import inspect_job as old_inspect
from scripts.reconcile_legacy_benchmark_rcis_v2 import (
    FAMILIES, aggregate, compare_runs, digest, inspect_job, inspect_run, read, index_csv,
)


def csv_write(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class LegacyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "config.yaml"
        self.config.write_text("test: true\n", encoding="utf-8")
        self.design = generate_benchmark_jobs(people=[16], modalities=[2], sessions=[1],
                                             runs_per_modality=[1], severities=[0.05], seeds=[42])

    def make_run(self, name, original=False):
        root = self.root / name
        summary = root / "summary"
        summary.mkdir(parents=True)
        rows, raw, receipts = [], [], []
        for job in self.design:
            r = run_benchmark_job(job, output_root=root, config_path=self.config)
            d = Path(r.job_directory)
            row = old_inspect(d)
            rows.append(row)
            raw.append(inspect_job(d, {k: str(v) if v is not None else "" for k, v in row.items()}))
            m = read(d / "completed.json")
            receipts.append(dict(experiment_id=job.experiment_id, corruption=job.corruption,
                seed=job.seed, people=job.people, severity=job.severity,
                source_kind="corrected_C3" if job.corruption == FAMILIES[2] else "original",
                source_directory=str(d), config_sha256=m["config_sha256"],
                git_commit_file_sha256=m["output_hashes"]["git_commit.txt"],
                completed_json_sha256=digest(d/"completed.json"), artifact_hashes_valid=True))
        csv_write(summary / "benchmark_summary.csv", rows)
        (summary / "benchmark_summary.json").write_text(json.dumps(dict(completed_directories_found=6,
            jobs_summarized=6, valid_jobs=6, invalid_jobs=0, aggregate_by_corruption=aggregate(raw))), encoding="utf-8")
        if original:
            csv_write(root / "provenance_manifest.csv", receipts)
            (root / "CANONICAL_DATASET_PROVENANCE.json").write_text(json.dumps(dict(
                unique_job_count=6, jobs_per_corruption={k:1 for k in FAMILIES})), encoding="utf-8")
        return root

    def test_actual_six_family_output_replay_and_reproduction(self):
        a = inspect_run(self.make_run("a", True), original=True, expected_per_family=1)
        b = inspect_run(self.make_run("b"), original=False, expected_per_family=1)
        self.assertEqual(a["issues"], [])
        self.assertEqual(b["issues"], [])
        self.assertEqual(a["verified"], 6)
        self.assertEqual(b["verified"], 6)
        self.assertEqual(a["baseline_status_counts"], {"evaluated":5, "not_applicable":1})
        c = compare_runs(a,b)
        self.assertEqual(c["score_exact"], 6)
        self.assertEqual(c["truth_bytes_equal"], 6)

    def test_modified_artifact_rejected_and_retained(self):
        root = self.make_run("a")
        path = root / self.design[0].experiment_id / "truth.json"
        path.write_text("{}")
        r = inspect_run(root, original=False, expected_per_family=1)
        self.assertEqual(r["verified"], 5)
        self.assertEqual(r["failed"], 1)
        self.assertIn("Artifact hash mismatch", next(j["reason"] for j in r["jobs"] if j["status"]=="invalid"))

    def test_consistent_stored_score_tamper_detected_by_raw_replay(self):
        root = self.make_run("a")
        d = root / self.design[0].experiment_id
        m, v = read(d/"completed.json"), read(d/"metrics.json")
        for payload in (m, v):
            payload["detection"]["localization_true_positives"] = 999
        (d/"metrics.json").write_text(json.dumps(v))
        m["output_hashes"]["metrics.json"] = digest(d/"metrics.json")
        (d/"completed.json").write_text(json.dumps(m))
        r = inspect_run(root, original=False, expected_per_family=1)
        self.assertIn("Recomputed V1", next(j["reason"] for j in r["jobs"] if j["status"]=="invalid"))

    def test_missing_completion_not_silently_excluded(self):
        root = self.make_run("a")
        (root / self.design[0].experiment_id / "completed.json").unlink()
        r = inspect_run(root, original=False, expected_per_family=1)
        self.assertEqual(len(r["jobs"]), 6)
        self.assertEqual(r["failed"], 1)
        self.assertIn("Completion-directory inventory differs from summary CSV", r["issues"])

    def test_canonical_selection_receipt_disagreement(self):
        root = self.make_run("a", True)
        receipt = root / "provenance_manifest.csv"
        value = receipt.read_text(encoding="utf-8-sig").replace("corrected_C3", "original")
        receipt.write_text(value, encoding="utf-8")
        r = inspect_run(root, original=True, expected_per_family=1)
        self.assertEqual(r["failed"], 1)

    def test_saved_summary_numeric_drift(self):
        root = self.make_run("a")
        p = root / "summary/benchmark_summary.json"
        summary = read(p)
        summary["aggregate_by_corruption"][FAMILIES[0]]["localization_true_positives"] += 1
        p.write_text(json.dumps(summary))
        r = inspect_run(root, original=False, expected_per_family=1)
        self.assertEqual(r["verified"], 6)
        self.assertTrue(any("localization_true_positives" in issue for issue in r["issues"]))

    def test_duplicate_ids_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            index_csv([{"experiment_id":"x"}, {"experiment_id":"x"}])

    def test_score_disagreement_not_treated_as_reproduction(self):
        a = inspect_run(self.make_run("a"), original=False, expected_per_family=1)
        b = inspect_run(self.make_run("b"), original=False, expected_per_family=1)
        b["jobs"][0]["score"]["localization_true_positives"] += 1
        self.assertEqual(compare_runs(a,b)["score_exact"], 5)


if __name__ == "__main__":
    unittest.main()
