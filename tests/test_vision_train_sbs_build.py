"""Protocol-5 build-side verification; synthetic files here are not frozen acceptance."""

import hashlib
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile

from build_config import BuildConfigError
from path_boundary import ioPath, logicalPath
from vision_train_sbs_archive import canonicalJson, digestJson, fileRows, packageMaterial
from vision_train_sbs_build import baselineZip, bindPrevious, closure, fontFiles, moduleRecord, writeRecord


def createFixture(base: Path) -> tuple[dict, dict]:
  py = {'version': '3.12.10', 'abi': 'cp312', 'platform': 'win_amd64'}
  core = base / 'core-input'
  media = base / 'media'
  module = base / 'demo.resource'
  (core / 'python').mkdir(parents=True)
  (core / '_internal').mkdir()
  for name, data in {'VisionWorkshopCore.exe': b'non-executable assembly fixture',
                     '_internal/python312.dll': b'synthetic dll',
                     'python/main.py': b'# synthetic fixture\n'}.items():
    (core / name).write_bytes(data)
  (module / 'payload/resources').mkdir(parents=True)
  (module / 'payload/resources/style.json').write_bytes(b'{"sample":true}\n')
  files = fileRows(module / 'payload')
  rec = moduleRecord('demo.resource', {'kind': 'resource', 'requires': [], 'distributions': {},
                     'import_roots': []}, {'consumer_distributions': {}},
                     {'python': py, 'distributions': {}}, {'static/style.json': 'resources/style.json'},
                     files, module)
  writeRecord(module / 'module.json', rec)
  writeRecord(module / 'module-files.json', files)
  m = packageMaterial(module, media, 'demo.resource.tar.zst', files=fileRows(module))
  writeRecord(core / 'dependency-lock.json', {'python': py, 'distributions': {}})
  source = {'app_sha': 'a' * 40, 'packager_sha': 'b' * 40}
  writeRecord(core / 'core.json', {'protocol_version': 5, 'launcher_api': 1, 'state_format': 1,
    'core_build_id': 'fixture-a', 'version': '1.2.0', 'source': source, 'python': py,
    'entrypoint': 'VisionWorkshopCore.exe', 'dependency_lock_sha256':
    hashlib.sha256((core / 'dependency-lock.json').read_bytes()).hexdigest(), 'python_paths': ['python'],
    'dll_dirs': [], 'preload_dlls': [], 'entrypoints': ['VisionWorkshopCore.exe', 'python/main.py'],
    'catalog': {'demo.resource': {'kind': 'resource', 'label': 'Demo', 'requires': [],
                                  'contract_sha256': rec['contract_sha256']}}})
  writeRecord(core / 'core-files.json', {'files': fileRows(core)})
  a = packageMaterial(core, media, 'Core-fixture.tar.zst', files=fileRows(core))
  doc = {'protocol_version': 5, 'launcher_api': 1, 'state_format': 1, 'channel': 'preview',
         'core_version': '1.2.0', 'release_revision': 1, 'source': source,
         'core': {'core_build_id': 'fixture-a', 'source': source, 'manifest_sha256':
                  hashlib.sha256((core / 'core.json').read_bytes()).hexdigest(), 'inventory_sha256':
                  hashlib.sha256((core / 'core-files.json').read_bytes()).hexdigest(), 'archive': a},
         'modules': {'demo.resource': {'content_sha256': rec['content_sha256'],
                     'contract_sha256': rec['contract_sha256'], 'label': 'Demo', 'kind': 'resource',
                     'requires': [], 'archive': m}}}
  writeRecord(media / 'release-manifest.json', doc)
  writeRecord(media / 'offline-bundle.json', doc)
  return doc, rec


class SbsBuildTests(unittest.TestCase):
  def testFontReceiptBindsActualCoreFilesAndRejectsSameSizeChanges(self):
    with tempfile.TemporaryDirectory() as tmp:
      root = Path(tmp)
      fonts = root / 'python/static/fonts'
      fonts.mkdir(parents=True)
      profile = {'core_prepared_resources': []}
      expected = []
      for name, data in [('NotoSansCJKsc-Regular.otf', b'font'), ('LICENSE-NotoSansCJK.txt', b'license')]:
        (fonts / name).write_bytes(data)
        row = {'path': 'static/fonts/' + name, 'size': len(data),
               'sha256': hashlib.sha256(data).hexdigest()}
        blob = b'blob ' + str(len(data)).encode('ascii') + b'\x00' + data
        profile['core_prepared_resources'].append({**row, 'git_blob_sha1': hashlib.sha1(blob).hexdigest()})
        expected.append({**row, 'path': 'python/' + row['path']})
      self.assertEqual(fontFiles(root, profile), expected)
      (fonts / 'NotoSansCJKsc-Regular.otf').write_bytes(b'FONT')
      with self.assertRaisesRegex(BuildConfigError, 'digest differs'):
        fontFiles(root, profile)
      profile['core_prepared_resources'].pop(0)
      with self.assertRaisesRegex(BuildConfigError, 'Missing or duplicate'):
        fontFiles(root, profile)

  def testOriginalGeneratedRecordCanSelectWholePriorModuleButNeverPatchFreshBytes(self):
    from vision_train_modular_receipts import recordProjection
    from vision_train_sbs_receipts import captureSource, selectPrevious
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      payload = base / 'payload'
      path = payload / 'site-packages/example-1.dist-info/RECORD'
      path.parent.mkdir(parents=True)
      lock = {'distributions': {'example': {'version': '1', 'owner': 'runtime.x',
              'download': {'url': 'https://example.invalid/a.whl', 'sha256': '8'*64}}}}
      def make(letter):
        raw = ('../../Scripts/x.exe,sha256=' + letter*43 + ',103\r\n'
               'example/__init__.py,sha256=' + 'b'*43 + ',7\r\n'
               'example-1.dist-info/RECORD,,\r\n').encode()
        path.write_bytes(raw)
        _, rows, omitted = recordProjection(raw)
        dist = {'example': {'version':'1','metadata_path':'example-1.dist-info',
                'record_sha256': hashlib.sha256(raw).hexdigest(), 'records': rows,
                'preparation_only_files': omitted}}
        files = fileRows(payload)
        source = captureSource('runtime.x', {'content_sha256':digestJson(files),'contract_sha256':'c'*64},
                               files, payload, dist, lock)
        return raw, dist, source
      oldRaw, _, old = make('a')
      writeRecord(base/'module-files.json',old['files'])
      material=packageMaterial(base,base/'media','runtime.x.tar.zst',files=fileRows(base))
      material['parts'][0]['source']={'kind':'github','repository':'jsdfhasuh/emo-vision-train-release',
                                     'release_id':100,'tag':'v1.1.0-r1','asset_id':101}
      oldPath = base / 'provenance.json'
      writeRecord(oldPath, old)
      prior = {k:old[k] for k in ('content_sha256','contract_sha256')}
      prior['ownership_receipt_sha256'] = digestJson(old)
      newRaw, dist, fresh = make('z')
      selected, diffs = selectPrevious(fresh, oldPath, prior, dist)
      self.assertEqual(selected['content_sha256'], old['content_sha256'])
      self.assertNotEqual(selected['content_sha256'], fresh['content_sha256'])
      self.assertIn('site-packages/example-1.dist-info/RECORD', diffs)
      self.assertEqual(path.read_bytes(), newRaw)
      self.assertNotEqual(newRaw, oldRaw)
      foreign = json.loads(canonicalJson(fresh))
      foreign['receipts']['site-packages/example-1.dist-info/RECORD']['wheel_sha256'] = '2'*64
      self.assertEqual(selectPrevious(foreign, oldPath, prior, dist), (foreign, {}))
      # A public P5 release includes original shards and a receipt hash, not a receipt artifact.
      public={**prior,'archive':material}
      missing=base/'not-published.json'
      recovered=selectPrevious(fresh,missing,public,dist,media=base/'media')
      self.assertEqual(recovered,(selected,diffs))
      self.assertEqual(selectPrevious(foreign,missing,public,dist,media=base/'media'),(foreign,{}))
      self.assertEqual(selectPrevious(fresh,missing,public,dist,media=base/'empty'),(fresh,{}))
      self.assertEqual(path.read_bytes(),newRaw)

  def testArchiveIsDeterministicAndShardsAreOneRealFrame(self):
    import io
    import os
    import zstandard
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      root = base / 'module'
      root.mkdir()
      for name in ('z', 'a', '中'):
        (root / name).write_bytes(bytes(range(250)) * 21)
      rows = fileRows(root)
      descriptor = packageMaterial(root, base / 'single', 'test.tar.zst', files=rows)
      for path in root.iterdir():
        os.utime(path, (1765000000, 1765000000))
      split = packageMaterial(root, base / 'parts', 'test.tar.zst', files=rows,
                              splitThreshold=150, partSize=125)
      self.assertGreater(len(split['parts']), 2)
      self.assertEqual(split['sha256'], descriptor['sha256'])
      stream = b''.join((base / 'parts' / p['name']).read_bytes() for p in split['parts'])
      self.assertEqual(stream, (base / 'single' / 'test.tar.zst').read_bytes())
      with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(stream)) as reader:
        with tarfile.open(fileobj=reader, mode='r|') as archive:
          for member, row in zip(archive, rows, strict=True):
            self.assertEqual((member.name, member.mode, member.mtime, member.uid, member.gid),
                             (row['path'], 0o644, 0, 0, 0))
            self.assertEqual(hashlib.sha256(archive.extractfile(member).read()).hexdigest(),
                             row['sha256'])

  def testPayloadChangeIsNotCompatibilityOrAReleaseProjection(self):
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      doc, rec = createFixture(base)
      manifestSha = doc['core']['manifest_sha256']
      (base / 'demo.resource/payload/resources/style.json').write_text('changed', encoding='utf-8')
      changed = fileRows(base / 'demo.resource/payload')
      self.assertNotEqual(digestJson(changed), rec['content_sha256'])
      self.assertEqual(digestJson(rec['contract']), rec['contract_sha256'])
      self.assertEqual(manifestSha, hashlib.sha256((base / 'core-input/core.json').read_bytes()).hexdigest())
      self.assertNotIn('files', rec)
      self.assertEqual(hashlib.sha256((base / 'demo.resource/module-files.json').read_bytes()).hexdigest(),
                       rec['content_sha256'])
      coreTable = json.loads((base / 'core-input/core-files.json').read_bytes())['files']
      self.assertEqual({r['path'] for r in coreTable},
                       {'VisionWorkshopCore.exe', '_internal/python312.dll', 'python/main.py',
                        'dependency-lock.json','core.json'})
      self.assertNotIn('core-files.json', (base / 'core-input/core.json').read_text(encoding='utf-8'))

  def testChangedInputsRejectAndPriorMaterialMustMatch(self):
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      doc, _ = createFixture(base)
      desc = doc['core']['archive']
      target = base / 'next'
      target.mkdir()
      self.assertEqual(bindPrevious(base / 'media', desc, target), desc)
      src = base / 'media' / desc['parts'][0]['name']
      raw = src.read_bytes()
      src.write_bytes(raw[:-1])
      (base / 'bad').mkdir()
      with self.assertRaises(BuildConfigError):
        bindPrevious(base / 'media', desc, base / 'bad')
      rows = fileRows(base / 'core-input')
      file = base / 'core-input/VisionWorkshopCore.exe'
      file.write_bytes(b'x' * file.stat().st_size)
      with self.assertRaises(BuildConfigError):
        packageMaterial(base / 'core-input', base / 'bad', 'changed.tar.zst', files=rows)

  def testLongModulePathKeepsLogicalMemberNames(self):
    with tempfile.TemporaryDirectory(dir=ioPath(tempfile.gettempdir())) as tmp:
      base = logicalPath(tmp)
      root = base / 'layout'
      for name in ('state/leases', 'modules', 'staging', 'cache'):
        (root / name).mkdir(parents=True)
      member = 'modules/runtime.paddle/payload/' + 'nested/' * 42 + 'kernel.h'
      path = ioPath(root / member)
      path.parent.mkdir(parents=True)
      path.write_bytes(b'header')
      rows = fileRows(root)
      self.assertEqual([r['path'] for r in rows], [member])
      packageMaterial(root, base / 'media', 'demo.tar.zst', files=rows)
      baselineZip(root, base / 'baseline.zip')
      with zipfile.ZipFile(base / 'baseline.zip') as archive:
        self.assertEqual(archive.read('VisionWorkshop/' + member), b'header')

  def testBaselineUnzipsOnItsOwnWithInitialLeaseDirectories(self):
    with tempfile.TemporaryDirectory() as tmp:
      base = Path(tmp)
      root = base / 'layout'
      for name in ('state/leases','state/snapshots','modules','staging','cache','versions/a'):
        (root / name).mkdir(parents=True, exist_ok=True)
      (root / 'VisionWorkshop.exe').write_bytes(b'root fixture')
      (root / 'versions/a/VisionWorkshopCore.exe').write_bytes(b'core fixture')
      (root / 'state/boot.ini').write_bytes(b'stable=' + b'a'*32 + b'|a\n')
      (root / 'state/snapshots' / ('a'*32+'.json')).write_bytes(b'{}')
      desc = baselineZip(root, base / 'baseline.zip')
      self.assertEqual(desc['file_count'], 4)
      with zipfile.ZipFile(base / 'baseline.zip') as archive:
        archive.extractall(base / 'independent')
      freshlyExtracted = base / 'independent/VisionWorkshop'
      self.assertTrue((freshlyExtracted / 'state/leases').is_dir())
      self.assertTrue((freshlyExtracted / 'versions/a/VisionWorkshopCore.exe').is_file())
      self.assertFalse((freshlyExtracted / 'release-manifest.json').exists())
      self.assertEqual(closure(['f'], {'f':{'requires':['r']}, 'r':{'requires':[]}}), ['f','r'])
