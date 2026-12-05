import re
import unittest
from pathlib import Path
import yaml

P=Path(".github/workflows/windows-package-mainline-v2.yml")
RAW=P.read_text(encoding="utf-8")
WF=yaml.load(RAW,Loader=yaml.BaseLoader)
WIN=WF["jobs"]["windows"]

class RoutedPackagerContract(unittest.TestCase):
    def test_target_modes_and_conflict(self):
        modes=WF["on"]["workflow_call"]["inputs"]
        self.assertEqual(modes["designer_only"]["default"],"false")
        self.assertEqual(modes["runtime_only"]["default"],"false")
        self.assertEqual(WIN["needs"],"validate_selection")
        gate = WF["jobs"]["validate_selection"]["steps"][0]
        self.assertEqual(gate["env"], {"DESIGNER":"${{ inputs.designer_only }}", "RUNTIME":"${{ inputs.runtime_only }}"})
        self.assertEqual(gate["run"], 'test "$DESIGNER" != "$RUNTIME"')
        self.assertEqual(WIN["strategy"]["matrix"]["target"],
                         "${{ fromJSON(inputs.designer_only && '[\"emo-master\"]' || '[\"emo-master-runtime\"]') }}")

    def test_exact_candidate_caller_paths_and_actor(self):
        cond=WIN["if"]
        self.assertNotIn("refs/heads/",cond)
        self.assertNotIn("github.event_name == 'push'",cond)
        self.assertIn("github.event_name == 'workflow_dispatch'",cond)
        for path in ("dispatch-runtime-windows-candidate.yml",
                     "dispatch-windows-package-candidate.yml"):
            self.assertIn(path,cond)
        for tag, pin in (("ci-worker-native-runtime-buildonly-ssh-v2", "EMO_CI_NATIVE_RUNTIME_BUILDONLY_WORKER_SHA"),
                         ("ci-worker-native-designer-validation-ssh-v2", "EMO_CI_NATIVE_DESIGNER_VALIDATION_WORKER_SHA")):
            self.assertIn("github.ref == 'refs/tags/" + tag + "' && github.sha == vars." + pin, cond)
        self.assertIn("github.workflow_sha == github.sha",cond)
        self.assertIn("github.actor_id == vars.EMO_CI_CANDIDATE_BROKER_ACTOR_ID",cond)
        self.assertIn("github.run_attempt == '1'",cond)

    def test_version_comes_from_exact_checkout_and_reuses_one_tag(self):
        steps={step.get("name"):step for step in WIN["steps"]}
        identity=steps["Record Runtime build identity"]["run"]
        self.assertLess(identity.index("Checkout identity mismatch"),identity.index("APP_VERSION"))
        self.assertLess(identity.index("release_tag=v"),identity.index("emo-master-runtime"))
        self.assertNotIn("v0.6.6",RAW)
        for name in ("Build Windows artifacts","Verify Runtime archive and native cycles",
                     "Verify Designer icons","Validate original frozen startup and workflow contracts",
                     "Seal exact target files with reviewed age"):
            self.assertIn("steps.identity.outputs.release_tag",steps[name]["env"]["RELEASE_TAG_INPUT"])
            self.assertIn("$env:RELEASE_TAG_INPUT",steps[name]["run"])

    def test_builder_recipients_and_no_release_permission(self):
        self.assertIn("ref: 91766f6d18ca9a333f64cf1c6030202457ec4a8a",RAW)
        self.assertIn("-BuildOnly",RAW)
        self.assertNotRegex(RAW,r"secrets: inherit|contents: write|gh release")
        self.assertEqual(WF["on"]["workflow_call"]["secrets"], {"EMO_PRODUCT_SOURCE_DEPLOY_KEY": {"required": "true"}})
        self.assertEqual(WIN["environment"], "emo-product-source-readonly")
        names=[s.get("name") for s in WIN["steps"]]
        self.assertLess(names.index("Require protected read-only SSH checkout credential"),
                        names.index("Check out exact product commit with read-only SSH"))
        uploads = [s for s in WIN["steps"] if s.get("uses","").startswith("actions/upload-artifact@")]
        self.assertEqual([u["with"]["path"] for u in uploads], ["${{ runner.temp }}/emo-package.tar.age"])
        self.assertEqual(uploads[0]["with"]["if-no-files-found"], "error")
        self.assertIn('retention-days:',RAW)
