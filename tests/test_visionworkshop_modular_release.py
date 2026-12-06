import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from argparse import Namespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from prepare_visionworkshop_modular_release import prepare


class ModularPreviewReleaseTests(unittest.TestCase):
  def setUp(self):
    self.temp = tempfile.TemporaryDirectory()
    self.root = Path(self.temp.name)
    self.artifacts = self.root / 'artifacts'
    self.artifacts.mkdir()
    self.output = self.root / 'release'
    self.guide = self.root / 'offline-modules.md'
    self.guide.write_text('# Offline install\n', encoding='utf-8')
    self.request = {
      'candidate_run_id': 12345,
      'candidate_run_attempt': 1,
      'candidate_builder_sha': 'b' * 40,
      'app_sha': 'a' * 40,
      'core_version': '1.0.42',
      'max_core_version': '1.1.0',
      'build_id': '1.0.42+preview1',
      'tag_name': 'v1.0.42-preview.1',
      'release_title': 'VisionWorkshop v1.0.42 Preview 1',
      'expected_case_count': 26,
      'release_repo': 'jsdfhasuh/emo-vision-train-release',
    }
    self.request_path = self.root / 'request.json'
    self._create_artifacts()

  def tearDown(self):
    self.temp.cleanup()

  @staticmethod
  def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')

  @staticmethod
  def _write_zip(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_STORED) as archive:
      archive.writestr('payload.txt', payload)

  @staticmethod
  def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

  def _create_artifacts(self):
    run, attempt = self.request['candidate_run_id'], self.request['candidate_run_attempt']
    build_dir = self.artifacts / f'visionworkshop-modular-evidence-{run}-{attempt}'
    product_dir = self.artifacts / f'visionworkshop-modular-product-evidence-{run}-{attempt}'
    index_dir = self.artifacts / f'visionworkshop-module-index-{run}-{attempt}'
    core_dir = self.artifacts / f'visionworkshop-core-candidate-{run}-{attempt}'

    identity = {
      'app_sha': self.request['app_sha'],
      'packager_sha': self.request['candidate_builder_sha'],
      'build_id': self.request['build_id'],
    }
    core_manifest_sha = 'c' * 64
    core_path = core_dir / 'VisionWorkshop-Core-1.0.42.zip'
    self._write_zip(core_path, b'core fixture')
    core_archive = {
      'name': core_path.name, 'bytes': core_path.stat().st_size,
      'sha256': self._digest(core_path), 'compression': 'zip/lzma',
    }
    module_ids = [
      'runtime.torch', 'runtime.ort', 'runtime.science', 'runtime.vision',
      'feature.yolo', 'feature.patchcore', 'resource.yolo',
      'resource.patchcore-cnn', 'resource.image-simplification',
      'resource.edgesam', 'resource.patchcore-dino',
    ]
    modules = []
    build_archives = []
    for index, module_id in enumerate(module_ids):
      name = f'{module_id}-1.0.42.zip'
      artifact_dir = self.artifacts / f'visionworkshop-module-{module_id}-{run}-{attempt}'
      archive_path = artifact_dir / name
      self._write_zip(archive_path, module_id.encode())
      digest = self._digest(archive_path)
      manifest_sha = f'{index + 1:064x}'
      descriptor = {
        'name': name, 'bytes': archive_path.stat().st_size,
        'sha256': digest, 'compression': 'zip/lzma',
      }
      modules.append({
        'module_id': module_id, 'version': '1.0.42', 'build': identity,
        'core_versions': {'min': '1.0.42', 'max_exclusive': '1.1.0'},
        'manifest_sha256': manifest_sha, 'archive': descriptor,
      })
      build_archives.append({
        'module_id': module_id, 'bytes': descriptor['bytes'],
        'sha256': digest, 'manifest_sha256': manifest_sha,
      })

    index = {
      'type': 'visionworkshop-module-index',
      'schema_version': 1,
      'protocol_version': 4,
      'module_api': 1,
      'python': {'version': '3.12.10', 'abi': 'cp312', 'platform': 'win_amd64'},
      'asset_count': 12,
      'build': identity,
      'dependency_lock_sha256': 'd' * 64,
      'core': {
        'version': '1.0.42', 'manifest_sha256': core_manifest_sha,
        'archive': core_archive,
      },
      'modules': modules,
      'qualification': {'release': 'NOT_QUALIFIED'},
    }
    index_path = index_dir / 'module-index.json'
    self._write_json(index_path, index)
    index_sha = self._digest(index_path)
    index_bytes = index_path.stat().st_size

    build = {
      'status': 'BUILT',
      'published': False,
      'gpu_hardware': 'NOT_RUN',
      'release_gate': 'NOT_QUALIFIED',
      'source': {'commit': self.request['app_sha']},
      'packager': {'commit': self.request['candidate_builder_sha']},
      'core': {'version': '1.0.42', 'build': identity, 'dependency_lock_sha256': 'd' * 64},
      'core_sha256': core_manifest_sha,
      'core_archive': core_archive,
      'module_archives': build_archives,
      'module_reuse': {'enabled': False},
      'module_index': {
        'bytes': index_bytes, 'sha256': index_sha,
        'verified': True, 'asset_count': 12,
      },
    }
    self._write_json(build_dir / 'modular-candidate/reports/modular-build-summary.json', build)

    product = {
      'status': 'LIMITED',
      'published': False,
      'gpu_hardware': 'NOT_RUN',
      'release_gate': 'NOT_QUALIFIED',
      'cpu_product_fixtures': 'PASS',
      'build': identity,
      'core_sha256': core_manifest_sha,
      'module_reuse': {'enabled': False},
      'module_index': {
        'status': 'PASS', 'sha256': index_sha, 'asset_count': 12,
        'core_sha256': core_manifest_sha,
      },
      'cases': [{'name': f'case-{i}', 'status': 'PASS'} for i in range(26)],
      'core_integrity_checks': [
        {'status': 'PASS', 'missing': [], 'extra': [], 'changed': []}
        for _ in range(12)
      ],
      'limitations': ['Physical GPU execution not qualified'],
    }
    self._write_json(product_dir / 'modular-acceptance/reports/modular-product-summary.json', product)
    self.request_path.write_text(json.dumps(self.request), encoding='utf-8')

  def _prepare(self):
    return prepare(Namespace(
      artifacts_root=self.artifacts,
      request=self.request_path,
      install_guide=self.guide,
      output=self.output,
      baseline_index=getattr(self, 'baseline_index', None),
      baseline_dir=getattr(self, 'baseline_dir', None),
    ))

  def test_prepares_versioned_preview_assets_only_after_all_identity_checks(self):
    result = self._prepare()
    self.assertEqual(result['status'], 'READY')
    self.assertEqual(result['product_cases'], 26)
    self.assertEqual(result['module_count'], 11)
    self.assertTrue((self.output / 'VisionWorkshop-Core-1.0.42.zip').is_file())
    self.assertTrue((self.output / 'module-index.json').is_file())
    self.assertTrue((self.output / 'INSTALL.md').is_file())
    self.assertTrue((self.output / 'SHA256SUMS.txt').is_file())
    self.assertTrue((self.output / 'product-evidence.zip').is_file())
    self.assertTrue((self.output / 'build-evidence.zip').is_file())
    downloader = self.output / 'VisionWorkshop-Downloader.zip'
    with zipfile.ZipFile(downloader) as archive:
      self.assertEqual(set(archive.namelist()), {'download.cmd', 'download.ps1', 'README.md', 'VERSION'})
      self.assertEqual(archive.read('download.ps1'), (ROOT / 'scripts/visionworkshop-downloader/download.ps1').read_bytes())
    self.assertIn(self._digest(downloader) + '  ' + downloader.name, (self.output / 'SHA256SUMS.txt').read_text(encoding='utf-8'))

  def _stage_one_reused_module(self):
    candidate_index = self.artifacts / 'visionworkshop-module-index-12345-1/module-index.json'
    index = json.loads(candidate_index.read_text(encoding='utf-8'))
    old = next(item for item in index['modules'] if item['module_id'] == 'runtime.torch')
    old['version'] = '1.0.41'
    old['core_versions']['min'] = '1.0.41'
    old['build'] = {'app_sha': 'f' * 40, 'packager_sha': 'e' * 40, 'build_id': 'original'}
    artifact = self.artifacts / 'visionworkshop-module-runtime.torch-12345-1'
    (artifact / 'runtime.torch-1.0.42.zip').rename(artifact / 'runtime.torch-1.0.41.zip')
    old['archive']['name'] = 'runtime.torch-1.0.41.zip'
    self.baseline_index = self.root / 'baseline-index.json'
    self._write_json(self.baseline_index, index)
    self.request['reuse_baseline'] = {
      'run_id': 544, 'run_attempt': 1, 'index_sha256': self._digest(self.baseline_index),
    }
    self._write_json(self.request_path, self.request)
    old['module_identity'] = {key: old[key] for key in ('version', 'build')}
    old.update(version=index['core']['version'], build=index['build'], content_sha256='f' * 64)
    self._write_json(candidate_index, index)
    receipt = {
      'status': 'PASS', 'archive_bytes_unchanged': True, 'manifest_bytes_unchanged': True,
      'module_id': old['module_id'], 'manifest_sha256': old['manifest_sha256'],
      'source_build': old['module_identity']['build'], 'target_core_build': index['build'],
      'source_run': {'id': 544, 'run_attempt': 1},
    }
    reuse = {'enabled': True, 'files': [receipt]}
    build = self.artifacts / 'visionworkshop-modular-evidence-12345-1/modular-candidate/reports/modular-build-summary.json'
    product = self.artifacts / 'visionworkshop-modular-product-evidence-12345-1/modular-acceptance/reports/modular-product-summary.json'
    for path in (build, product):
      data = json.loads(path.read_text(encoding='utf-8'))
      data['module_reuse'] = reuse
      data['module_index'].update(bytes=candidate_index.stat().st_size,
                                  sha256=self._digest(candidate_index))
      if path == build:
        next(record for record in data['module_archives']
             if record['module_id'] == old['module_id'])['reuse_from'] = receipt
      self._write_json(path, data)
    self._write_json(product.parent / 'native-preview-upgrade.json', {
      'schema_version': 1, 'status': 'PASS',
      'baseline_core_sha256': index['core']['manifest_sha256'],
      'target_core_sha256': index['core']['manifest_sha256'], 'target_build': index['build'],
      'registry_manifest_digests': {entry['module_id']: entry['manifest_sha256'] for entry in index['modules']},
      'module_count': 11, 'post_restart_checks': 2, 'module_archive_requests': 0,
      'core_download_bytes': index['core']['archive']['bytes'],
    })
    return candidate_index, artifact

  def test_reuses_old_module_name_and_bytes_without_changing_current_core(self):
    _, artifact = self._stage_one_reused_module()
    result = self._prepare()
    self.assertEqual(result['reused_module_count'], 1)
    name = 'runtime.torch-1.0.41.zip'
    self.assertEqual((self.output / name).read_bytes(), (artifact / name).read_bytes())
    self.assertTrue((self.output / 'VisionWorkshop-Core-1.0.42.zip').is_file())

  def test_rejects_reuse_if_actual_windows_upgrade_requested_a_module(self):
    self._stage_one_reused_module()
    path = next(self.artifacts.rglob('native-preview-upgrade.json'))
    native = json.loads(path.read_text(encoding='utf-8'))
    native['module_archive_requests'] = 1
    self._write_json(path, native)
    with self.assertRaisesRegex(ValueError, 'Original Windows Core upgrade evidence'):
      self._prepare()

  def test_rejects_reuse_without_exact_original_index_bytes(self):
    self._stage_one_reused_module()
    with self.baseline_index.open('a', encoding='utf-8') as handle:
      handle.write(' ')
    with self.assertRaisesRegex(ValueError, 'baseline index SHA-256 mismatch'):
      self._prepare()

  def test_rejects_reuse_when_old_archive_bytes_are_not_original(self):
    _, artifact = self._stage_one_reused_module()
    archive = artifact / 'runtime.torch-1.0.41.zip'
    content = archive.read_bytes()
    archive.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
      self._prepare()

  def _sparse_release(self, *, changed=False):
    idx, artifact = self._stage_one_reused_module()
    baseline = json.loads(self.baseline_index.read_bytes())
    if changed:
      baseline['modules'][1]['manifest_sha256'] = '9' * 64
      self._write_json(self.baseline_index, baseline)
    pin = {'release_tag': 'v1.0.41-preview.3', 'release_id': 97, 'index_sha256': self._digest(self.baseline_index)}
    self.baseline_dir = self.root / 'origin'
    normalized = {'tag': pin['release_tag'], 'release_id': 97, 'index_sha256': pin['index_sha256']}
    self._write_json(self.baseline_dir / 'release-source.json', normalized)
    self.request['reuse_baseline'] = pin
    self._write_json(self.request_path, self.request)
    files = list(artifact.iterdir())
    (self.baseline_dir / 'modules').mkdir()
    for file in files:
      file.rename(self.baseline_dir / 'modules' / file.name)
    artifact.rmdir()
    index = json.loads(idx.read_bytes())
    for which in ('modular-build-summary.json', 'modular-product-summary.json'):
      path, = self.artifacts.rglob(which)
      summary = json.loads(path.read_bytes())
      rec = summary['module_reuse']['files'][0]
      rec['source_release'] = {**normalized, 'repository': self.request['release_repo']}
      if which == 'modular-build-summary.json':
        row = next(m for m in summary['module_archives'] if m['module_id'] == rec['module_id'])
        row['reuse_from'] = rec
        summary['module_transfers'] = {'reused': [rec['module_id']],
                                      'rebuilt': [r['module_id'] for r in index['modules'] if r['module_id'] != rec['module_id']]}
      self._write_json(path, summary)
    path, = self.artifacts.rglob('native-preview-upgrade.json')
    native = json.loads(path.read_bytes())
    native.update(changed_modules=[baseline['modules'][1]['module_id']] if changed else [], module_archive_requests=int(changed))
    self._write_json(path, native)

  def test_sparse_release_recovers_unchanged_zip_and_accepts_measured_changed_module(self):
    self._sparse_release(changed=True)
    self.assertEqual(self._prepare()['status'], 'READY')
    self.assertEqual((self.output / 'runtime.torch-1.0.41.zip').read_bytes(),
                     (self.baseline_dir / 'modules/runtime.torch-1.0.41.zip').read_bytes())
    self.assertTrue((self.output / 'runtime.ort-1.0.42.zip').is_file())

  def test_sparse_release_cannot_substitute_baseline_zip_for_required_rebuild(self):
    self._sparse_release()
    path, = self.artifacts.rglob('runtime.ort-1.0.42.zip')
    path.rename(self.baseline_dir / 'modules' / path.name)
    with self.assertRaisesRegex(ValueError, 'Expected exactly one'):
      self._prepare()

  def test_sparse_release_refuses_different_registered_release(self):
    self._sparse_release()
    path = self.baseline_dir / 'release-source.json'
    rec = json.loads(path.read_bytes())
    rec['release_id'] += 1
    self._write_json(path, rec)
    with self.assertRaisesRegex(ValueError, 'reviewed Release'):
      self._prepare()

  def test_sparse_release_refuses_core_with_changed_abi(self):
    self._sparse_release()
    idx = json.loads(self.baseline_index.read_bytes())
    idx['python']['abi'] = 'cp313'
    self._write_json(self.baseline_index, idx)
    digest = self._digest(self.baseline_index)
    self.request['reuse_baseline']['index_sha256'] = digest
    self._write_json(self.request_path, self.request)
    source = self.baseline_dir / 'release-source.json'
    self._write_json(source, dict(json.loads(source.read_bytes()), index_sha256=digest))
    with self.assertRaisesRegex(ValueError, 'contract differs'):
      self._prepare()

  def test_standalone_must_not_conceal_reused_records(self):
    path, = self.artifacts.rglob('modular-build-summary.json')
    summary = json.loads(path.read_bytes())
    summary['module_reuse']['files'] = [{'module_id': 'runtime.torch'}]
    self._write_json(path, summary)
    with self.assertRaisesRegex(ValueError, 'undeclared baseline'):
      self._prepare()

  def test_rejects_any_failed_product_case(self):
    product_dir = self.artifacts / 'visionworkshop-modular-product-evidence-12345-1'
    path = product_dir / 'modular-acceptance/reports/modular-product-summary.json'
    product = json.loads(path.read_text(encoding='utf-8'))
    product['cases'][0]['status'] = 'FAIL'
    self._write_json(path, product)
    with self.assertRaisesRegex(ValueError, 'product case did not pass'):
      self._prepare()

  def test_rejects_module_archive_hash_mismatch(self):
    module_dir = self.artifacts / 'visionworkshop-module-runtime.torch-12345-1'
    archive = next(module_dir.glob('*.zip'))
    original = archive.read_bytes()
    archive.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    self.assertEqual(archive.stat().st_size, len(original))
    with self.assertRaisesRegex(ValueError, 'SHA-256 mismatch'):
      self._prepare()

  def test_rejects_candidate_source_identity_mismatch(self):
    build_dir = self.artifacts / 'visionworkshop-modular-evidence-12345-1'
    path = build_dir / 'modular-candidate/reports/modular-build-summary.json'
    build = json.loads(path.read_text(encoding='utf-8'))
    build['source']['commit'] = 'f' * 40
    self._write_json(path, build)
    with self.assertRaisesRegex(ValueError, 'application SHA mismatch'):
      self._prepare()


if __name__ == '__main__':
  unittest.main()
