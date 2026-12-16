import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tested_wizard', ROOT / 'scripts/visionworkshop_wizard.py')
wizard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wizard)


class WizardTests(unittest.TestCase):
  def test_default_only_invokes_local_build_with_all_pins(self):
    from vision_train_modular_build import parseArgs
    answers = ['', 'app', 'a'*40, 'b'*40, 'buildpy', 'runtimepy', 'assets', 'crt', 'zstd.whl',
               'torch.json', 'runtime.json', '1.2.0', 'notes.md', 'new', '', '', 'provider.json', '',
               'previous.json', '', 'feature.yolo', '']
    with patch('builtins.input', side_effect=answers), patch('vision_train_modular_build.main', return_value=0) as run:
      self.assertEqual(wizard.main([]), 0)
    parsed = parseArgs(run.call_args.args[0])
    self.assertEqual((parsed.operation, parsed.channel), ('build-sbs', 'preview'))
    self.assertEqual(parsed.install_report, [Path('runtime.json'), Path('provider.json')])
    self.assertEqual(parsed.previous_media, [Path('previous.json')])
    self.assertEqual(parsed.install_module, ['feature.yolo'])
    self.assertEqual((parsed.expect_app_sha, parsed.expect_packager_sha), ('a'*40, 'b'*40))

  def test_cancellation_and_guidance_do_not_start_build_or_publish(self):
    for choice in (['0'], ['4'], [EOFError()], ['1', EOFError()]):
      with self.subTest(choice=choice), patch('builtins.input', side_effect=choice), \
          patch('vision_train_modular_build.main') as build, patch('vision_train_sbs_publish.main') as publish:
        wizard.main([])
        build.assert_not_called()
        publish.assert_not_called()

  def test_local_validation_rejects_changed_material_not_an_unrelated_full_zip(self):
    from test_vision_train_sbs_delivery import sealedCandidate
    with tempfile.TemporaryDirectory() as temp:
      base = Path(temp)
      candidate = base / 'candidate'
      doc = sealedCandidate(candidate, installed=True)
      old = base / 'legacy-full.zip'
      old.write_bytes(b'not a P5 input')
      with patch('builtins.input', side_effect=['2', str(candidate)]):
        self.assertEqual(wizard.main([]), 0)
      part = doc['baseline']['parts'][0]
      (candidate / 'media' / part['source']['path']).write_bytes(b'changed')
      self.assertNotEqual(wizard.main(['validate', '--candidate', str(candidate)]), 0)
      self.assertEqual(old.read_bytes(), b'not a P5 input')

  def test_local_wizard_never_forwards_remote_actions(self):
    with patch('vision_train_sbs_publish.main', return_value=0) as run:
      for action in (['--publish'], ['--stage-draft'], ['--publish-reviewed-draft', '42']):
        self.assertNotEqual(wizard.main(['p5-release', '--tag', 'v1.2.0-r1', *action]), 0)
      run.assert_not_called()
      pin = ['--tag', 'v1.2.0-r1', '--write-pin', 'local.json']
      self.assertEqual(wizard.main(['p5-release', *pin]), 0)
      run.assert_called_once_with(pin)

  def test_no_implicit_fallback_or_direct_stable_publish(self):
    import portable_release
    from scripts.release_wizard_common import getTargets, getDefaultTarget, chooseTarget
    from vision_train_modular_build import parseArgs
    with patch('portable_release.runRelease') as run:
      for args in ([], ['--build-only'], ['--publish'], ['--notes-only']):
        self.assertNotEqual(portable_release.main(args), 0)
      run.assert_not_called()
    with self.assertRaises(SystemExit):
      parseArgs(['build','--output','ignored'])
    with patch('vision_train_sbs_publish.GitHub') as github:
      self.assertNotEqual(portable_release.main(['p5-release','--tag','v1.2.0-r1','--publish']),0)
      with self.assertRaises(SystemExit):
        wizard.main(['p5-release','--tag','v1.2.0-r1','--write-pin','local.json','--stage-draft'])
      github.assert_not_called()
    targets = getTargets(ROOT)
    self.assertNotIn('emo-vision-train', targets)
    self.assertIn('emo-master-runtime', targets)
    default = getDefaultTarget(targets, {'target': 'emo-vision-train'})
    self.assertFalse(default)
    with patch('builtins.input', side_effect=EOFError), self.assertRaises(SystemExit):
      chooseTarget(targets, default)


class WorkflowTests(unittest.TestCase):
  def load(self, name: str):
    import yaml
    data = yaml.safe_load((ROOT / '.github/workflows' / name).read_text(encoding='utf-8'))
    return data, data.get('on', data.get(True))

  def test_configuration_and_assets_trigger_tests_after_merge(self) -> None:
    _, triggers = self.load('visionworkshop-tests.yml')
    self.assertIn('master', triggers['push']['branches'])
    self.assertTrue({'configs/**', 'assets/**'} <= set(triggers['pull_request']['paths']))

  def test_daily_legacy_workflows_are_absent(self):
    for name in ('portable', 'modular-candidate', 'modular-preview-release', 'modular-preview-preflight'):
      self.assertFalse((ROOT / '.github/workflows' / ('visionworkshop-' + name + '.yml')).exists())
    self.assertIn('-PlanOnly', str(self.load('visionworkshop-downloader.yml')))

  def test_unit_workflow_has_no_production_source_or_release(self) -> None:
    text = (ROOT / '.github/workflows/visionworkshop-tests.yml').read_text()
    self.assertNotIn('SOURCE_REPO_TOKEN', text)
    self.assertNotIn('RELEASE_REPO_TOKEN', text)
    self.assertNotIn('gh release ', text)
    self.assertIn('verify_windows_portable.py', text)

  def test_ps_wrapper_retains_legacy_fallback_and_bound_switch_safety(self) -> None:
    text = (ROOT / 'scripts/publish-local-release.ps1').read_text()
    self.assertIn('publish-local-release-legacy.ps1', text)
    self.assertIn("@('DryRun', 'Publish', 'BuildRecordPath', 'PythonExecutable')", text)
    self.assertIn('$PSBoundParameters.ContainsKey($field)', text)
    self.assertNotIn('publish_visionworkshop.py', text)
    self.assertIn("Target -eq 'emo-vision-train'", text)
    self.assertNotIn('Invoke-Expression', text)


@unittest.skipUnless(os.name == 'nt', 'PowerShell execution requires the Windows runner')
class PowerShellTests(unittest.TestCase):
  def test_invalid_branding_and_conflicting_modes_fail(self) -> None:
    with tempfile.TemporaryDirectory() as source:
      for extras in (['-ProgramName', 'updater', '-DryRun'],
                     ['-ProgramName', 'VisionWorkshop', '-NotesOnly'],
                     ['-ProgramName', 'VisionWorkshop', '-Publish', '-BuildOnly']):
        with self.subTest(extras=extras):
          result = subprocess.run([
            shutil.which('pwsh') or 'powershell', '-NoProfile', '-NonInteractive', '-File',
            str(ROOT / 'scripts/publish-local-release.ps1'), '-SourceRoot', source,
            '-ReleaseTag', 'v1.2.3', '-PythonExecutable', sys.executable, *extras,
          ], capture_output=True, text=True, errors='replace', check=False, timeout=30)
          self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
  unittest.main()
