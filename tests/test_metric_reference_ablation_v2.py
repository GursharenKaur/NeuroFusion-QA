"""Development-only regression tests for the additive A3 harness."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest

from neurofusion_qa.clean_controls_v2 import build_control, digest, write_json
from neurofusion_qa.denominator_v2 import audit_denominator_v2, parse_metric_policy
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_metric_reference_ablation_v2 import (compare_original, report, project_truth, transitions,
                                               summarize, check_plan, FREEZE)


def fixture():
    schema = json.loads((ROOT / "config/manifest_schema_v2.json").read_bytes())
    c = build_control(10, "repeated_acquisitions", 45, schema)
    tables = c["tables"]
    ref = deepcopy({k: tables[k] for k in ("participants", "acquisitions", "derivatives", "splits")})
    return tables, parse_metric_policy(c["metric_policy"]), ref, c["predictions"]


def paired(t, p, r, preds):
    before = deepcopy((t, p, r, preds))
    a = report(audit_denominator_v2(t, p, r, preds))
    b = report(audit_denominator_v2(t, p, None, preds))
    if (t, p, r, preds) != before:
        raise AssertionError("Audit changed candidate, policy, reference or predictions")
    return a, b, transitions(a, b)


class ReferenceAblationTest(unittest.TestCase):
    def test_clean_abstention(self):
        a, b, changes = paired(*fixture())
        self.assertEqual(a["confirmed_violation_count"], 0)
        self.assertEqual(b["confirmed_violation_count"], 0)
        self.assertEqual(len(changes), 12)
        self.assertTrue(all(t["full_status"] == "valid_relationship" and
                            t["withheld_status"] == "unverifiable" for t in changes))

    def test_count_conflict_survives(self):
        t, p, r, preds = fixture()
        row = t["metric_summary"][0]
        row["reported_denominator"] = str(int(row["reported_denominator"]) + 1)
        a, b, changes = paired(t, p, r, preds)
        self.assertEqual((a["confirmed_violation_count"], b["confirmed_violation_count"]), (1, 1))
        self.assertEqual(sum(x["withheld_status"] == "confirmed_violation" for x in changes), 1)

    def test_coordinated_omission_loses_confirmation_and_missing_sample(self):
        t, p, r, preds = fixture()
        row = next(x for x in t["metric_population"] if x["aggregation_level"] == "participant" and x["inclusion_status"] == "included")
        sample = row["sample_id"]
        t["metric_population"].remove(row)
        pred = next(x for x in preds if x["sample_id"] == sample and x["population_id"] == "synthetic_participant")
        preds.remove(pred)
        summary = next(x for x in t["metric_summary"] if x["metric_id"] == pred["metric_id"])
        summary["reported_denominator"] = str(int(summary["reported_denominator"]) - 1)
        a, b, changes = paired(t, p, r, preds)
        self.assertEqual((a["confirmed_violation_count"], b["confirmed_violation_count"]), (3, 0))
        losses = [x for x in changes if x["full_status"] == "confirmed_violation"]
        self.assertTrue(all(x["withheld_status"] == "unverifiable" for x in losses))
        self.assertEqual(sum(x["lost_missing_sample_ids"] == [sample] for x in losses), 3)

    def test_original_reproduction_gate(self):
        a, _, _ = paired(*fixture())
        hashes = {"metric_policy_sha256": "p", "metric_reference_manifest_hashes": {"splits.tsv": "r"},
                  "prediction_membership_sha256": "m"}
        original = {**deepcopy(a), **hashes}
        original["findings"].reverse()
        compare_original(a, original, hashes)
        original["findings"][0]["message"] = "modified"
        with self.assertRaisesRegex(ValueError, "exactly reproduce"):
            compare_original(a, original, hashes)
        original = {**a, **hashes, "prediction_membership_sha256": "wrong"}
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            compare_original(a, original, hashes)

    def test_truth_projection_does_not_change_full_oracle(self):
        truth = dict(families_required=["I1", "I6"], expected_findings=[
            {"invariant": "I1", "status": "confirmed_violation"},
            {"invariant": "I6", "status": "confirmed_violation"}],
            negative_units=[{"invariant": "I1"}, {"invariant": "I6"}],
            unverifiable_expected_complete=True)
        before = deepcopy(truth)
        full, no_ref = project_truth(truth), project_truth(truth, True)
        self.assertEqual(full["expected_findings"], no_ref["expected_findings"])
        self.assertEqual(full["families_required"], ["I6"])
        self.assertEqual(len(full["negative_units"]), 1)
        self.assertTrue(full["unverifiable_expected_complete"])
        self.assertFalse(no_ref["unverifiable_expected_complete"])
        self.assertEqual(truth, before)

    def test_mismatched_identity_and_duplicate_context_rejected(self):
        a, b, _ = paired(*fixture())
        b["findings"].pop()
        with self.assertRaisesRegex(ValueError, "context population"):
            transitions(a, b)
        a["findings"].append(a["findings"][0])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            transitions(a, b)

    def test_failed_pairs_retained_not_scored(self):
        summary = summarize([dict(benchmark="E5", corruption_family="clean", dataset="synthetic_fixture",
                                  status="failed")])["overall"]
        self.assertEqual((summary["scheduled"], summary["verified"], summary["failed"]), (1, 0, 1))
        self.assertIsNone(summary["full_reference"]["decided_fraction"])
        self.assertIsNone(summary["reference_withheld"]["record_localization"]["recall_relative_to_full_evidence_oracle"])

    def test_plan_bindings(self):
        with tempfile.TemporaryDirectory() as path:
            bundle = Path(path)
            gp, ip = bundle / "generation_index.json", bundle / "jobs_index.json"
            job = dict(experiment_id="x", corruption_family="clean")
            write_json(gp, dict(plan_version="1.0", mode="development", jobs=[job]))
            index = dict(index_version="1.0", mode="development", generation_index_sha256=digest(gp), jobs=[job])
            write_json(ip, index)
            check_plan("E2", bundle, ip, "development")
            with self.assertRaisesRegex(ValueError, "mixed"):
                check_plan("E2", bundle, ip, "formal")
            index["generation_index_sha256"] = "wrong"
            write_json(ip, index)
            with self.assertRaisesRegex(ValueError, "not bound"):
                check_plan("E2", bundle, ip, "development")
            index["generation_index_sha256"] = digest(gp)
            index["jobs"].append(job)
            write_json(ip, index)
            with self.assertRaisesRegex(ValueError, "duplicate"):
                check_plan("E2", bundle, ip, "development")


if __name__ == "__main__":
    unittest.main()
