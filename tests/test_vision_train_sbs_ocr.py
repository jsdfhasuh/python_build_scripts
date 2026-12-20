"""Offline P5 OCR profile, provider ownership and immutable resource boundaries."""

from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from build_config import BuildConfigError
from vision_train_modular_build import PROFILE
from vision_train_modular_build import copyApplication
from vision_train_modular_build import copyPaddleOpenMP
from vision_train_modular_build import copyResources
from vision_train_modular_build import loadProfile
from vision_train_modular_build import makeCatalog
from vision_train_modular_build import pinnedSeeds
from vision_train_modular_build import prepareInputs
from vision_train_module_inventory import resolveOwnership
from vision_train_sbs_archive import digestJson
from vision_train_sbs_archive import fileRows
from vision_train_sbs_build import closure
from vision_train_sbs_build import moduleEntries
from vision_train_sbs_build import moduleRecord
import vision_train_sbs_ocr as ocr
from vision_train_sbs_revision import validateChange


OCR_PROFILE = PROFILE.with_name('visionworkshop-paddleocr.json')


class OcrProfileTests(unittest.TestCase):
  def setUp(self):
    folder = tempfile.TemporaryDirectory()
    self.addCleanup(folder.cleanup)
    self.root = Path(folder.name).resolve()
    self.profile, self.pins = loadProfile(OCR_PROFILE)
    self.seeds = pinnedSeeds(self.profile, self.pins)

  def testOptInOnlyAndSharedPins(self):
    base, pins = loadProfile(PROFILE)
    self.assertNotIn(ocr.WORKER, base['seeds'])
    self.assertNotIn(ocr.TRAINING, base['resources'])
    self.assertIn('safetensors', base['seeds']['runtime.vision'])
    self.assertTrue(pins.items() <= self.pins.items())
    self.assertEqual('2.10.0+cu128', self.pins['torch'])
    self.assertEqual('1.23.2', self.pins['onnxruntime-gpu'])
    self.assertEqual('1.16.0', self.pins['onnx'])
    result = prepareInputs(SimpleNamespace(profile=OCR_PROFILE, output=self.root / 'inputs'))
    self.assertIn('paddlepaddle-gpu==3.2.2', result['seeds'][ocr.PADDLE])
    self.assertIn('paddle2onnx==1.3.1', result['seeds'][ocr.WORKER])
    for name in ('paddlepaddle-gpu', 'paddle2onnx'):
      self.assertEqual(64, len(result['extra_archives'][name]))

  def testActualOwnershipResolverAndWorkerClosure(self):
    distributions = {}
    for group in self.seeds.values():
      for seed in group:
        name, version = seed.split('==')
        root = 'nvidia' if name.startswith('nvidia-') else name.replace('-', '_')
        distributions[name] = dict(version=version, import_roots=[root], requires_dist=[])
    distributions['paddlepaddle-gpu']['requires_dist'] = ['safetensors>=0.6.0', 'numpy']
    distributions['timm']['requires_dist'] = ['torch', 'safetensors']
    distributions['albumentations']['requires_dist'] = ['opencv-python-headless>=4.9']
    ownership = resolveOwnership(distributions, self.seeds,
      providers=self.profile['distribution_providers'],
      sourceRequirements={ocr.WORKER: ocr.SOURCE_REQUIREMENTS}, includeConsumers=True)
    owners = ownership['distribution_owners']
    self.assertEqual('core', owners['safetensors'])
    cuda = [o for n, o in owners.items() if n.startswith('nvidia-')]
    self.assertEqual([ocr.PADDLE] * 8, cuda)
    catalog = makeCatalog(self.profile, ownership, distributions, self.profile['resources'],
                          {'owner': 'feature.yolo', 'version': 'fixture'})
    self.assertEqual({ocr.INFERENCE, 'runtime.ort'}, set(closure([ocr.INFERENCE], catalog)))
    self.assertEqual({ocr.TRAINING, 'runtime.ort'}, set(closure([ocr.TRAINING, 'runtime.ort'], catalog)))
    self.assertIn('cloud/ocr_resources.json', ocr.entryFiles(ocr.RESOURCE_PATHS[ocr.TRAINING]))
    self.assertEqual({ocr.WORKER, ocr.PADDLE, 'runtime.ort', 'runtime.science', ocr.TRAINING},
                     set(closure([ocr.WORKER], catalog)))
    catalog[ocr.PADDLE]['requires'].append('runtime.vision')
    with self.assertRaisesRegex(BuildConfigError, 'Torch'):
      ocr.bindCatalog(catalog, ownership)

  def testPrivateCudaFilesAreRequiredAndOnlyTorchMayHaveMatchingNames(self):
    files = {path: {'owner': owner} for owner, paths in ocr.NATIVE_FILES.items() for path in paths}
    files['torch/lib/cublas64_12.dll'] = {'owner': 'runtime.torch'}
    ocr.verifyNative({'files': files})
    for owner, paths in ocr.NATIVE_FILES.items():
      rows = [{'path': 'site-packages/' + path} for path in paths]
      roots = ['nvidia', 'paddle'] if owner == ocr.PADDLE else ['paddle2onnx']
      declaration = dict(kind=owner.split('.')[0], requires=[], distributions={}, import_roots=roots)
      record = moduleRecord(owner, declaration, {'consumer_distributions': {}},
                            {'python': {}}, {}, rows, self.root)
      self.assertEqual(sorted(row['path'] for row in rows), record['contract']['entrypoints'])
      self.assertEqual({str(Path(row['path']).parent.as_posix()) for row in rows},
                       set(record['contract']['dll_dirs']))
    files['shared/CUBLAS64_12.DLL'] = {'owner': 'core'}
    with self.assertRaisesRegex(BuildConfigError, 'Shared DLL'):
      ocr.verifyNative({'files': files})
    del files['nvidia/cublas/bin/cublas64_12.dll']
    with self.assertRaisesRegex(BuildConfigError, 'Missing or misplaced'):
      ocr.verifyNative({'files': files})

  def testPrivatePaddleOpenMPChangesNativeContractAndCannotReuseOldModule(self):
    from build_records import fileHash
    from vision_train_sbs_receipts import captureSource, selectPrevious

    payload = self.root / ocr.PADDLE / 'payload'
    libs = payload / 'site-packages/paddle/libs'
    libs.mkdir(parents=True)
    (libs / 'mkldnn.dll').write_bytes(b'consumer')
    source = self.root / 'crt/dlls/vcomp140.dll'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'official')
    pin = {'bytes': 8, 'sha256': fileHash(source)}
    crt = {'files': {source.name: pin}, 'core_files': {}, 'source': {'url': 'fixture'}}

    def receipt():
      rows = fileRows(payload)
      declaration = dict(kind='runtime', requires=[], distributions={}, import_roots=['paddle'])
      record = moduleRecord(ocr.PADDLE, declaration, {'consumer_distributions': {}},
                            {'python': {}}, {}, rows, self.root)
      return record, captureSource(ocr.PADDLE, record, rows, payload, {}, {})

    previous, _ = receipt()
    source.write_bytes(b'modified')
    with self.assertRaisesRegex(BuildConfigError, 'pinned identity'):
      copyPaddleOpenMP(self.root, self.root / 'crt', crt)
    source.write_bytes(b'official')
    proof = copyPaddleOpenMP(self.root, self.root / 'crt', crt)
    self.assertEqual(proof['owner'], ocr.PADDLE)
    self.assertEqual(fileHash(libs / source.name), pin['sha256'])
    current, fresh = receipt()
    self.assertIn(proof['path'], current['contract']['entrypoints'])
    self.assertNotEqual(previous['contract_sha256'], current['contract_sha256'])
    self.assertNotEqual(previous['content_sha256'], current['content_sha256'])
    self.assertEqual(fresh['receipts'], {})
    self.assertEqual(selectPrevious(fresh, self.root, previous, {}), (fresh, {}))
    with self.assertRaisesRegex(BuildConfigError, 'Duplicate'):
      copyPaddleOpenMP(self.root, self.root / 'crt', crt)

  def testInstalledComputeEvidenceUsesOnlyThePinnedModuleSlot(self):
    from scripts.verify_vision_train_sbs_report import verifyCompute
    from vision_train_sbs_build import writeRecord
    snapshot = {'modules': {}}
    report = {'case': 'ocr', 'compute_role': 'ocr', 'compute_files': [], 'native_files': [],
              'result': {'gpu': 'fixture', 'convolution_backward': 'PASS', 'paddle2onnx': '1.3.1',
                         'onnx_runtime': {'cpu': 'PASS'}}}
    for owner, paths in {**ocr.NATIVE_FILES, 'runtime.ort': ['onnxruntime_pybind11_state.pyd']}.items():
      slot = self.root / 'modules' / owner / 'slot'
      payload = slot / 'payload'
      for path in paths:
        target = payload / 'site-packages' / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b'fixture')
      rows = fileRows(payload)
      writeRecord(slot / 'module-files.json', rows)
      snapshot['modules'][owner] = {'slot': 'slot', 'content_sha256': digestJson(rows)}
      for row in rows:
        item = dict(path=str(payload / row['path']), bytes=row['size'], sha256=row['sha256'])
        report['native_files'].append(item)
        report['compute_files'].append(dict(item, owner=owner))
    verifyCompute(self.root, snapshot, report)
    for bad in (dict(report, compute_role='desktop'), dict(report, result={'gpu': 'fixture'}),
                dict(report, compute_files=report['compute_files'][:-1]),
                dict(report, native_files=report['native_files'] + [{'path': 'torch_cuda.dll'}])):
      with self.assertRaises(BuildConfigError):
        verifyCompute(self.root, snapshot, bad)
    target.write_bytes(b'changed')
    with self.assertRaisesRegex(BuildConfigError, 'differs from the mounted inventory'):
      verifyCompute(self.root, snapshot, report)

  def testCoreOwnsWorkersButNoOptionalModels(self):
    source, core = self.root / 'source', self.root / 'core'
    profile = dict(core_source_directories=['backend'], core_resource_directories=['static'],
                   core_resource_files=[], vendor={'anylabeling': {'path': 'vendor'}})
    (source / 'vendor/anylabeling').mkdir(parents=True)
    for relative in ('ocr_worker_entry.py', 'backend/ocr_train_worker.py',
                     'static/ocr/train.py', 'static/models/ocr/inference.onnx', 'static/icon.png'):
      path = source / relative
      path.parent.mkdir(parents=True, exist_ok=True)
      path.write_bytes(b'fixture')
    copyApplication(source, core, profile, p5=True)
    self.assertEqual({'ocr_worker_entry.py', 'backend/ocr_train_worker.py', 'static/icon.png'},
                     {row['path'] for row in fileRows(core / 'python')})

  def testResourceCopiesOwnersAndEntries(self):
    assets, output = self.root / 'assets', self.root / 'modules'
    profile = {'resources': {k: deepcopy(self.profile['resources'][k]) for k in ocr.RESOURCE_PATHS}}
    for owner, logical in ocr.RESOURCE_PATHS.items():
      folder = assets / logical
      for entry in [*ocr.entryFiles(logical), 'LICENSE']:
        path = folder / entry
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'fixture')
      profile['resources'][owner]['inventory_sha256'] = digestJson(fileRows(folder))
    mappings = copyResources(assets, output, profile)
    for owner, logical in ocr.RESOURCE_PATHS.items():
      folder = output / owner / 'payload'
      rows = fileRows(folder)
      physical = mappings[owner][logical]
      declaration = dict(kind='resource', requires=[], distributions={}, import_roots=[])
      record = moduleRecord(owner, declaration, {'consumer_distributions': {}},
                            {'python': {}}, mappings[owner], rows, folder)
      contract = record['contract']
      self.assertEqual(sorted(physical + '/' + p for p in ocr.entryFiles(logical)),
                       contract['entrypoints'])
      with self.assertRaisesRegex(BuildConfigError, 'entrypoints'):
        moduleEntries(folder, [], mappings[owner], [])
      with self.assertRaisesRegex(BuildConfigError, 'joint build'):
        validateChange(rows, rows[:-1], contract)
    (assets / 'static/ocr/unreviewed.py').write_bytes(b'# local change')
    with self.assertRaisesRegex(BuildConfigError, 'OCR material'):
      copyResources(assets, self.root / 'other', profile)
