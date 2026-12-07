"""Release-backed inputs must remain usable without any Actions endpoint."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import vision_train_modular_release_origin as origin
from scripts import build_vision_train_core_bootloader as bootloader
from build_config import BuildConfigError
from vision_train_modular_reuse import readReuseSource


def canonical(j):
  return (json.dumps(j, sort_keys=True, separators=(',', ':'))+'\n').encode()


def digest(b):
  return hashlib.sha256(b).hexdigest()


class ReleaseInputsTest(unittest.TestCase):
  def setUp(self):
    self.tmp = TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.root = Path(self.tmp.name)
    self.tag = 'v7.1.3-preview.5'
    self.binary = b'guard with reviewed provenance'
    self.coreZip = b'test compact Core'
    self.mod = b'test compact module ZIP'
    build = {'app_sha':'1'*40,'packager_sha':'2'*40,'build_id':'7.1.3+preview5'}
    self.contract = dict.fromkeys(bootloader.ADMISSION_CONTRACT, 'unchanged')
    self.contract['upgrade_launcher_sha256'] = 'd'*64
    core = {'version':'7.1.3','build':build,'catalog':{'feature.demo':{}},
            'dependency_lock_sha256':digest(canonical({'lock':1})),
            'admission_bootloader_sha256':digest(self.binary),
            'core_update_launcher_sha256':self.contract['upgrade_launcher_sha256']}
    self.name = 'feature.demo-7.1.2.zip'
    def arc(name, data):
      return {'name':name,'bytes':len(data),'sha256':digest(data)}
    idx = {'build':build,'core':{'manifest_sha256':digest(canonical(core)),'archive':arc('Core.zip',self.coreZip)},
           'modules':[{'module_id':'feature.demo','manifest_sha256':'c'*64,'archive':arc(self.name,self.mod)}]}
    idxB = canonical(idx)
    self.pin = digest(idxB)
    summary = {'status':'BUILT','core_sha256':idx['core']['manifest_sha256'],'core':core,
               'source':{'commit':build['app_sha']},'packager':{'commit':build['packager_sha']},
               'dependency_lock':{'lock':1},
               'module_index':{'verified':True,'bytes':len(idxB),'sha256':self.pin},
               'module_archives':[{'path':self.name,'module_id':'feature.demo','manifest_sha256':'c'*64,
                                   'bytes':len(self.mod),'sha256':digest(self.mod),'verified':True,'compression':'zip/lzma'}]}
    ident = {'product':'VisionWorkshop','release_tag':self.tag,'core_version':'7.1.3',
             'build_id':build['build_id'],'candidate_run_id':373,'candidate_run_attempt':2,
             'builder_commit':build['packager_sha'],'application_commit':build['app_sha'],'product_status':'LIMITED'}
    b = io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
      z.writestr('build-evidence/'+origin.INVENTORY_MEMBER,canonical({'distributions':{},'provenance':{}}))
      z.writestr('build-evidence/reports/core-admission-runw.exe',self.binary)
      z.writestr('build-evidence/reports/core-admission-toolchain.json',
                 canonical({**self.contract,'bootloader_sha256':digest(self.binary)}))
    self.blobs = {origin.INDEX:idxB,origin.BUILD:canonical(summary),origin.IDENTITY:canonical(ident),
                  origin.PRODUCT:canonical({'status':'LIMITED','core_sha256':summary['core_sha256'],'build':build}),
                  'Core.zip':self.coreZip,self.name:self.mod,origin.EVIDENCE:b.getvalue()}
    self.blobs[origin.SUMS] = ''.join(digest(v)+'  '+k+'\n' for k,v in self.blobs.items()).encode()
    self.assets = [{'name':n,'size':len(b),'id':nId,'digest':'sha256:'+digest(b),'state':'uploaded'}
                   for nId,(n,b) in enumerate(self.blobs.items(),1)]
    self.release = {'id':42,'tag_name':self.tag,'draft':False,'assets':self.assets}
    self.routes = []
    def api(path,accept):
      self.routes.append(path)
      if path in ('/releases/tags/'+self.tag,'/releases/42'):
        return io.BytesIO(canonical(self.release))
      n = next(a['name'] for a in self.assets if path == '/releases/assets/'+str(a['id']))
      return io.BytesIO(self.blobs[n])
    self.ap = patch.object(origin,'api',side_effect=api)
    self.ap.start()
    self.addCleanup(self.ap.stop)
  def test_complete_and_select_guarded_binary(self):
    dst = self.root/'full'
    r = origin.prepare(self.tag,self.pin,dst)
    self.assertEqual(r['downloaded_bytes'],sum(map(len,self.blobs.values())))
    self.assertEqual((dst/'source-core.zip').read_bytes(), self.coreZip)
    self.assertEqual((dst/'modules'/self.name).read_bytes(), self.mod)
    self.assertTrue(all('/actions' not in p for p in self.routes))
    fresh = self.root/'fresh'
    fresh.write_bytes(b'fresh build')
    proof = {**self.contract,'bootloader_sha256':digest(fresh.read_bytes())}
    with self.assertRaises(BuildConfigError):
      bootloader.selectOriginalAdmission(dst,fresh,{**proof,'guard_source_sha256':'modified'})
    self.assertEqual(fresh.read_bytes(),b'fresh build')
    bootloader.selectOriginalAdmission(dst,fresh,proof)
    self.assertEqual(fresh.read_bytes(),self.binary)
    self.assertEqual(proof['admission_reused_from_release']['release_id'],42)
  def test_release_receipt_consumed_without_action_artifact_identity(self):
    dst = self.root/'full'
    origin.prepare(self.tag,self.pin,dst)
    contract = SimpleNamespace(canonical_json=canonical,manifest_digest=lambda j:digest(canonical(j)),validate_core=lambda _: None)
    ready = readReuseSource(dst,contract,{'feature.demo'})
    record = ready['receipt']['modules']['feature.demo']
    self.assertIn('release_asset',record)
    self.assertNotIn('artifact',record)
    self.assertEqual(ready['receipt']['release_origin']['index_sha256'],self.pin)
    record['release_asset']['id'] += 1
    (dst/'reuse-source.json').write_bytes(canonical(ready['receipt']))
    with self.assertRaisesRegex(BuildConfigError,'original Release asset'):
      readReuseSource(dst,contract,{'feature.demo'})
  def test_packaged_inventory_hash_and_legacy_record_pair(self):
    fresh, original = b'excA', b'excB'
    wheel = {'version':'2', 'url':'https://wheel', 'sha256':'a'*64}
    def inventory(data):
      return {'distributions':{'demo':{'metadata_path':'demo.dist-info','version':'2',
                                      'record_sha256':digest(data)}},'provenance':{'demo':wheel}}
    old = canonical(inventory(original))
    pre = 'build-evidence/'
    reports = pre+'modular-candidate/reports/'
    nested = pre+'modular-reuse/'
    packedName = 'packaged-installed-distributions.json'
    witness = {'distribution':'demo','version':'2','wheel':wheel,
               'path':'site-packages/demo.dist-info/RECORD','runtime_rows_identical':True,
               'preparation_only_lists_identical':True}
    mem = {pre+origin.INVENTORY_MEMBER:canonical(inventory(fresh)),
           nested+'source-installed-distributions.json':old,
           nested+'reuse-source.json':canonical({'installed_distributions':{'path':'source-installed-distributions.json',
                                                         'size':len(old),'sha256':digest(old)}}),
           reports+packedName:old}
    for side, raw in (('source',original),('fresh',fresh)):
      name = 'demo.'+side+'.RECORD'
      witness[side+'_record'] = {'size':len(raw),'sha256':digest(raw),'evidence_file':name}
      mem[reports+'module-reuse-receipts/feature.demo/'+name] = raw
    summary = {'core':{'catalog':{'feature.demo':{'distributions':{'demo':'2'}}}},
               'module_archives':[{'module_id':'feature.demo','reuse_from':{'staging_selection':{
                    'original_install_receipts_retained':[witness]}}}]}
    def select():
      b = io.BytesIO()
      with zipfile.ZipFile(b,'w') as z:
        for k,v in mem.items():
          z.writestr(k,v)
      with zipfile.ZipFile(b) as z:
        return origin.packagedInventory(z,summary)
    self.assertEqual(select(),inventory(original))
    mem[reports+'module-reuse-receipts/feature.demo/demo.source.RECORD'] = b'xxxx'
    with self.assertRaisesRegex(BuildConfigError,'witness bytes differ'):
      select()
    summary['packaged_installed_distributions'] = {'path':packedName,'size':len(old),'sha256':digest(old)}
    self.assertEqual(select(),inventory(original))
    mem[reports+packedName] = b'x'*len(old)
    with self.assertRaisesRegex(BuildConfigError,'build summary'):
      select()
  def test_lazy_modes(self):
    for mode, hasZip in (('metadataOnly',False),('modulesOnly',True)):
      dst = self.root/mode
      r = origin.prepare(self.tag,self.pin,dst,**{mode:True})
      self.assertNotIn(origin.EVIDENCE,r['downloaded_assets'])
      self.assertNotIn('Core.zip',r['downloaded_assets'])
      self.assertEqual((dst/'modules'/self.name).exists(),hasZip)
      self.assertEqual(r['assets'][self.name]['digest'],'sha256:'+digest(self.mod))
  def test_standalone_rebuild_reuses_only_original_startup_guard(self):
    dst = self.root/'admission'
    receipt = origin.prepare(self.tag, self.pin, dst, admissionOnly=True)
    self.assertEqual(set(receipt['downloaded_assets']), {origin.INDEX, origin.SUMS, origin.IDENTITY, origin.BUILD, origin.EVIDENCE})
    fresh = self.root/'fresh'
    fresh.write_bytes(b'new compilation')
    proof = {**self.contract, 'bootloader_sha256':digest(fresh.read_bytes())}
    bootloader.selectOriginalAdmission(dst, fresh, proof)
    self.assertEqual(fresh.read_bytes(), self.binary)
    self.assertEqual(proof['admission_reused_from_release']['index_sha256'], self.pin)
  def test_wrong_pin_draft_visibility_and_asset_byte_mismatch(self):
    with self.assertRaises(BuildConfigError):
      origin.prepare(self.tag,'0'*64,self.root/'pin')
    self.release['draft'] = True
    with patch.dict(os.environ,{'GH_TOKEN':''}), self.assertRaises(BuildConfigError):
      origin.prepare(self.tag,self.pin,self.root/'anon',releaseId=42)
    with patch.dict(os.environ,{'GH_TOKEN':'test-only'}):
      with self.assertRaises(BuildConfigError):
        origin.prepare(self.tag,self.pin,self.root/'draft-by-tag')
      r = origin.prepare(self.tag,self.pin,self.root/'draft-by-id',releaseId=42,metadataOnly=True)
      self.assertTrue(r['draft'])
    self.release['draft'] = False
    self.blobs[self.name] = b'X' * len(self.mod)
    with self.assertRaisesRegex(BuildConfigError,'Downloaded Release bytes differ'):
      origin.prepare(self.tag,self.pin,self.root/'bad-asset')
    self.assertFalse((self.root/'bad-asset'/'release-source.json').exists())
