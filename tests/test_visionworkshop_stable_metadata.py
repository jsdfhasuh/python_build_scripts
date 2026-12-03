"""Read-only qualification prep fixtures (never publication or physical verification)."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare_visionworkshop_stable_metadata import PHYSICAL, prepare


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StablePreparation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.index, self.summary, self.report, self.output = [self.root / n for n in ("index", "summary", "report", "out")]
        self.build = {"build_id": "2.1.0", "app_sha": "a" * 40, "packager_sha": "c" * 40}
        self.idx = {"build": self.build, "protocol_version": 4, "core": {"version": "2.1.0", "manifest_sha256": "b" * 64},
                    "qualification": {"release": "NOT_QUALIFIED"}, "modules":[{"core_versions":{"max_exclusive":"2.2.0"}}]}
        sha = dump(self.index, self.idx)
        scope = {"build": self.build, "core_sha256": "b"*64, "module_index": {"sha256":sha, "status":"PASS"},
                 "cpu_product_fixtures": "PASS", "cases":[{"name":str(i),"status":"PASS"} for i in range(26)],
                 "core_integrity_checks":[{"status":"PASS","missing":[],"extra":[],"changed":[]} for _ in range(12)]}
        self.req = {"product":"VisionWorkshop","tag":"v2.1.0","qualification":"QUALIFIED","build":self.build,
                    "core_sha256":"b"*64,"candidate_index_sha256":sha,"product_summary_sha256":dump(self.summary,scope),
                    "physical_evidence":{}}
        for check in PHYSICAL:
            f = self.root / (check + ".json")
            self.req["physical_evidence"][check] = {"file": f.name, "status":"PASS","sha256":dump(f, {"test_fixture":check})}

    def run_gate(self):
        sha = dump(self.report, self.req)
        return prepare(self.index,self.summary,self.report,sha,self.output)

    def test_qualification_only_prepares_local_metadata_for_stable_candidate(self):
        result=self.run_gate()
        self.assertEqual(result["status"],"METADATA_PREPARED_ONLY")
        self.assertIs(result["published"],False)
        self.assertEqual(json.loads((self.output/"module-index.json").read_bytes())["qualification"]["release"],"QUALIFIED")
        self.assertFalse(result["set_latest"])

    def test_preview_gate_cannot_be_relabelled_stable(self):
        self.build["build_id"] += "+preview2"
        dump(self.index,self.idx)
        with self.assertRaisesRegex(ValueError,"dedicated Stable"):
            self.run_gate()
        self.assertFalse(self.output.exists())

    def test_missing_or_modified_physical_evidence_rejected(self):
        (self.root/"physical_power_loss_recovery.json").write_text("other")
        with self.assertRaisesRegex(ValueError,"evidence digest mismatch"):
            self.run_gate()
        self.assertFalse(self.output.exists())

    def test_different_reviewed_report_cannot_prepare_metadata(self):
        dump(self.report,self.req)
        with self.assertRaisesRegex(ValueError,"independently reviewed"):
            prepare(self.index,self.summary,self.report,"0"*64,self.output)
