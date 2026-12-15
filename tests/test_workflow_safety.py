"""Keep merged diagnostics separate from production publication entrypoints."""

import json
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github/workflows'
PRODUCTION = ('release-windows.yml', 'visionworkshop-portable.yml')
DIAGNOSTICS = (
  'diagnose-baseline-startup.yml',
  'diagnose-updater-fixtures.yml',
  'published-update-retest.yml',
)


def loadWorkflow(name: str):
  data = yaml.safe_load((WORKFLOWS / name).read_text(encoding='utf-8'))
  return data, data.get('on', data.get(True))


def getSteps(data: dict) -> list[dict]:
  return [step for job in data['jobs'].values() for step in job.get('steps', [])]


class WorkflowSafetyTests(unittest.TestCase):
  def test_all_workflows_parse_with_named_jobs(self) -> None:
    for path in WORKFLOWS.glob('*.yml'):
      with self.subTest(workflow=path.name):
        data, events = loadWorkflow(path.name)
        self.assertTrue(data['name'])
        self.assertTrue(events)
        self.assertTrue(data['jobs'])

  def test_production_release_is_manual_or_explicitly_called(self) -> None:
    for name in PRODUCTION:
      with self.subTest(workflow=name):
        _, events = loadWorkflow(name)
        self.assertEqual(set(events), {'workflow_dispatch', 'workflow_call'})

  def test_production_has_no_historical_or_source_fixture_gate(self) -> None:
    for name in PRODUCTION:
      with self.subTest(workflow=name):
        text = (WORKFLOWS / name).read_text(encoding='utf-8')
        for forbidden in ('VISIONWORKSHOP_REQUIRE_WINDOWS_ACCEPTANCE', 'v1.0.28',
                          'verify_release_transition_windows.py', 'verify_update_windows.py',
                          'test_update_v3_runtime.py', 'pytest'):
          self.assertNotIn(forbidden, text)

  def test_production_preserves_first_full_only_and_incremental_inputs(self) -> None:
    for name in PRODUCTION:
      with self.subTest(workflow=name):
        _, events = loadWorkflow(name)
        for event in ('workflow_dispatch', 'workflow_call'):
          inputs = events[event]['inputs']
          self.assertEqual(inputs['delta_base_tag']['default'], 'auto')
          self.assertEqual(inputs['release_tag'].get('default', ''), '')
          self.assertFalse(inputs['release_tag'].get('required', False))
          self.assertIs(inputs['changelog_all']['default'], False)
    data, _ = loadWorkflow('release-windows.yml')
    self.assertEqual(data['jobs']['vision_train']['with']['delta_base_tag'],
                     '${{ inputs.delta_base_tag }}')

  def test_all_default_tokens_are_read_only(self) -> None:
    for path in WORKFLOWS.glob('*.yml'):
      with self.subTest(workflow=path.name):
        data, _ = loadWorkflow(path.name)
        self.assertEqual(data['permissions'], {'contents': 'read'})
        for jobName, job in data['jobs'].items():
          if ((path.name == 'release-windows.yml' and jobName == 'build') or
              (path.name == 'release-emo-master.yml' and jobName in ('package', 'release')) or
              (path.name == 'visionworkshop-downloader.yml' and jobName == 'publish-downloader')):
            self.assertEqual(job['permissions'], {'contents': 'write'})
          elif path.name == 'windows-package-mainline-v2.yml' and jobName == 'windows':
            self.assertEqual(job['permissions'], {'contents': 'read'})
            self.assertEqual(job['environment'], 'emo-product-source-readonly')
            key = '${{ secrets.EMO_PRODUCT_SOURCE_DEPLOY_KEY }}'
            self.assertEqual(str(job).count(key), 1)
            (checkout,) = [s for s in job['steps'] if s.get('with', {}).get('ssh-key') == key]
            self.assertRegex(checkout['uses'], r'^actions/checkout@[0-9a-f]{40}$')
            self.assertEqual(checkout['with']['repository'], 'jsdfhasuh/emo_master')
            self.assertEqual(checkout['with']['ref'], '${{ inputs.product_sha }}')
            self.assertIs(checkout['with']['ssh-strict'], True)
            self.assertIs(checkout['with']['persist-credentials'], False)
          elif ((path.name == 'visionworkshop-modular-candidate.yml'
                 and jobName == 'windows-modular-candidate') or
                (path.name == 'visionworkshop-modular-preview-release.yml'
                 and jobName == 'publish-preview') or
                (path.name == 'visionworkshop-p5-stable.yml'
                 and jobName == 'publish') or
                (path.name == 'visionworkshop-modular-preview-preflight.yml'
                 and jobName == 'preflight-preview') or
                (path.name == 'visionworkshop-core-diagnostic.yml'
                 and jobName == 'windows-core-exit-diagnostic') or
                (path.name == 'visionworkshop-offline-network.yml'
                 and jobName == 'windows-outbound-block') or
                (path.name == 'visionworkshop-disconnected-guest.yml'
                 and jobName == 'windows-disconnected-guest') or
                (path.name == 'visionworkshop-offline-container.yml'
                 and jobName == 'windows-continuous-offline')):
            self.assertEqual(job['permissions'], {'contents': 'read', 'actions': 'read'})
          else:
            self.assertEqual(job.get('permissions', data['permissions']), {'contents': 'read'})

  def test_candidate_reuse_uses_only_exact_published_release_without_credentials(self) -> None:
    data, events = loadWorkflow('visionworkshop-modular-candidate.yml')
    job = data['jobs']['windows-modular-candidate']
    self.assertNotIn('GH_TOKEN', data.get('env', {}))
    self.assertNotIn('GH_TOKEN', job.get('env', {}))
    steps = getSteps(data)
    self.assertFalse([step for step in steps if 'GH_TOKEN' in step.get('env', {})])
    download, = [step for step in steps if 'vision_train_modular_release_origin' in step.get('run', '')]
    self.assertEqual(download['if'], "${{ env.BASELINE_RELEASE_TAG != '' }}")
    self.assertNotIn('secrets.', str(download))
    self.assertIn('--index-sha256 $env:BASELINE_INDEX_SHA', download['run'])
    self.assertNotIn('actions/artifacts/', str(steps))
    self.assertEqual(events['workflow_dispatch']['inputs']['baseline_release_tag']['default'], '')
    self.assertEqual(events['push']['paths'], ['ci/visionworkshop-modular-candidate.json'])

  def test_guarded_candidate_can_rebuild_modules_without_archive_reuse(self) -> None:
    data, events = loadWorkflow('visionworkshop-modular-candidate.yml')
    self.assertIs(events['workflow_dispatch']['inputs']['guarded_core']['default'], False)
    request = json.loads((ROOT / 'ci/visionworkshop-modular-candidate.json').read_text(encoding='utf-8'))
    self.assertIs(request['guarded_core'], True)
    self.assertRegex(request['reuse_baseline']['release_tag'], r'^v[0-9]+[.][0-9]+[.][0-9]+')
    self.assertRegex(request['reuse_baseline']['index_sha256'], r'^[0-9a-f]{64}$')
    native, = [step for step in getSteps(data) if 'verify_visionworkshop_native_preview_upgrade.py run' in step.get('run', '')]
    self.assertIn("env.BASELINE_RELEASE_TAG != ''", native['if'])
    self.assertIn("env.ADMISSION_ONLY != 'true'", native['if'])
    self.assertNotIn('env', native)
    self.assertNotIn('continue-on-error', native)
    self.assertIn('--reuse modular-reuse --output modular-upgrade-acceptance', native['run'])
    self.assertIn('--baseline-index modular-reuse/source-module-index.json', native['run'])
    self.assertIn('--old-core modular-reuse/source-core.zip', native['run'])
    inputs = events['workflow_dispatch']['inputs']
    for name in ('core_version', 'max_core_version', 'build_id'):
      self.assertIs(inputs[name]['required'], True)
    validate, = [step['run'] for step in getSteps(data) if step.get('name') == 'Validate exact application source input']
    self.assertNotIn('$guardedCore -and -not $baselineTag', validate)
    self.assertIn('CORE_VERSION=$env:CORE_VERSION', validate)
    self.assertIn('MAX_CORE_VERSION=$env:MAX_CORE_VERSION', validate)
    self.assertIn('BUILD_ID=$env:BUILD_ID', validate)
    version_check, = [step['run'] for step in getSteps(data)
                      if step.get('name') == 'Verify Core version matches the application version']
    self.assertIn('source/app_version.py', version_check)
    self.assertIn('$appVersion -ne $env:CORE_VERSION', version_check)
    build, = [step['run'] for step in getSteps(data) if step.get('id') == 'build-candidate']
    self.assertIs(inputs['admission_only']['default'], False)
    self.assertIn("if ($env:BASELINE_RELEASE_TAG -and $env:ADMISSION_ONLY -ne 'true') { $reuseArgs = @('--reuse-root', 'modular-reuse') }", build)
    self.assertIn("$admissionArgs = @('--baseline-admission-root', 'modular-reuse')", build)
    self.assertIn('build_vision_train_core_bootloader.py', build)
    self.assertIn('--core-version $env:CORE_VERSION', build)
    self.assertIn('--max-core-version $env:MAX_CORE_VERSION', build)
    self.assertIn('--build-id $env:BUILD_ID', build)
    self.assertIn('@reuseArgs @guardArgs', build)

  def test_outbound_diagnostic_only_exposes_read_token_during_preparation(self) -> None:
    data, events = loadWorkflow('visionworkshop-offline-network.yml')
    job = data['jobs']['windows-outbound-block']
    self.assertEqual(job['runs-on'], 'windows-latest')
    self.assertEqual(set(events), {'push'})
    self.assertEqual(events['push']['branches'], ['test/visionworkshop-modular-loader'])
    self.assertNotIn('GH_TOKEN', data.get('env', {}))
    self.assertNotIn('GH_TOKEN', job.get('env', {}))
    downloads = [step for step in getSteps(data) if 'GH_TOKEN' in step.get('env', {})]
    self.assertEqual(len(downloads), 1)
    self.assertEqual(downloads[0]['env']['GH_TOKEN'], '${{ github.token }}')
    self.assertIn('-m scripts.verify_vision_train_offline_network prepare ', downloads[0]['run'])

  def test_disconnected_guest_uses_a_hosted_job_and_stages_before_the_network_cut(self) -> None:
    data, events = loadWorkflow('visionworkshop-disconnected-guest.yml')
    job = data['jobs']['windows-disconnected-guest']
    self.assertEqual(job['runs-on'], 'windows-latest')
    self.assertEqual(job['strategy']['matrix']['scope'], ['edge', 'all', 'activation'])
    self.assertEqual(set(events), {'push'})
    self.assertEqual(events['push']['branches'], ['test/visionworkshop-modular-loader'])
    self.assertNotIn('GH_TOKEN', data.get('env', {}))
    self.assertNotIn('GH_TOKEN', job.get('env', {}))
    steps = getSteps(data)
    downloads = [i for i, step in enumerate(steps) if 'GH_TOKEN' in step.get('env', {})]
    cut = [i for i, step in enumerate(steps) if './scripts/verify_vision_train_disconnected.ps1' in step.get('run', '')]
    self.assertEqual((len(downloads), len(cut)), (1, 4))
    self.assertLess(downloads[0], cut[0])
    self.assertEqual(steps[downloads[0]]['env']['GH_TOKEN'], '${{ github.token }}')
    self.assertIn('-m scripts.verify_vision_train_disconnected stage ', steps[downloads[0]]['run'])
    self.assertEqual([steps[i]['run'].split()[-1] for i in cut], ['edge', 'torch', 'remaining', 'activate'])
    for i, nextCut in zip(cut[1:], cut[2:]):
      self.assertTrue(any(step.get('uses', '').startswith('actions/upload-artifact@') for step in steps[i + 1:nextCut]))
    self.assertTrue(steps[cut[-1] + 1]['uses'].startswith('actions/upload-artifact@'))
    self.assertIn('/reports/activate', steps[cut[-1] + 1]['with']['path'])
    fixture = [step for step in steps[downloads[0] + 1:cut[-1]]
               if '-m scripts.verify_vision_train_disconnected prepare-activation ' in step.get('run', '')]
    self.assertEqual(len(fixture), 1)
    self.assertEqual(fixture[0]['if'], "matrix.scope == 'activation'")

  def test_continuous_offline_container_keeps_transport_separate_from_the_product(self) -> None:
    data, events = loadWorkflow('visionworkshop-offline-container.yml')
    job = data['jobs']['windows-continuous-offline']
    self.assertEqual(job['runs-on'], 'windows-2022')
    self.assertEqual(set(events), {'push'})
    self.assertEqual(events['push']['branches'], ['test/visionworkshop-modular-loader'])
    steps = getSteps(data)
    download, = [i for i, step in enumerate(steps) if 'GH_TOKEN' in step.get('env', {})]
    run, = [i for i, step in enumerate(steps) if 'verify_vision_train_offline_container.ps1' in step.get('run', '')]
    self.assertLess(download, run)
    self.assertIn(' stage-container ', steps[download]['run'])
    self.assertNotIn('GH_TOKEN', data.get('env', {}))
    self.assertNotIn('GH_TOKEN', job.get('env', {}))
    script = (ROOT / 'scripts/verify_vision_train_offline_container.ps1').read_text(encoding='utf-8')
    self.assertIn('docker create --pull=never --network none', script)
    self.assertIn('Assert-GuestDisconnected $last', script)
    self.assertIn('docker cp "${id}:C:/vw-validation/reports" $destination', script)
    self.assertNotIn('C:/vw-validation/reports/.', script)
    self.assertNotIn('Disable-NetAdapter', script)

  def test_candidate_artifacts_are_preserved_before_the_product_gate(self) -> None:
    data, _ = loadWorkflow('visionworkshop-modular-candidate.yml')
    job = data['jobs']['windows-modular-candidate']
    self.assertEqual(job['timeout-minutes'], 210)
    steps = getSteps(data)
    actual = [i for i, step in enumerate(steps)
              if 'packager/scripts/verify_vision_train_modular_product.py' in step.get('run', '')]
    logging = [i for i, step in enumerate(steps)
               if 'packager/scripts/report_vision_train_modular_candidate.py' in step.get('run', '')]
    build_uploads = [i for i, step in enumerate(steps)
                     if step.get('name') == 'Upload candidate build evidence independently']
    product_uploads = [i for i, step in enumerate(steps)
                       if step.get('name') == 'Upload candidate product evidence independently']
    module_uploads = [i for i, step in enumerate(steps)
                      if step.get('name') == 'Upload the independent module index'
                      or step.get('name') == 'Upload Core candidate independently'
                      or ' offline candidate' in step.get('name', '')]
    self.assertEqual((len(actual), len(logging), len(build_uploads), len(product_uploads)), (1, 1, 1, 1))
    self.assertEqual(len(module_uploads), 13)
    self.assertLess(build_uploads[0], actual[0])
    self.assertTrue(all(index < actual[0] for index in module_uploads))
    for index in module_uploads:
      step = steps[index]
      prefix = "!cancelled() && steps.build-candidate.outcome == 'success'"
      if ' offline candidate' in step['name']:
        module = step['name'].removeprefix('Upload ').split(' ')[0]
        self.assertEqual(step['if'], "${{ " + prefix +
                         f" && contains(fromJSON(steps.build-candidate.outputs.rebuilt_modules), '{module}')"
                         + " }}")
        self.assertEqual(step['with']['if-no-files-found'], 'error')
      else:
        self.assertEqual(step['if'], "${{ " + prefix + " }}")
    self.assertLess(actual[0], logging[0])
    self.assertLess(logging[0], product_uploads[0])
    self.assertEqual(steps[build_uploads[0]]['if'], "${{ !cancelled() }}")
    self.assertIn('modular-candidate/reports/**', steps[build_uploads[0]]['with']['path'])
    self.assertNotIn('modular-acceptance', steps[build_uploads[0]]['with']['path'])
    self.assertIn('modular-acceptance/reports/**', steps[product_uploads[0]]['with']['path'])
    self.assertEqual(steps[actual[0]]['if'],
                     "${{ !cancelled() && steps.build-candidate.outcome == 'success' }}")
    self.assertEqual(steps[logging[0]]['if'], 'always()')
    self.assertNotIn('GH_TOKEN', steps[logging[0]].get('env', {}))
    self.assertIn('python -I -S -B', steps[logging[0]]['run'])
    self.assertNotIn('continue-on-error', steps[actual[0]])
    self.assertNotIn('continue-on-error', steps[logging[0]])
    guards = next(step for step in steps
                  if step.get('name') == 'Verify builder and native Windows transaction contracts')
    self.assertIn('test_vision_train_candidate_reports.py', guards['run'])

  def test_core_exit_diagnostic_only_downloads_reviewed_core_without_rebuilding(self) -> None:
    data, events = loadWorkflow('visionworkshop-core-diagnostic.yml')
    job = data['jobs']['windows-core-exit-diagnostic']
    self.assertEqual(events['push']['paths'], ['ci/visionworkshop-core-diagnostic.json'])
    self.assertEqual(events['push']['branches'], ['test/visionworkshop-modular-loader'])
    self.assertNotIn('GH_TOKEN', data.get('env', {}))
    self.assertNotIn('GH_TOKEN', job.get('env', {}))
    tokens = [step for step in getSteps(data) if 'GH_TOKEN' in step.get('env', {})]
    self.assertEqual(len(tokens), 1)
    self.assertEqual(tokens[0]['env']['GH_TOKEN'], '${{ github.token }}')
    self.assertIn('diagnose_vision_train_core.py prepare', tokens[0]['run'])
    text = (WORKFLOWS / 'visionworkshop-core-diagnostic.yml').read_text(encoding='utf-8')
    for forbidden in ('build_vision_train_modular.py', 'pip install', 'submodules:', 'source_ref'):
      self.assertNotIn(forbidden, text)
    self.assertIn('diagnose_vision_train_core.py run', text)
    steps = getSteps(data)
    fixtures = [index for index, step in enumerate(steps)
                if '--fixture-output native-debug-fixtures' in step.get('run', '')]
    downloads = [index for index, step in enumerate(steps)
                 if 'diagnose_vision_train_core.py prepare' in step.get('run', '')]
    actual = [index for index, step in enumerate(steps)
              if 'diagnose_vision_train_core.py run' in step.get('run', '')]
    self.assertEqual(len(fixtures), 1)
    self.assertLess(fixtures[0], downloads[0])
    self.assertLess(downloads[0], actual[0])
    self.assertIn('test_vision_train_native_debug.py', text)
    self.assertIn('native-debug-fixtures/*/reports/**', text)
    logging = [step for step in steps if 'report_vision_train_core_diagnostic.py --diagnostic' in step.get('run', '')]
    self.assertEqual(len(logging), 1)
    self.assertEqual(logging[0]['if'], 'always()')
    self.assertNotIn('GH_TOKEN', logging[0].get('env', {}))
    self.assertIn('test_vision_train_diagnostic_reports.py', text)

  def test_release_checkouts_use_explicit_refs_without_persisting_tokens(self) -> None:
    for name in PRODUCTION:
      with self.subTest(workflow=name):
        data, _ = loadWorkflow(name)
        steps = getSteps(data)
        revision = next(step for step in steps if step.get('id') == 'revision')
        self.assertEqual(revision['env']['REQUESTED_REF'], '${{ inputs.packager_ref }}')
        self.assertEqual(revision['env']['CALLER_SHA'], '${{ github.sha }}')
        self.assertIn('Cross-repository callers must supply packager_ref explicitly',
                      revision['run'])
        checkouts = [step['with'] for step in steps
                     if step.get('uses', '').startswith('actions/checkout@')]
        self.assertEqual(checkouts[0]['ref'], '${{ steps.revision.outputs.ref }}')
        self.assertEqual(checkouts[1]['ref'], '${{ inputs.source_ref }}')
        self.assertTrue(all(step['persist-credentials'] is False for step in checkouts))

  def test_reusable_workflow_does_not_require_permission_escalation(self) -> None:
    entry, _ = loadWorkflow('release-windows.yml')
    portable, _ = loadWorkflow('visionworkshop-portable.yml')
    caller = entry['jobs']['vision_train']
    self.assertEqual(caller['uses'], './.github/workflows/visionworkshop-portable.yml')
    self.assertEqual(caller['permissions'], portable['permissions'])
    self.assertEqual(caller['with']['packager_ref'], '${{ inputs.packager_ref }}')
    self.assertEqual(caller['with']['source_ref'], '${{ inputs.source_ref }}')

  def test_user_inputs_never_enter_inline_shell_expressions(self) -> None:
    for path in WORKFLOWS.glob('*.yml'):
      with self.subTest(workflow=path.name):
        data, _ = loadWorkflow(path.name)
        for step in getSteps(data):
          self.assertNotIn('${{ inputs.', step.get('run', ''))
          self.assertNotIn('Invoke-Expression', step.get('run', ''))

  def test_diagnostics_are_manual_read_only_and_never_publish(self) -> None:
    for name in DIAGNOSTICS:
      with self.subTest(workflow=name):
        data, events = loadWorkflow(name)
        self.assertEqual(set(events), {'workflow_dispatch'})
        text = (WORKFLOWS / name).read_text(encoding='utf-8')
        for forbidden in ('RELEASE_REPO_TOKEN', 'gh release', 'git push',
                          'actions_release.py', 'publish-local-release', 'portable_release.py'):
          self.assertNotIn(forbidden, text)
        for step in getSteps(data):
          if step.get('uses', '').startswith('actions/checkout@'):
            self.assertTrue(step['with']['ref'])
            self.assertIs(step['with']['persist-credentials'], False)
          if step.get('uses', '').startswith('actions/upload-artifact@'):
            self.assertNotIn('.zip', step['with']['path'])
            self.assertNotIn('build-record', step['with']['path'])

  def test_source_fixture_checks_are_preserved_as_optional_diagnostics(self) -> None:
    data, events = loadWorkflow('diagnose-updater-fixtures.yml')
    self.assertIs(events['workflow_dispatch']['inputs']['source_ref']['required'], True)
    steps = getSteps(data)
    commands = '\n'.join(step.get('run', '') for step in steps)
    self.assertIn('python -m unittest discover -s tests -v', commands)
    self.assertIn('test_update_v3_runtime.py', commands)
    self.assertIn('scripts/verify_update_windows.py', commands)
    self.assertIn('git -C source diff --exit-code HEAD --', commands)
    self.assertNotIn('vision_train_runtime.py install', commands)

  def test_ci_covers_all_merged_workflows_and_safety_tests(self) -> None:
    data, events = loadWorkflow('visionworkshop-tests.yml')
    self.assertEqual(events['push']['branches'], ['master'])
    self.assertIn('.github/workflows/*.yml', events['pull_request']['paths'])
    self.assertIn('tests/**', events['pull_request']['paths'])
    commands = '\n'.join(step.get('run', '') for step in getSteps(data))
    self.assertIn('python -m unittest discover -s tests -v', commands)


  def test_modular_preview_publication_is_explicit_and_prerelease_only(self) -> None:
    data, events = loadWorkflow('visionworkshop-modular-preview-release.yml')
    self.assertEqual(events['push']['branches'], ['release-requests/**'])
    self.assertEqual(events['push']['paths'], ['ci/visionworkshop-modular-release-request.json'])
    steps = getSteps(data)
    request, = [step for step in steps if step.get('name') == 'Validate Preview request']
    self.assertIn('candidate_builder_sha', request['run'])
    self.assertIn('v{version}-preview.1', request['run'])
    merged, = [step for step in steps if step.get('name') == 'Verify candidate run and merged builder source']
    self.assertIn('git merge-base --is-ancestor', merged['run'])
    app_merge, = [step for step in steps if step.get('name') == 'Checkout and verify exact application source']
    self.assertIn('git -C app merge-base --is-ancestor', app_merge['run'])
    self.assertIn('git -C app checkout --detach "$APP_SHA"', app_merge['run'])
    app_checkout, = [step for step in steps if step.get('name') == 'Checkout application main for candidate ancestry']
    self.assertTrue(app_checkout['uses'].startswith('actions/checkout@'))
    self.assertEqual(app_checkout['with'], {
      'repository': 'jsdfhasuh/emo-vision-train',
      'ref': 'refs/heads/main',
      'path': 'app',
      'fetch-depth': 0,
      'token': '${{ secrets.SOURCE_REPO_TOKEN || github.token }}',
      'persist-credentials': False,
    })
    self.assertLess(steps.index(app_checkout), steps.index(app_merge))
    text = (WORKFLOWS / 'visionworkshop-modular-preview-release.yml').read_text(encoding='utf-8')
    self.assertEqual(text.count('secrets.SOURCE_REPO_TOKEN'), 1)
    create_draft, = [step for step in steps if step.get('name') == 'Create draft Preview with verified assets']
    self.assertEqual(create_draft['env']['GH_TOKEN'], '${{ secrets.RELEASE_REPO_TOKEN }}')
    self.assertIn('request["release_repo"] != "jsdfhasuh/emo-vision-train-release"', request['run'])
    self.assertIn('RELEASE_REPO={request[\'release_repo\']}', request['run'])
    self.assertIn('--repo "$RELEASE_REPO"', create_draft['run'])
    self.assertIn('--draft --prerelease', create_draft['run'])
    self.assertIn('RELEASE_REPO_TOKEN is not configured', create_draft['run'])
    verify_draft, = [step for step in steps if step.get('name') == 'Verify draft Preview assets before publication']
    bind, = [step for step in steps if step.get('name') == 'Bind successful Preview preflight to this exact release request']
    self.assertEqual(bind['env'], {'GH_TOKEN': '${{ github.token }}'})
    self.assertLess(steps.index(bind), steps.index(create_draft))
    self.assertIn('.run_attempt == $attempt and .head_sha == $head', bind['run'])
    self.assertIn('verified-request.json', bind['run'])
    self.assertIn('.selection_verified == true', bind['run'])
    self.assertIn('.baseline_release.index_sha256 == $index_sha', bind['run'])
    self.assertIn('.changed_modules', bind['run'])
    self.assertIn('asset.get("digest") != "sha256:" + digest', verify_draft['run'])
    self.assertIn('isDraft', verify_draft['run'])
    self.assertIn('expected-release-assets.txt', verify_draft['run'])
    publish, = [step for step in steps if step.get('name') == 'Publish the verified Preview']
    self.assertIn('draft=false', publish['run'])
    verify, = [step for step in steps if step.get('name') == 'Verify published Preview']
    self.assertIn('isPrerelease', verify['run'])
    self.assertIn('expected-release-assets.txt', verify['run'])


  def test_modular_preview_preflight_cannot_publish_or_trigger_candidate_build(self) -> None:
    name = 'visionworkshop-modular-preview-preflight.yml'
    data, events = loadWorkflow(name)
    self.assertEqual(set(events), {'push'})
    self.assertEqual(events['push']['branches'], ['test/visionworkshop-modular-loader'])
    self.assertEqual(events['push']['paths'], [
      'ci/visionworkshop-modular-preview-preflight.json',
    ])
    self.assertEqual(set(data['jobs']), {'preflight-preview'})
    text = (WORKFLOWS / name).read_text(encoding='utf-8')
    for forbidden in ('RELEASE_REPO_TOKEN', 'gh release', 'git push', 'contents: write',
                      'ci/visionworkshop-modular-release-request.json',
                      'ci/visionworkshop-modular-candidate.json'):
      self.assertNotIn(forbidden, text)
    steps = getSteps(data)
    token_steps = [step for step in steps if 'GH_TOKEN' in step.get('env', {})]
    self.assertEqual(data['permissions'], {'contents': 'read'})
    self.assertEqual(data['jobs']['preflight-preview']['permissions'], {'contents': 'read', 'actions': 'read'})
    self.assertNotIn('env', data)
    self.assertNotIn('env', data['jobs']['preflight-preview'])
    self.assertEqual([step['name'] for step in token_steps], [
      'Verify exact successful candidate and download original artifacts',
    ])
    for step in token_steps:
      self.assertEqual(step['env']['GH_TOKEN'], '${{ github.token }}')
      self.assertNotIn('secrets.', str(step))
    download, = token_steps
    self.assertEqual(download['env']['RUN_ID'], '${{ steps.request.outputs.candidate_run_id }}')
    self.assertIn('gh run download "$RUN_ID" --repo "$GITHUB_REPOSITORY"', download['run'])
    baseline_download, = [step for step in steps if step.get('id') == 'baseline']
    self.assertIn('vision_train_modular_release_origin.py --request', baseline_download['run'])
    self.assertNotIn('GH_TOKEN', str(baseline_download))
    self.assertNotIn('46133440850', text)
    checkouts = [step for step in steps if step.get('uses', '').startswith('actions/checkout@')]
    self.assertEqual(len(checkouts), 4)
    for step in checkouts:
      self.assertTrue(step['with']['ref'])
      self.assertIs(step['with']['persist-credentials'], False)
    source_checkout, old_checkout = [step for step in checkouts if 'token' in step['with']]
    for step, ref, path in (
        (source_checkout, '${{ steps.request.outputs.app_sha }}', 'candidate-app'),
        (old_checkout, '${{ steps.baseline.outputs.app_sha }}', 'baseline-app')):
      self.assertEqual(step['with']['repository'], 'jsdfhasuh/emo-vision-train')
      self.assertEqual(step['with']['ref'], ref)
      self.assertEqual(step['with']['path'], path)
      self.assertEqual(step['with']['token'], '${{ secrets.SOURCE_REPO_TOKEN || github.token }}')
    self.assertEqual(text.count('secrets.'), 2)
    self.assertEqual(text.count('GH_TOKEN:'), 1)
    self.assertLess(steps.index(source_checkout), steps.index(download))
    self.assertIn('prepare_visionworkshop_modular_release.py', text)
    self.assertIn('sha256sum --check SHA256SUMS.txt', text)
    upload, = [step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@')]
    self.assertEqual(upload['with']['path'], 'preflight-evidence/')


if __name__ == '__main__':
  unittest.main()
