import re
import unittest
from pathlib import Path
import yaml

P=Path(".github/workflows/windows-package-mainline-v2.yml")
RAW=P.read_text(encoding="utf-8")
WF=yaml.load(RAW,Loader=yaml.BaseLoader)
WIN=WF["jobs"]["windows"]
STEPS = {step["name"]: step for step in WIN["steps"]}
DIRECT_CALLER = "jsdfhasuh/emo_master_ci/.github/workflows/ci-package.yml@refs/heads/main"
LEGACY_ONLY = "env.LEGACY_ENCRYPTION == 'true'"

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

    def test_direct_main_caller_accepts_only_the_two_validation_events(self):
        cond = " ".join(WIN["if"].split())
        self.assertIn("github.repository == 'jsdfhasuh/emo_master_ci' &&", cond)
        self.assertIn("github.repository_id == '1468905732' &&", cond)
        self.assertIn("github.workflow_sha == github.sha &&", cond)
        self.assertIn(f"(github.workflow_ref == '{DIRECT_CALLER}' && "
                      "github.ref == 'refs/heads/main' && "
                      "(github.event_name == 'repository_dispatch' || "
                      "github.event_name == 'workflow_dispatch')) ||", cond)
        self.assertEqual(cond.count("github.event_name == 'repository_dispatch'"), 1)
        self.assertNotIn("github.event_name == 'push'", cond)
        self.assertNotIn("inputs.recipient", cond)

    def test_exact_legacy_caller_paths_actor_and_first_attempt(self):
        cond = " ".join(WIN["if"].split())
        self.assertIn("(github.event_name == 'workflow_dispatch' && "
                      "github.actor_id == vars.EMO_CI_CANDIDATE_BROKER_ACTOR_ID && "
                      "github.run_attempt == '1' && ((inputs.runtime_only", cond)
        for path in ("dispatch-runtime-windows-candidate.yml",
                     "dispatch-windows-package-candidate.yml"):
            self.assertIn(path,cond)
        for tag, pin in (("ci-worker-native-runtime-buildonly-ssh-v2", "EMO_CI_NATIVE_RUNTIME_BUILDONLY_WORKER_SHA"),
                         ("ci-worker-native-designer-validation-ssh-v2", "EMO_CI_NATIVE_DESIGNER_VALIDATION_WORKER_SHA")):
            self.assertIn("github.ref == 'refs/tags/" + tag + "' && github.sha == vars." + pin, cond)
        self.assertEqual(cond.count("github.actor_id"), 1)
        self.assertEqual(cond.count("github.run_attempt"), 1)
        self.assertIn("github.ref == 'refs/tags/ci-worker-public-control-v1' && "
                      "github.sha == vars.EMO_CI_PUBLIC_CONTROL_WORKER_SHA", cond)

    def test_version_comes_from_exact_checkout_and_reuses_one_tag(self):
        immutable = STEPS["Require immutable product commit before checkout"]
        self.assertNotIn("if", immutable)
        self.assertIn(r"\A[0-9a-f]{40}\z", immutable["run"])
        self.assertLess(list(STEPS).index(immutable["name"]),
                        list(STEPS).index("Check out exact product commit with read-only SSH"))
        identity = STEPS["Record exact build identity"]["run"]
        self.assertLess(identity.index("Checkout identity mismatch"), identity.index("APP_VERSION"))
        self.assertLess(identity.index("source_sha="), identity.index("emo-master-runtime"))
        self.assertNotIn("v0.6.6", RAW)
        for name in ("Build Windows artifacts", "Verify Runtime archive and native cycles",
                     "Verify Designer icons", "Validate original frozen startup and workflow contracts",
                     "Verify exact BuildOnly outputs"):
            self.assertIn("steps.identity.outputs.release_tag", STEPS[name]["env"]["RELEASE_TAG_INPUT"])
            self.assertIn("$env:RELEASE_TAG_INPUT", STEPS[name]["run"])

    def test_direct_build_does_not_validate_recipients_encrypt_or_upload(self):
        self.assertEqual(WF["on"]["workflow_call"]["inputs"]["recipient"]["required"], "false")
        self.assertEqual(WIN["env"]["LEGACY_ENCRYPTION"],
                         "${{ startsWith(github.ref, 'refs/tags/') }}")
        legacy = (
            "Enforce approved V2 recipient before checkout",
            "Prepare trusted age before package phases",
            "Seal exact target files with reviewed age",
            "Upload private package ciphertext",
        )
        self.assertEqual([s["name"] for s in WIN["steps"] if s.get("if") == LEGACY_ONLY],
                         list(legacy))
        self.assertIn("V2 recipient mismatch", STEPS[legacy[0]]["run"])
        self.assertEqual(STEPS[legacy[2]]["env"]["PACKAGE_MEMBERS"],
                         "${{ steps.verify_package.outputs.package_members }}")

    def test_verification_receipt_requires_native_job_and_exact_nonempty_files(self):
        self.assertEqual(WIN["runs-on"], "windows-latest")
        result = STEPS["Verify exact BuildOnly outputs"]
        self.assertNotIn("if", result)
        self.assertNotIn("continue-on-error", result)
        self.assertEqual(result["env"]["SOURCE_SHA"], "${{ steps.identity.outputs.source_sha }}")
        for prior in ("Verify Runtime archive and native cycles",
                      "Verify Designer icons", "Validate original frozen startup and workflow contracts"):
            self.assertLess(list(STEPS).index(prior), list(STEPS).index(result["name"]))
        for member in ("manifest.json", "archive-check/native.json", "frozen-validation.json"):
            self.assertIn(member, result["run"])
        self.assertLess(result["run"].index("$file.Length -le 0"),
                        result["run"].index("verified_sha="))
        for field in ("verified_sha", "verified_target"):
            self.assertEqual(WF["on"]["workflow_call"]["outputs"][field]["value"],
                             "${{ jobs.windows.outputs." + field + " }}")
            self.assertEqual(WIN["outputs"][field],
                             "${{ steps.verify_package.outputs." + field + " }}")

    def test_only_the_direct_private_phases_suppress_output_and_preserve_failure(self):
        phases = ("Install source dependencies", "Runtime source regression", "Build Windows artifacts",
                  "Verify Runtime archive and native cycles", "Verify Designer icons",
                  "Validate original frozen startup and workflow contracts")
        delivery = STEPS["Prepare the validation phase shell"]["run"]
        for name in phases:
            self.assertIn("emo-buildonly-phase.ps1", STEPS[name]["shell"])
            self.assertIn("{0}", STEPS[name]["shell"])
        self.assertIn('if ($env:LEGACY_ENCRYPTION -eq', delivery)
        self.assertIn("-File $Phase *> $null", delivery)
        self.assertIn("exit $code", delivery)
        self.assertIn("GITHUB_STEP_SUMMARY", delivery)
        self.assertEqual(STEPS["Verify exact BuildOnly outputs"]["shell"], "pwsh")
        source = STEPS["Check out exact product commit with read-only SSH"]["with"]
        self.assertIn("|| '1'", source["fetch-depth"])
        self.assertIn("|| 'false'", source["submodules"])

    def test_build_only_has_no_release_or_write_credentials(self):
        self.assertIn("ref: 91766f6d18ca9a333f64cf1c6030202457ec4a8a",RAW)
        self.assertIn("-BuildOnly",RAW)
        self.assertNotRegex(RAW,r"secrets: inherit|contents: write|gh release")
        self.assertEqual(WF["on"]["workflow_call"]["secrets"], {"EMO_PRODUCT_SOURCE_DEPLOY_KEY": {"required": "true"}})
        self.assertEqual(WIN["environment"], "${{ github.ref == 'refs/heads/main' && 'emo-product-source-direct-readonly' || 'emo-product-source-readonly' }}")
        names=[s.get("name") for s in WIN["steps"]]
        self.assertLess(names.index("Require protected read-only SSH checkout credential"),
                        names.index("Check out exact product commit with read-only SSH"))
        uploads = [s for s in WIN["steps"] if s.get("uses","").startswith("actions/upload-artifact@")]
        self.assertEqual([u["with"]["path"] for u in uploads], ["${{ runner.temp }}/emo-package.tar.age"])
        self.assertEqual(uploads[0]["with"]["if-no-files-found"], "error")
        self.assertIn('retention-days:',RAW)
