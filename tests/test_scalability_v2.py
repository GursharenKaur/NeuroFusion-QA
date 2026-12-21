"""E6 harness tests; they do not constitute formal performance measurements."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import run_scalability_v2 as e6


class ScalabilityTests(unittest.TestCase):
    def test_design(self):
        targets=[100,1000,10000,100000,1000000]
        self.assertEqual([e6.row_count(e6.participant_count(t)) for t in targets],
                         [179,991,10010,99997,1000012])

    def test_memory_guard_blocks_without_spawning(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(e6,"memory",return_value={"available_bytes":100*e6.MIB}):
                with patch.object(e6.subprocess,"Popen") as spawn:
                    r=e6.bounded_call(["unused"],Path(tmp),1,200*e6.MIB,500*e6.MIB)
                    self.assertEqual(r["status"],"blocked")
                    spawn.assert_not_called()

    def test_full_fixture_and_cli_parity(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            case=root/"case"
            build=root/"build.json"
            measurement=root/"measurement.json"
            e6.build_worker(100,case,build)
            e6.audit_worker(case,measurement,build)
            report=json.loads(measurement.read_bytes())
            self.assertEqual(report["status"],"completed")
            self.assertEqual(report["actual_records"],179)
            self.assertEqual(report["families_executed"],list(e6.FAMILIES))
            self.assertGreater(report["peak_process_rss_bytes"],0)
            self.assertGreater(report["core_audit_seconds"],0)
            self.assertEqual(set(report["family_seconds"]),set(e6.FAMILIES))
            inp=case/"audit_inputs"
            cmd=[sys.executable,"-m","neurofusion_qa.audit_v2",
                 "--manifest-dir",str(case/"candidate"),
                 "--schema",str(e6.CONFIG/"manifest_schema_v2.json"),
                 "--join-policy",str(e6.CONFIG/"join_policy_v2.json"),
                 "--lineage-policy",str(e6.CONFIG/"lineage_policy_v2.json"),
                 "--pairing-policy",str(inp/"pairing_policy.json"),
                 "--pairing-evidence",str(inp/"pairing_evidence.json"),
                 "--pairing-review",str(inp/"pairing_review.json"),
                 "--split-policy",str(inp/"split_policy.json"),
                 "--metric-policy",str(inp/"metric_policy.json"),
                 "--metric-reference-dir",str(case/"reference"),
                 "--prediction-membership",str(inp/"prediction_membership.tsv"),
                 "--output",str(root/"cli.json"),"--summary-only"]
            subprocess.run(cmd,cwd=ROOT,check=True,capture_output=True)
            cli=json.loads((root/"cli.json").read_bytes())
            findings=[json.loads(x) for x in (root/"findings.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(cli["findings"],findings)
            self.assertEqual(cli["findings_by_status"],report["status_counts"])
            self.assertEqual(e6.sha(root/"findings.jsonl"),report["findings_sha256"])
            # Artifact tampering is rejected before audit.
            with (case/"candidate/participants.tsv").open("ab") as f:
                f.write(b"tampered")
            with self.assertRaisesRegex(ValueError,"Artifact hash mismatch"):
                e6.audit_worker(case,root/"tampered.json",build)

    def test_aggregate_retains_unattempted(self):
        jobs=[dict(target_records=100,repetition=1,status="not_attempted"),
              dict(target_records=100,repetition=2,status="bounded_stop")]
        result=e6.aggregate(jobs)[0]
        self.assertEqual(result["planned"],2)
        self.assertEqual(result["completed"],0)
        self.assertNotIn("core_audit_seconds",result)


if __name__=="__main__":
    unittest.main()
