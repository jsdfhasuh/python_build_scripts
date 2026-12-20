"""Small, complete two-module production-format catalog; data is deliberately not runnable."""

from pathlib import Path
import copy
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from build_records import fileHash
from build_config import BuildConfigError
from path_boundary import ioPath, logicalPath
from vision_train_sbs_archive import canonicalJson, digestJson, fileRows, packageMaterial
from vision_train_sbs_build import baselineZip, bindPrevious, moduleRecord, writeRecord
from vision_train_sbs_delivery import (ABI, ENTRY, expectedPair, initialBoot, readFile, readNotes,
    rebindBaseline, splitBaseline, validateCandidate)
from vision_train_sbs_revision import buildRevision


def sealedCandidate(path, *, installed=False, channel='preview', launcherPayload=None):
  root=Path(path); media=root/'media'; reports=root/'reports'; layout=root/'layout/VisionWorkshop'
  (reports/'shipped-wheel-evidence').mkdir(parents=True)
  core=layout/'versions/core-fixture'; core.mkdir(parents=True)
  for rel in ('modules','state/snapshots','state/leases','staging','cache'):
    (layout/rel).mkdir(parents=True,exist_ok=True)
  (layout/'VisionWorkshop.exe').write_bytes(b'not executable: fixture launcher')
  (core/ENTRY).write_bytes(b'not executable: fixture core')
  (core/'_internal').mkdir();(core/'_internal/python312.dll').write_bytes(b'not a real DLL')
  (core/'python').mkdir(); (core/'python/main.py').write_bytes(b'print("fixture")\n')
  writeRecord(core/'dependency-lock.json',{'python':ABI,'distributions':{}})
  lock_sha=fileHash(core/'dependency-lock.json')
  catalog,modules,selected={},{},{}
  for name,label in (('demo.resource','Style'),('demo.other','Other')):
    base=root/'module-staging'/name; payload=base/'payload'; (payload/'resources').mkdir(parents=True)
    (payload/'resources/style.json').write_bytes(canonicalJson({'name':name}))
    files=fileRows(payload)
    light=moduleRecord(name,{'kind':'resource','requires':[],'distributions':{},'import_roots':[]},
      {'consumer_distributions':{}},{'python':ABI,'distributions':{}},{'static/'+name:'resources/style.json'},files,base)
    writeRecord(base/'module.json',light);writeRecord(base/'module-files.json',files)
    archive=packageMaterial(base,media,name+'.tar.zst',files=fileRows(base))
    catalog[name]={'kind':'resource','label':label,'requires':[],'contract_sha256':light['contract_sha256']}
    receipt={'module_id':name,'content_sha256':light['content_sha256'],'contract_sha256':light['contract_sha256'],
             'files':files,'receipts':{}}
    writeRecord(reports/'shipped-wheel-evidence'/(name+'.json'),receipt)
    modules[name]={**catalog[name],'content_sha256':light['content_sha256'],'archive':archive,
                   'ownership_receipt_sha256':digestJson(receipt)}
    if installed and name=='demo.resource':
      selected[name]={'slot':'module-selected','content_sha256':light['content_sha256'],
                      'contract_sha256':light['contract_sha256']}
      shutil.copytree(base,layout/'modules'/name/'module-selected')
  source={'app_sha':'a'*40,'packager_sha':'b'*40}
  build='fixture-1';release={'channel':channel,'core_version':'1.2.0','release_revision':1}
  launcher = {}
  if launcherPayload is not None:
    (core/'launcher.bin').write_bytes(launcherPayload)
    launcher['launcher_sha256'] = fileHash(core/'launcher.bin')
  writeRecord(core/'core.json',{'protocol_version':5,'launcher_api':1,'state_format':1,'core_build_id':build,
      **launcher,
      'version':'1.2.0','source':source,'python':ABI,'entrypoint':ENTRY,'dependency_lock_sha256':lock_sha,
      'catalog':catalog,'python_paths':['python'],'dll_dirs':[],'preload_dlls':[],
      'entrypoints':[ENTRY,'python/main.py']})
  writeRecord(core/'core-files.json',{'files':fileRows(core)})
  arch=packageMaterial(core,media,'core-fixture.tar.zst',files=fileRows(core))
  identity={'manifest_sha256':fileHash(core/'core.json'),'inventory_sha256':fileHash(core/'core-files.json')}
  snap={'protocol_version':5,'core':{'slot':core.name,**identity},'modules':selected,'release':release,
        'materials':{'core':arch,'modules':{k:modules[k]['archive'] for k in selected}},'reason':'initial-install'}
  snap['id']=digestJson(snap)[:32]
  (layout/'state/boot.ini').write_bytes(initialBoot(snap));(layout/'state/install.lock').write_bytes(b'')
  writeRecord(layout/'state/snapshots'/(snap['id']+'.json'),snap);writeRecord(reports/'initial-snapshot.json',snap)
  baseline=baselineZip(layout,media/'VisionWorkshop-1.2.0-r1.zip')
  doc={'protocol_version':5,'launcher_api':1,'state_format':1,**release,'release_notes':'实际离线样本说明',
       'python':ABI,'entrypoint':ENTRY,'source':source,'core':{'core_build_id':build,'source':source,
       'dependency_lock_sha256':lock_sha,**identity,'archive':arch},'modules':modules,'baseline':baseline}
  for name in ('release-manifest.json','offline-bundle.json'):
    writeRecord(media/name,doc)
  writeRecord(reports/'sbs-build-summary.json',{'status':'BUILT','published':False,'source':source,
      'release':release,'core_manifest_sha256':identity['manifest_sha256'],'core_inventory_sha256':identity['inventory_sha256'],
      'module_count':len(modules),'snapshot':snap['id'],'launcher_sha256':fileHash(layout/'VisionWorkshop.exe'),
      'release_manifest_sha256':fileHash(media/'release-manifest.json')})
  return doc


class SealedCandidateTests(unittest.TestCase):
  def testOnlineCoreAndBaselineShareOneLauncher(self):
    with tempfile.TemporaryDirectory() as temp:
      doc = sealedCandidate(temp, launcherPayload=b'not executable: fixture launcher')
      self.assertEqual(validateCandidate(Path(temp)), doc)
    with tempfile.TemporaryDirectory() as temp:
      sealedCandidate(temp, launcherPayload=b'a different launcher')
      with self.assertRaisesRegex(BuildConfigError, 'launchers differ'):
        validateCandidate(Path(temp))

  def testCompleteCandidateWithSelectedOrUnselectedModule(self):
    for installed in (True,False):
      with tempfile.TemporaryDirectory() as temp:
        self.assertEqual(sealedCandidate(temp,installed=installed),validateCandidate(Path(temp)))

  def testRebindChangesOnlySourcesAndCleanInitialState(self):
    with tempfile.TemporaryDirectory() as temp:
      base=Path(temp);candidate=base/'old'; doc=sealedCandidate(candidate,installed=True)
      original=copy.deepcopy(doc);oldSnapshot=readFile(candidate/'reports/initial-snapshot.json')
      (candidate/'layout/VisionWorkshop/state/pending.old').write_bytes(b'not to ship')
      seq=1
      for component in [doc['core'],*doc['modules'].values()]:
        for part in component['archive']['parts']:
          part['source']={'kind':'github','repository':'jsdfhasuh/emo-vision-train-release',
                          'release_id':9,'tag':'v1.2.0-preview.1-r1','asset_id':seq}
          seq+=1
      rebound=rebindBaseline(candidate,doc,base/'bound')
      self.assertNotEqual(rebound['snapshot']['id'],oldSnapshot['id'])
      self.assertEqual(rebound['snapshot']['materials']['core'],doc['core']['archive'])
      self.assertEqual(rebound['snapshot']['materials']['modules']['demo.resource'],doc['modules']['demo.resource']['archive'])
      self.assertEqual(oldSnapshot,readFile(candidate/'reports/initial-snapshot.json'))
      self.assertEqual(original,validateCandidate(candidate))
      doc['release_notes']='swapped'
      with self.assertRaisesRegex(BuildConfigError,'Publication changed'):
        rebindBaseline(candidate,doc,base/'rejected')

  def testCandidateRejectsChangedNotesLostCatalogAndWrongArchiveEvenWithNewSummary(self):
    def overwrite(path,value):
      path.write_bytes(canonicalJson(value))
    for problem,expect in [('notes','evidence'),('incomplete','catalog'),('swapped','module material')]:
      with self.subTest(problem=problem),tempfile.TemporaryDirectory() as temp:
        p=Path(temp);doc=sealedCandidate(p)
        if problem=='notes':
          doc['release_notes']='invented after sealing'
        elif problem=='incomplete':
          del doc['modules']['demo.other']
        else:
          doc['modules']['demo.other']['archive']=doc['modules']['demo.resource']['archive']
        for filename in ('release-manifest.json','offline-bundle.json'):
          overwrite(p/'media'/filename,doc)
        if problem!='notes':
          s=readFile(p/'reports/sbs-build-summary.json');s['module_count']=len(doc['modules'])
          s['release_manifest_sha256']=fileHash(p/'media/release-manifest.json')
          overwrite(p/'reports/sbs-build-summary.json',s)
        with self.assertRaisesRegex(BuildConfigError,expect):
          validateCandidate(p)

  @unittest.skipUnless(os.name=='nt','Windows PowerShell clean-target test')
  def testSetupActuallyInstallsOrderedPartsAndRejectsTamperOrOverwrite(self):
    with tempfile.TemporaryDirectory(dir=ioPath(tempfile.gettempdir())) as temp:
      p=logicalPath(temp);c=p/'candidate';doc=sealedCandidate(c,installed=True);media=c/'media'
      original=doc['baseline'];z=media/original['parts'][0]['name']
      header = 'modules/runtime.paddle/' + 'nested/' * 42 + 'kernel.h'
      with zipfile.ZipFile(z, 'a') as archive:
        archive.writestr('VisionWorkshop/' + header, b'header')
      original = dict(original, size=z.stat().st_size, sha256=fileHash(z),
                      file_count=original['file_count'] + 1,
                      expanded_size=original['expanded_size'] + len(b'header'))
      parts,helper=splitBaseline(z,original,threshold=2000,partSize=1400)
      self.assertGreater(len(parts['parts']),1);self.assertFalse(z.exists())
      def run(*args):
        return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
              '-File',str(media/helper['name']),*map(str,args)],capture_output=True,timeout=30)
      out=p/'install';ok=run('-Destination',out)
      self.assertEqual(ok.returncode,0,ok.stderr)
      self.assertEqual((out/'state/boot.ini').read_bytes(),(c/'layout/VisionWorkshop/state/boot.ini').read_bytes())
      self.assertEqual(ioPath(out / header).read_bytes(), b'header')
      self.assertNotEqual(run('-Destination',out).returncode,0)
      merged=p/'complete.zip';ok=run('-OutputZip',merged);self.assertEqual(ok.returncode,0,ok.stderr)
      self.assertEqual(fileHash(merged),original['sha256'])
      bad=media/parts['parts'][0]['name'];bad.write_bytes(b'X'*bad.stat().st_size)
      self.assertNotEqual(run('-OutputZip',p/'bad.zip').returncode,0);self.assertFalse((p/'bad.zip').exists())
      self.assertEqual(list(p.glob('.vw-*')),[])

  @unittest.skipUnless(os.name == 'nt', 'Windows PowerShell clean-target test')
  def testSetupRejectsTraversalAndDuplicateAfterLongEntry(self):
    for invalid in ('../../escaped.txt', 'VISIONWORKSHOP.EXE'):
      with self.subTest(invalid=invalid), tempfile.TemporaryDirectory(dir=ioPath(tempfile.gettempdir())) as tmp:
        base = logicalPath(tmp)
        path = base / 'sample.zip'
        with zipfile.ZipFile(path, 'x') as archive:
          archive.writestr('VisionWorkshop/VisionWorkshop.exe', b'fixture')
          archive.writestr('VisionWorkshop/state/boot.ini', b'fixture')
          archive.writestr('VisionWorkshop/' + 'nested/' * 42 + 'test.h', b'header')
          archive.writestr('VisionWorkshop/' + invalid, b'forbidden')
          size = sum(item.file_size for item in archive.infolist())
        desc = dict(format='zip', file_count=4, expanded_size=size,
                    size=path.stat().st_size, sha256=fileHash(path))
        _, setup = splitBaseline(path, desc, threshold=500, partSize=500)
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
            '-File', str(base / setup['name']), '-Destination', str(base / 'install')],
            capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'Invalid ZIP entry' if invalid.startswith('..') else b'ExtractToFile',
                      result.stderr)
        self.assertFalse((base / 'install').exists())
        self.assertFalse((base / 'escaped.txt').exists())
        self.assertEqual(list(base.glob('.vw-*')), [])

  def testIndependentResourceRevisionStoresOriginalCoreButNewReleaseSource(self):
    for installed in (True,False):
      with self.subTest(installed=installed),tempfile.TemporaryDirectory() as temp:
        p=Path(temp);parent=p/'parent';original=sealedCandidate(parent,installed=installed)
        payload=p/'edited';shutil.copytree(parent/'module-staging/demo.resource/payload',payload)
        (payload/'resources/style.json').write_bytes(b'{"actual":2}\n')
        sources={'app_sha':'c'*40,'packager_sha':'d'*40}
        args=dict(moduleId='demo.resource',payload=payload,payloadHash=digestJson(fileRows(payload)),revision=2,
                  notes='资源样式更新',sources=sources)
        result=buildRevision(parent,p/'r2',**args)
        self.assertEqual(result['changed_files'],['resources/style.json'])
        new=validateCandidate(p/'r2');self.assertEqual(original['core'],new['core'])
        self.assertEqual(new['modules']['demo.other'],original['modules']['demo.other'])
        self.assertEqual(new['source'],sources);self.assertEqual(validateCandidate(parent),original)
        self.assertEqual(new['modules']['demo.resource']['contract_sha256'],original['modules']['demo.resource']['contract_sha256'])
        self.assertNotEqual(new['modules']['demo.resource']['archive']['sha256'],original['modules']['demo.resource']['archive']['sha256'])
        self.assertEqual(len(readFile(p/'r2/reports/initial-snapshot.json')['modules']),int(installed))
        with self.assertRaisesRegex(BuildConfigError,'change actual'):
          buildRevision(p/'r2',p/'nochange',**dict(args,revision=3))
        with self.assertRaisesRegex(BuildConfigError,'next integer'):
          buildRevision(parent,p/'gap',**dict(args,revision=3))
        (payload/'site-packages').mkdir();(payload/'site-packages/foreign.pth').write_bytes(b'changed')
        with self.assertRaisesRegex(BuildConfigError,'wheel/CRT/ownership'):
          buildRevision(parent,p/'forbidden',**dict(args,payloadHash=digestJson(fileRows(payload))))

  def testExactGitPairAndNonPlaceholderNotes(self):
    left={'commit':'1'*40,'dirty':False,'submodules_ready':True};right=dict(left,commit='2'*40)
    self.assertEqual(expectedPair(left,right,'1'*40,'2'*40),{'app_sha':'1'*40,'packager_sha':'2'*40})
    for wrong in (dict(right,dirty=True),dict(right,submodules_ready=False),dict(right,commit='3'*40)):
      with self.assertRaises(BuildConfigError):
        expectedPair(left,wrong,'1'*40,'2'*40)
    with tempfile.TemporaryDirectory() as temp:
      path=Path(temp)/'notes.md';path.write_bytes('发布说明：保留离线根入口。\n'.encode('utf-8-sig'))
      self.assertEqual(readNotes(path),'发布说明：保留离线根入口。')
      path.write_bytes(b'TBD')
      with self.assertRaises(BuildConfigError):
        readNotes(path)

  def testFrozenReportChecksCaseObservedPidMountedGenerationAndNativeDll(self):
    from path_boundary import ioPath
    from scripts.verify_vision_train_sbs_report import verifyReport
    with tempfile.TemporaryDirectory() as temp:
      p=Path(temp);c=p/'candidate';sealedCandidate(c)
      root=c/'layout/VisionWorkshop';snap=readFile(c/'reports/initial-snapshot.json');core=root/'versions'/snap['core']['slot']
      dll=core/'_internal/python312.dll'
      native={'path':str(dll),'bytes':dll.stat().st_size,'sha256':fileHash(dll)}
      row={'case':'core','status':'PASS','pid':123,'frozen':True,'python':ABI['version'],'platform':'win32',
           'executable':str(core/ENTRY),'result':{'fixture':True},'network_attempts':[],'python_files':[native],
           'native_files':[native],'runtime_identity':{'modules':{},'core_sha256':snap['core']['manifest_sha256'],
                                                       'generation':int(digestJson(snap)[:15],16)}}
      f=p/'test-report.json'
      args={'case':'core','expectedPid':123,'snapshotId':snap['id']}
      def verify(report, **overrides):
        f.write_bytes(canonicalJson(report))
        return verifyReport(root,f,**(args|overrides))
      def reportDll(evidence):
        return dict(row, python_files=[evidence], native_files=[evidence])
      self.assertEqual(verify(row)['report_sha256'],fileHash(f))
      if os.name=='nt':
        extended=reportDll(dict(native,path=str(ioPath(dll))))
        extended['executable']=str(ioPath(core/ENTRY))
        self.assertTrue(extended['executable'].startswith('\\\\?\\'))
        self.assertEqual(verify(extended)['report_sha256'],fileHash(f))
      for changed in ({'case':'pt'},{'expectedPid':124}):
        with self.assertRaises(BuildConfigError):
          verify(row,**changed)
      with self.assertRaises(BuildConfigError):
        verify(dict(row,runtime_identity=dict(row['runtime_identity'],generation=0)))
      wrong=core/'wrong.exe';shutil.copyfile(core/ENTRY,wrong)
      outside=p/ENTRY;outside.hardlink_to(core/ENTRY)
      otherDll=p/dll.name;otherDll.hardlink_to(dll)
      self.assertTrue(outside.samefile(core/ENTRY) and otherDll.samefile(dll))
      for label,bad in (
          ('wrong exe, same bytes',dict(row,executable=str(wrong))),
          ('out-of-slot exe hard link',dict(row,executable=str(outside))),
          ('out-of-slot dll hard link',reportDll(dict(native,path=str(otherDll)))),
          ('wrong dll hash',reportDll(dict(native,sha256='0'*64)))):
        with self.subTest(label=label),self.assertRaises(BuildConfigError):
          verify(bad)
      exe=core/ENTRY;exe.write_bytes(b'?'*exe.stat().st_size)
      with self.assertRaisesRegex(BuildConfigError,'pinned Core inventory'):
        verify(row)

  def testOfflineNestedAndOfficialOriginalSourcesArePreserved(self):
    with tempfile.TemporaryDirectory() as temp:
      root=Path(temp);old=root/'old';doc=sealedCandidate(old);base=old/'media'
      arch=doc['modules']['demo.other']['archive'];part=arch['parts'][0]
      original={'kind':'github','repository':'jsdfhasuh/emo-vision-train-release','release_id':8,
                'asset_id':133,'tag':'v1.2.0-preview.1-r1'}
      part['source']=original
      bound=bindPrevious(base,arch,root/'mirror');p=bound['parts'][0]
      self.assertEqual(p['original_source'],original)
      self.assertEqual(p['source']['path'],'materials/'+p['sha256']+'/'+p['name'])
      self.assertEqual(bindPrevious(root/'mirror',bound,root/'second'),bound)
      (root/'second'/p['source']['path']).unlink()
      with self.assertRaises(FileNotFoundError):
        bindPrevious(root/'second',bound,root/'missing')
      bad=copy.deepcopy(arch);bad['parts'][0]['source']['repository']='thirdparty/example'
      with self.assertRaises(BuildConfigError):
        bindPrevious(base,bad,root/'foreign')

  def testNewPackageOmitsRetiredProgramsWithoutDeletingCommonOrLegacyInputs(self):
    from vision_train_modular_build import copyApplication, P5_RETIRED_ENTRIES
    with tempfile.TemporaryDirectory() as temp:
      base=Path(temp);source=base/'src';(source/'vendor/anylabeling').mkdir(parents=True)
      (source/'vendor/anylabeling/__init__.py').write_bytes(b'')
      common={'main.py','module_contract.py','modular_update.py','update_storage.py','sbs_runtime.py'}
      for n in common|P5_RETIRED_ENTRIES:
        (source/n).write_bytes(b'# source fixture')
      old_tools={'scripts/capture_updater_states.py','scripts/verify_update_windows.py',
                 'scripts/benchmark_update_candidate.py','scripts/benchmark_labeling_interaction.py',
                 'scripts/benchmark_labeling_responsiveness.py','scripts/benchmark_labeling_session.py',
                 'scripts/prepare_desktop_weights.py','scripts/verify_kaggle_a3_live.py','scripts/verify_kaggle_a3_local.py'}
      kept_tools={'scripts/patchcore_pt_worker.py','scripts/verify_runtime_startup.py',
                  'scripts/run_dinov2_cloud.py','scripts/dinov2_onnx_worker.py',
                  'scripts/nested/verify_update_windows.py','ui/verify_update_windows.py'}
      for name in sorted(old_tools|kept_tools):
        path=source/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(name,encoding='utf-8')
      profile={'core_source_directories':['scripts','ui'],'core_resource_directories':[],
               'core_resource_files':[],
               'vendor':{'anylabeling':{'path':'vendor'}}}
      for p5 in (True,False):
        target=base/str(p5);copyApplication(source,target,profile,p5=p5)
        got={p.name for p in (target/'python').glob('*.py')}
        self.assertEqual(got,common if p5 else common|P5_RETIRED_ENTRIES)
        for name in sorted(old_tools|kept_tools):
          path=target/'python'/name
          if p5 and name in old_tools:
            self.assertFalse(path.exists(),name)
          else:
            self.assertEqual(path.read_text(encoding='utf-8'),name)
