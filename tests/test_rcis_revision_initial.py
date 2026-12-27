"""Additive development tests; not formal research results."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from neurofusion_qa.clean_controls_v2 import build_control, design
from neurofusion_qa.identity_v2 import audit_identity_v2, stable_id
from neurofusion_qa.relational_baseline_v2 import evaluate as original
from neurofusion_qa.relational_baseline_enhanced_v2 import evaluate
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from report_assessment_status_v2 import report_counts, summarize, collect, sha256, mutation_metadata
from run_reviewed_pairing_coverage_v2 import expected_status, masked_evidence, score
from neurofusion_qa.pairing_v2 import IdentityEvidence, parse_pairing_policy


def read(name):
    return json.loads((ROOT / "config" / name).read_bytes())


SCHEMA = read("manifest_schema_v2.json")
JOIN = read("join_policy_v2.json")


def run(c, method=evaluate):
    return method(c["tables"], SCHEMA, JOIN, c["pairing_policy"],
                  c["split_policy"], c["metric_policy"], c["predictions"])


class CanonicalComparatorTest(unittest.TestCase):
    def test_clean_development_profiles(self):
        for n, profile, seed in design(read("benchmark_protocol_v2.json"), "development"):
            with self.subTest(profile=profile):
                c = build_control(n, profile, seed, SCHEMA)
                self.assertEqual(run(c)["constraint_finding_count"], 0)
                self.assertEqual(run(c, original)["constraint_finding_count"], 0)

    def test_collision_scoped_and_not_mutating(self):
        c = build_control(8, "balanced_multimodal", 41, SCHEMA)
        rows = c["tables"]["participants"]
        first = rows[0]
        # Explicitly create two new distinct raw labels with equivalent canonical keys.
        for label in ("sub-00999999", "sub-999999"):
            r = deepcopy(first)
            r.update(participant_id=label,
                     dataset_participant_key=stable_id(r["dataset_namespace"], label),
                     version_record_key=stable_id(r["dataset_namespace"], r["dataset_version"], label))
            rows.append(r)
        before = deepcopy(c)
        old = run(c, original)
        new = run(c)
        actual = [f for f in new["findings"] if f["rule_id"] == "canonical_alternate_key_collision"]
        expected = [f for f in audit_identity_v2(c["tables"]) if f.rule_id == "I1.canonicalization_collision"]
        self.assertEqual([tuple(f["row_indices"]) for f in actual], [f.row_indices for f in expected])
        self.assertEqual(len(actual), 1)
        self.assertEqual(new["constraint_finding_count"], old["constraint_finding_count"] + 1)
        self.assertEqual(c, before)
        self.assertIn("canonicalisation_algorithm_and_persistent_identity_resolution",
                      run(c, original)["unsupported_checks"])

    def test_different_versions_and_scopes(self):
        c = build_control(8, "balanced_multimodal", 41, SCHEMA)
        rows = c["tables"]["participants"]
        first = rows[0]
        for label, ns, version in (("sub-000999999", first["dataset_namespace"], first["dataset_version"]),
                                   ("sub-999999", first["dataset_namespace"], "other-version"),
                                   ("SUB_999999", "another-namespace", first["dataset_version"])):
            r = deepcopy(first)
            r.update(participant_id=label, dataset_namespace=ns, dataset_version=version,
                     dataset_participant_key=stable_id(ns, label), version_record_key=stable_id(ns, version, label))
            rows.append(r)
        self.assertFalse(any(f["rule_id"] == "canonical_alternate_key_collision" for f in run(c)["findings"]))


class AssessmentReporterTest(unittest.TestCase):
    def report(self):
        fs = [{"invariant":"I3", "status":"unverifiable"},
              {"invariant":"I3", "status":"valid_relationship"},
              {"invariant":"I4", "status":"not_applicable"},
              {"invariant":"I5", "status":"confirmed_violation"}]
        return dict(findings=fs, finding_count=4, confirmed_violation_count=1, unverifiable_count=1,
                    findings_by_status={"unverifiable":1,"valid_relationship":1,"not_applicable":1,"confirmed_violation":1},
                    findings_by_family_and_status={"I3":{"unverifiable":1,"valid_relationship":1},
                                                 "I4":{"not_applicable":1},"I5":{"confirmed_violation":1}})

    def test_na_excluded_and_zero_denominator(self):
        counts = report_counts(self.report())
        self.assertEqual(summarize(counts["I3"])["unverifiable_fraction"], .5)
        self.assertIsNone(summarize(counts["I4"])["unverifiable_fraction"])
        self.assertIsNone(summarize(counts["I1"])["unverifiable_fraction"])

    def test_mismatched_summary_rejected(self):
        report = self.report()
        report["finding_count"] += 1
        with self.assertRaises(ValueError):
            report_counts(report)

    def test_e5_legacy_edit_time_coordinates(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ap, tp, ip = (root / n for n in ("audit.json","truth.json","index.json"))
            ap.write_text(json.dumps(self.report()))
            mutations = [
                dict(table="metric_summary", row=0, field="reported_denominator", before="4", after="3"),
                dict(table="metric_population", row=1, before={"sample_id":"x"}, after=None),
                dict(table="metric_population", row=1, field="included", before="false", after="true"),
            ]
            tp.write_text(json.dumps(dict(experiment_id="demo",dataset="synthetic_fixture",
                                          corruption_family="C5_C6",mutations=mutations)))
            j = dict(experiment_id="demo",dataset="synthetic_fixture",corruption_family="C5_C6",
                     execution_status="completed",truth_path=str(tp),truth_sha256=sha256(tp),
                     audit_path=str(ap),audit_sha256=sha256(ap))
            ip.write_text(json.dumps(dict(jobs=[j])))
            result = collect([("E5",ip)])
            self.assertEqual(result["verified"],1)
            row = result["jobs"][0]
            self.assertEqual(row["mutation_operations"],3)
            self.assertEqual(row["edit_time_coordinate_count"],2)
            self.assertIsNone(row["mutated_rows"])
            self.assertEqual(row["mutation_coordinate_unit"],"edit_time_table_row")
            self.assertEqual(row["total"]["applicable_emitted_findings"],3)
            self.assertEqual(result["benchmark_verification"]["E5"]["verified"],1)

    def test_reject_mixed_mutation_coordinate_layout(self):
        with self.assertRaises(ValueError):
            mutation_metadata([dict(table="pairings",row_index=0),dict(table="pairings",row=0)])
        with self.assertRaises(ValueError):
            mutation_metadata([dict(table="pairings",row_index=-1)])
        self.assertEqual(mutation_metadata([dict(table="pairings",row_index=2)] )["mutated_rows"],1)

    def test_hash_verified_groups_and_failure_retention(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            ap, tp, ip = (root / n for n in ("audit.json","truth.json","index.json"))
            ap.write_text(json.dumps(self.report()))
            tp.write_text(json.dumps(dict(experiment_id="demo",dataset="ds",corruption_family="C4",
                                          requested_severity=.05, mutations=[dict(table="pairings",row_index=1)])))
            j = dict(experiment_id="demo",dataset="ds",corruption_family="C4",
                     execution_status="completed",truth_path=str(tp),truth_sha256=sha256(tp),
                     audit_path=str(ap),audit_sha256=sha256(ap))
            ip.write_text(json.dumps(dict(jobs=[j,dict(j,experiment_id="failed",execution_status="failed")])))
            result = collect([("E3B",ip)])
            self.assertEqual((result["scheduled"],result["verified"]),(2,1))
            group = next(g for g in result["groups"] if g["invariant"]=="ALL" and g["dataset"] is None)
            self.assertEqual(group["applicable_emitted_findings"],3)
            self.assertAlmostEqual(group["unverifiable_fraction"],1/3)
            ap.write_text("{}")
            self.assertEqual(collect([("E3B",ip)])["verified"],0)


class PairingAvailabilityTest(unittest.TestCase):
    def test_confirmation_and_abstention_by_side(self):
        self.assertEqual(expected_status(False, True, True), "valid_relationship")
        self.assertEqual(expected_status(True, True, True), "confirmed_violation")
        self.assertEqual(expected_status(False, False, False), "unverifiable")
        self.assertEqual(expected_status(True, False, False), "unverifiable")
        self.assertEqual(expected_status(True, True, False), "unverifiable")
        self.assertEqual(expected_status(True, False, True), "confirmed_violation")
        self.assertEqual(expected_status(False, False, True), "unverifiable")

    def test_frozen_i3_partial_availability_synthetic_only(self):
        c = build_control(8, "balanced_multimodal", 41, SCHEMA)
        t = c["tables"]
        pairs = t["pairings"]
        i,j = next((i,j) for i,a in enumerate(pairs) for j,b in enumerate(pairs)
                   if i<j and a["task"]==b["task"] and a["mri_direction"]==b["mri_direction"]
                   and a["participant_record_key"]!=b["participant_record_key"])
        assertions = {a["acquisition_id"]:a for a in c["pairing_evidence"]["assertions"]}
        e = IdentityEvidence(assertions, frozenset(a["assertion_id"] for a in assertions.values()),
                             "synthetic-test", "synthetic-test")
        policy = parse_pairing_policy(c["pairing_policy"])
        corrupt=deepcopy(t)
        pp=corrupt["pairings"]
        pp[i]["right_acquisition_id"],pp[j]["right_acquisition_id"]=pp[j]["right_acquisition_id"],pp[i]["right_acquisition_id"]
        k={i,j}
        r=score(t,policy,e,k,set(),e.approved_ids)
        self.assertEqual(r["observed_counts"]["valid_relationship"],2)
        r=score(corrupt,policy,e,k,k,e.approved_ids)
        self.assertEqual(r["observed_counts"]["confirmed_violation"],2)
        r=score(corrupt,policy,e,k,k,set())
        self.assertEqual(r["observed_counts"]["unverifiable"],2)
        available={assertions[pp[i]["right_acquisition_id"]]["assertion_id"]}
        r=score(corrupt,policy,e,k,k,available)
        self.assertEqual(r["observed_counts"]["confirmed_violation"],1)
        self.assertEqual(r["observed_counts"]["unverifiable"],1)
        self.assertEqual(r["correct_statuses"],2)

    def test_mask_never_approves_unreviewed_evidence(self):
        e = IdentityEvidence({"a":{"assertion_id":"one"}, "b":{"assertion_id":"two"}},
                             frozenset({"one"}), "original", "review")
        self.assertEqual(masked_evidence(e, {"one"}).assertions, {"a":{"assertion_id":"one"}})
        self.assertEqual(masked_evidence(e, set()).assertions, {})
        with self.assertRaises(ValueError):
            masked_evidence(e, {"two"})
        self.assertEqual(len(e.assertions), 2)


if __name__ == "__main__":
    unittest.main()
