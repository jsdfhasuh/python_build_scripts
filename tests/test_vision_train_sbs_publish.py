import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from build_config import BuildConfigError
from scripts.prepare_visionworkshop_modular_release import package_downloader
import vision_train_sbs_publish as pub


def sha(raw):
  return hashlib.sha256(raw).hexdigest()


def blob(name, body):
  return {'name':name,'size':len(body),'sha256':sha(body),'source':{'kind':'offline','path':name}}


def archive(name, data):
  return {'format':'tar.zst','size':len(data),'sha256':sha(data),'file_count':1,
          'expanded_size':len(data),'parts':[blob(name,data)]}


class Repository:
  def __init__(self):
    self.rows = {}
    self.files = {}
    self.order = []
    self.events = []
    self.nextId = 721
    self.modify = None

  def releases(self):
    self.events.append('list')
    return list(map(copy.deepcopy,self.rows.values()))

  def byId(self, rid):
    return copy.deepcopy(self.rows[rid])

  def assets(self, rid):
    rows = [copy.deepcopy(a) for a,_ in self.files[rid].values()]
    if self.modify:
      rows = self.modify(rid,rows)
    return rows

  def create(self, tag, notes):
    rid = 400 + len(self.rows)
    self.events.append('create')
    self.rows[rid] = {'id':rid,'tag_name':tag,'prerelease':'-preview.' in tag,
                      'draft':True,'body':notes}
    self.files[rid] = {}
    return self.byId(rid)

  def put(self,rid,name,data):
    aid = self.nextId
    self.nextId += 1
    row = {'name':name,'size':len(data),'id':aid,'state':'uploaded','digest':'sha256:'+sha(data)}
    self.files[rid][name] = (row,data)
    return copy.deepcopy(row)

  def upload(self, rid, path):
    self.events.append('upload')
    self.order.append(path.name)
    if path.name in self.files[rid]:
      raise AssertionError('overwrite')
    return self.put(rid,path.name,path.read_bytes())

  def draftAsset(self,aid):
    return next(body for files in self.files.values() for a,body in files.values() if a['id']==aid)

  def publish(self,rid, *, makeLatest=False):
    self.madeLatest=makeLatest
    self.events.append('publish')
    self.rows[rid]['draft'] = False
    return self.byId(rid)

  def publicManifest(self,tag):
    self.events.append('public')
    return next(self.files[i][pub.MANIFEST][1] for i,r in self.rows.items()
                if r['tag_name']==tag and not r['draft'])

  def publicDownload(self,tag,row,*,prefix=False):
    data=next(self.files[i][row['name']][1] for i,r in self.rows.items()
              if r['tag_name']==tag and not r['draft'])
    return data[:1] if prefix else data


class ReleaseCases(unittest.TestCase):
  def setUp(self):
    self.tmp = tempfile.TemporaryDirectory()
    self.addCleanup(self.tmp.cleanup)
    self.path=Path(self.tmp.name)
    self.root=self.path/'candidate'
    media=self.root/'media'
    media.mkdir(parents=True)
    (self.root/'reports').mkdir()
    self.downloader=self.path/pub.DOWNLOADER
    package_downloader(self.downloader)
    self.tag='v1.1.0-preview.1-r1'
    self.repo=Repository()
    self.ids={'app_sha':'a'*40,'packager_sha':'b'*40}
    self.doc={'protocol_version':5,'launcher_api':1,'state_format':1,'core_version':'1.1.0',
              'channel':'preview','release_revision':1,'release_notes':'Reviewed fixes.\n第二行',
              'entrypoint':'VisionWorkshopCore.exe',
              'python':{'version':'3.12.10','abi':'cp312','platform':'win_amd64'},
              'source':self.ids,'core':{'core_build_id':'a1','source':self.ids,
              'manifest_sha256':'1'*64,'inventory_sha256':'2'*64,'archive':archive('core.tar.zst',b'core')},
              'modules':{'resource.yolo':{'archive':archive('yolo.tar.zst',b'yolo'),
                                          'content_sha256':'3'*64,'contract_sha256':'4'*64}}}
    (media/'core.tar.zst').write_bytes(b'core')
    (media/'yolo.tar.zst').write_bytes(b'yolo')
    self.proof=self.root/'reports/sbs-build-summary.json'
    self.proof.write_text(json.dumps({'source':self.ids,'published':False,'launcher_sha256':'0'*64}))
    self.history = []

  def validate(self, root):
    self.assertEqual(root,self.root)
    return copy.deepcopy(self.doc)

  def rebind(self, root, doc, dest):
    self.assertEqual(root,self.root); self.assertEqual(self.repo.events[-1],'upload')
    dest.mkdir()
    path=dest/'VisionWorkshop.zip'
    snap={'materials':{'core':doc['core']['archive'],'modules':{
        'resource.yolo':doc['modules']['resource.yolo']['archive']}}}
    self.assertTrue(all(p['source']['asset_id']>0 for p in pub.parts(doc)))
    with zipfile.ZipFile(path,'x') as z:
      z.writestr('VisionWorkshop/state/snapshots/s.json',pub.canonicalJson(snap))
    r=pub.record(path)
    p={**r,'source':{'kind':'offline','path':path.name}}
    return {'baseline':{'format':'zip','size':r['size'],'sha256':r['sha256'],'file_count':1,
                        'expanded_size':len(pub.canonicalJson(snap)),'parts':[p]},
            'bootstrap':None,'snapshot':snap}

  def pin(self):
    return pub.inputs(self.root,self.tag,self.downloader,self.history,validate=self.validate)[1]

  def runPublish(self,pin=None,**kwargs):
    return pub.releaseCandidate(self.root,self.tag,self.downloader,self.path/'out',self.history,
      self.pin() if pin is None else pin,self.repo,validate=self.validate,rebind=kwargs.get('rebind',self.rebind))

  def historical(self, missing=False):
    tag=self.tag
    ref=self.repo.create(tag,'old')
    self.repo.rows[ref['id']]['draft']=False
    m=self.doc['modules']['resource.yolo']['archive']['parts'][0]
    old=self.repo.put(ref['id'],m['name'],b'yolo')
    h={'protocol_version':5,'core':{'archive':{'parts':[]}},'modules':{
        'resource.yolo':{'archive':{'parts':[{**m,'source':pub.source(ref,old)}]}}}}
    self.history=[self.path/'historical.json']
    self.history[0].write_bytes(pub.canonicalJson(h))
    self.tag='v1.1.0-preview.1-r2'; self.doc['release_revision']=2
    if missing:
      del self.repo.files[ref['id']][m['name']]
    return ref['id'],old['id']

  def stageStable(self):
    self.tag='v1.1.0-r1'; self.doc['channel']='stable'
    out=self.path/'out'
    result=pub.releaseCandidate(self.root,self.tag,self.downloader,out,self.history,self.pin(),self.repo,
                               validate=self.validate,rebind=self.rebind,stageOnly=True)
    sealed=json.loads((out/'sealed-receipt.json').read_bytes())
    self.assertEqual(pub.digestJson(sealed),result['receipt_sha256'])
    self.assertFalse(result['published']); self.assertEqual(sealed['source'],self.ids)
    self.assertFalse('publish' in self.repo.events or 'public' in self.repo.events)
    return result['release_id'],sealed,result['receipt_sha256']

  def test_sealed_stable_waits_for_review_and_publishes_same_id_exactly_once(self):
    rid,receipt,digest=self.stageStable()
    before=(self.repo.events.count('create'),self.repo.events.count('upload'))
    self.assertTrue(pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)['published'])
    self.assertEqual(before,(self.repo.events.count('create'),self.repo.events.count('upload')))
    self.assertEqual(self.repo.events.count('publish'),1)
    self.assertTrue(self.repo.madeLatest)
    with self.assertRaisesRegex(BuildConfigError,'state changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertEqual(self.repo.events.count('publish'),1)

  def test_reviewed_stage_rejects_wrong_id_or_modified_receipt(self):
    rid,receipt,digest=self.stageStable()
    with self.assertRaisesRegex(BuildConfigError,'Wrong sealed draft'):
      pub.publishReviewedDraft(rid+1,self.tag,receipt,digest,self.repo)
    wrong=copy.deepcopy(receipt); wrong['source']['app_sha']='f'*40
    with self.assertRaisesRegex(BuildConfigError,'receipt SHA-256'):
      pub.publishReviewedDraft(rid,self.tag,wrong,digest,self.repo)
    self.assertNotIn('publish',self.repo.events)

  def test_reviewed_stage_rejects_same_bytes_replacement_or_addition(self):
    rid,receipt,digest=self.stageStable()
    a=self.repo.files[rid][pub.DOWNLOADER][0]; old=a['id']; a['id']+=2000
    with self.assertRaisesRegex(BuildConfigError,'membership or identity changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    a['id']=old; self.repo.put(rid,'unexpected.zip',b'extra')
    with self.assertRaisesRegex(BuildConfigError,'membership or identity changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertNotIn('publish',self.repo.events)

  def test_reviewed_stage_rejects_changed_body_or_manifest_bytes(self):
    rid,receipt,digest=self.stageStable();rel=self.repo.rows[rid]; orig=rel['body']
    rel['body']='external'
    with self.assertRaisesRegex(BuildConfigError,'membership or identity changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    rel['body']=orig
    m,_=self.repo.files[rid][pub.MANIFEST]
    self.repo.files[rid][pub.MANIFEST]=(m,b'x'*m['size'])
    with self.assertRaisesRegex(BuildConfigError,'manifest bytes changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertNotIn('publish',self.repo.events)

  def test_reviewed_stage_stops_on_competing_draft_before_publish(self):
    rid,receipt,digest=self.stageStable();self.repo.create(self.tag,'other')
    with self.assertRaisesRegex(BuildConfigError,'Competing release'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertNotIn('publish',self.repo.events)

  def test_reviewed_stage_rechecks_reused_asset_and_refuses_unknown_publish_retry(self):
    old,_=self.historical(); self.doc['release_revision']=1
    rid,receipt,digest=self.stageStable()
    row=self.repo.files[old]['yolo.tar.zst'][0]; size=row['size']; row['size']+=1
    with self.assertRaisesRegex(BuildConfigError,'origin changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertNotIn('publish',self.repo.events);row['size']=size
    original=self.repo.publish
    def uncertain(rid,*,makeLatest=False):
      original(rid,makeLatest=makeLatest); raise TimeoutError('lost response')
    self.repo.publish=uncertain
    with self.assertRaisesRegex(BuildConfigError,'outcome may be unknown'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    with self.assertRaisesRegex(BuildConfigError,'state changed'):
      pub.publishReviewedDraft(rid,self.tag,receipt,digest,self.repo)
    self.assertEqual(self.repo.events.count('publish'),1)

  def test_sealed_order_visible_once_and_bytes(self):
    result=self.runPublish()
    self.assertEqual(self.repo.order,['core.tar.zst','yolo.tar.zst','VisionWorkshop.zip',
                     pub.DOWNLOADER,pub.MANIFEST,pub.OFFLINE,pub.SUMS])
    self.assertEqual(self.repo.events.count('publish'),1)
    self.assertEqual(self.repo.events[-1],'public')
    rid=result['release_id']
    self.assertEqual(result['uploaded_bytes'],sum(len(b) for _,b in self.repo.files[rid].values()))
    with zipfile.ZipFile(self.path/'out/baseline/VisionWorkshop.zip') as z:
      self.assertNotIn(pub.MANIFEST,z.namelist())
      snap=json.loads(z.read(z.namelist()[0]))
    ext=json.loads(self.repo.publicManifest(self.tag))
    self.assertEqual(snap['materials']['core'],ext['core']['archive'])
    self.assertEqual(ext['release_notes'],self.doc['release_notes'])
    self.assertEqual(self.repo.files[rid][pub.MANIFEST][1],self.repo.files[rid][pub.OFFLINE][1])

  def test_public_history_mirror_reaches_sealed_stable_draft_without_flat_copy(self):
    from test_vision_train_sbs_delivery import sealedCandidate
    from vision_train_sbs_build import bindPrevious
    from vision_train_sbs_delivery import validateCandidate

    root=self.path/'stable'
    media=root/'media'
    doc=sealedCandidate(root,channel='stable')
    module=doc['modules']['demo.resource']
    archive=copy.deepcopy(module['archive'])
    part=archive['parts'][0]
    previous=self.path/'previous'
    previous.mkdir()
    original=previous/part['name']
    (media/part['name']).rename(original)
    old=self.repo.create('v1.1.0-r1','previous')
    self.repo.rows[old['id']]['draft']=False
    part['source']=pub.source(old,self.repo.put(old['id'],part['name'],original.read_bytes()))
    prior={'protocol_version':5,'core':{'archive':{'parts':[]}},'modules':{
        'demo.resource':{**module,'archive':archive}}}
    history=previous/pub.MANIFEST
    history.write_bytes(pub.canonicalJson(prior))
    module['archive']=bindPrevious(previous,archive,media)
    self.assertFalse((media/part['name']).exists())
    for name in (pub.MANIFEST,pub.OFFLINE):
      (media/name).write_bytes(pub.canonicalJson(doc))
    proof=root/'reports/sbs-build-summary.json'
    summary=json.loads(proof.read_bytes())
    summary['release_manifest_sha256']=sha((media/pub.MANIFEST).read_bytes())
    proof.write_bytes(pub.canonicalJson(summary))
    tag='v1.2.0-r1'
    _,pin,_=pub.inputs(root,tag,self.downloader,[history],validate=validateCandidate)
    self.assertEqual(pin['history_sha256'],[sha(history.read_bytes())])
    out=self.path/'new-draft'
    result=pub.releaseCandidate(root,tag,self.downloader,out,[history],pin,self.repo,
                                validate=validateCandidate,stageOnly=True)
    self.assertFalse(result['published'])
    self.assertEqual(sha((out/'sealed-receipt.json').read_bytes()),result['receipt_sha256'])
    self.assertNotIn(part['name'],self.repo.order)
    sealed=json.loads((out/pub.MANIFEST).read_bytes())
    now=sealed['modules']['demo.resource']['archive']['parts'][0]
    self.assertEqual(now['source'],part['source'])
    self.assertNotIn('publish',self.repo.events)

  def test_mirror_fallback_uses_verified_local_part_and_rejects_other_paths_before_create(self):
    self.historical(missing=True)
    part=self.doc['modules']['resource.yolo']['archive']['parts'][0]
    for bad in ('../yolo.tar.zst','materials/wrong/yolo.tar.zst'):
      part['source']['path']=bad
      with self.assertRaisesRegex(BuildConfigError,'Unvalidated local candidate'):
        self.pin()
    media=self.root/'media'
    part['source']['path']='materials/'+part['sha256']+'/'+part['name']
    local=media/part['source']['path']
    local.parent.mkdir(parents=True)
    (media/part['name']).rename(local)
    result=self.runPublish()
    self.assertEqual(self.repo.files[result['release_id']][part['name']][1],b'yolo')

  def test_history_id_reused_no_upload(self):
    rid,aid=self.historical()
    result=self.runPublish()
    self.assertNotIn('yolo.tar.zst',self.repo.order)
    self.assertEqual((result['historical_shards'],result['reused_bytes']),(1,4))
    s=json.loads(self.repo.publicManifest(self.tag))['modules']['resource.yolo']['archive']['parts'][0]['source']
    self.assertEqual((s['release_id'],s['asset_id']),(rid,aid))

  def test_missing_history_uses_candidate_bytes_and_new_id(self):
    rid,aid=self.historical(True)
    result=self.runPublish()
    self.assertIn('yolo.tar.zst',self.repo.order)
    s=json.loads(self.repo.publicManifest(self.tag))['modules']['resource.yolo']['archive']['parts'][0]['source']
    self.assertEqual(s['release_id'],result['release_id']);self.assertNotEqual(s['asset_id'],aid)

  def test_equal_key_different_tag_refuses_before_create(self):
    self.repo.create('v1.1.0-preview.7-r1','existing')
    self.repo.events.clear()
    with self.assertRaisesRegex(BuildConfigError,'already exists'): self.runPublish()
    self.assertNotIn('create',self.repo.events)

  def test_cannot_skip_revision(self):
    self.tag='v1.1.0-preview.1-r3'; self.doc['release_revision']=3
    with self.assertRaisesRegex(BuildConfigError,'revision'): self.runPublish()
    self.assertNotIn('create',self.repo.events)

  def test_candidate_evidence_mutation_fails_before_remote(self):
    pin=self.pin(); self.proof.write_bytes(self.proof.read_bytes()+b'\n')
    with self.assertRaisesRegex(BuildConfigError,'reviewed inputs changed'): self.runPublish(pin)
    self.assertFalse(self.repo.events)

  def test_fails_without_reviewed_notes(self):
    self.doc['release_notes']=' \n'
    with self.assertRaisesRegex(BuildConfigError,'release notes'):self.pin()

  def test_downloader_zip_bound_to_exact_packager_sources(self):
    self.downloader.unlink()
    with zipfile.ZipFile(self.downloader,'x') as z: z.writestr('download.ps1',b'not the accepted release')
    with self.assertRaisesRegex(BuildConfigError,'downloader ZIP'):self.pin()

  def test_substituted_shard_during_upload_stops_new_draft(self):
    (self.root/'media/core.tar.zst').write_bytes(b'fake')
    with self.assertRaisesRegex(BuildConfigError,'independent shards'):self.runPublish()
    self.assertEqual(self.repo.order,['core.tar.zst'])
    self.assertTrue(self.repo.rows[400]['draft'])

  def test_baseline_binding_failure_not_resumed(self):
    def fail(*_): raise ValueError('standing candidate no longer agrees')
    with self.assertRaisesRegex(BuildConfigError,'seal baseline'):self.runPublish(rebind=fail)
    self.assertNotIn('publish',self.repo.events)
    self.assertTrue(self.repo.rows[400]['draft'])
    with self.assertRaisesRegex(BuildConfigError,'new output directory'):self.runPublish()
    with self.assertRaisesRegex(BuildConfigError,'already exists'):
      pub.releaseCandidate(self.root,self.tag,self.downloader,self.path/'out2',self.history,
        self.pin(),self.repo,validate=self.validate,rebind=self.rebind)

  def test_changed_historical_identity_at_final_verification_stops(self):
    rid,_ = self.historical()
    visits = []
    def modify(ident,rows):
      if ident==rid:
        visits.append(ident)
        if len(visits)>1: rows[0]['id']+=99
      return rows
    self.repo.modify=modify
    with self.assertRaisesRegex(BuildConfigError,'changed before publication'):self.runPublish()
    self.assertNotIn('publish',self.repo.events)

  def test_extra_draft_asset_blocks(self):
    self.repo.modify=lambda _,rows:rows+[{'name':'unexpected','id':99999}]
    with self.assertRaisesRegex(BuildConfigError,'membership changed'):self.runPublish()
    self.assertNotIn('publish',self.repo.events)

  def test_historical_wrong_bytes_under_existing_id_do_not_fallback(self):
    rid,_=self.historical()
    self.repo.files[rid]['yolo.tar.zst'][0]['size']+=1
    with self.assertRaisesRegex(BuildConfigError,'Historical asset ID changed content'):self.runPublish()
    self.assertNotIn('yolo.tar.zst',self.repo.order)
    self.assertNotIn('publish',self.repo.events)

  def test_racing_second_tag_for_same_release_key_stops_before_publication(self):
    initial=self.repo.releases
    def listing():
      rows=initial()
      if rows: rows+=[{**rows[0], 'id':8935,'tag_name':'v1.1.0-preview.8-r1'}]
      return rows
    self.repo.releases=listing
    with self.assertRaisesRegex(BuildConfigError,'Competing release'):self.runPublish()
    self.assertNotIn('publish',self.repo.events)

  def test_published_smoke_failure_never_publishes_again(self):
    self.repo.publicManifest=lambda tag:b'wrong'
    with self.assertRaisesRegex(BuildConfigError,'post-publication public entry'):self.runPublish()
    self.assertEqual(self.repo.events.count('publish'),1)
    self.assertFalse(self.repo.rows[400]['draft'])

  def test_unknown_publish_outcome_stops_without_retry(self):
    real=self.repo.publish
    def uncertain(rid):
      real(rid)
      raise TimeoutError('timeout after server accepted')
    self.repo.publish=uncertain
    with self.assertRaisesRegex(BuildConfigError,'outcome may be unknown'):self.runPublish()
    self.assertEqual(self.repo.events.count('publish'),1)
    self.assertFalse(self.repo.rows[400]['draft'])

  def test_output_inside_candidate_rejected_before_remote(self):
    with self.assertRaisesRegex(BuildConfigError,'outside the immutable candidate'):
      pub.releaseCandidate(self.root,self.tag,self.downloader,self.root/'stage',[],self.pin(),
                           self.repo,validate=self.validate,rebind=self.rebind)
    self.assertFalse(self.repo.events)

  def test_gh_adapter_uses_pagination_and_immutable_upload_id(self):
    gh=pub.GitHub()
    with patch.object(gh,'call',return_value=[]) as call:
      gh.assets(91); call.assert_called_with('repos/'+pub.REPO+'/releases/91/assets?per_page=100',pages=True)
      p=self.root/'media/yolo.tar.zst';gh.upload(91,p)
      self.assertIn('releases/91/assets?name=yolo.tar.zst',call.call_args.args[0])
      self.assertNotIn('--clobber',str(call.call_args))

  def test_two_entry_points_share_offline_preflight_and_no_default_publish(self):
    import portable_release
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
    self.addCleanup(sys.path.remove,sys.path[0])
    import visionworkshop_wizard
    with patch.object(pub,'main',return_value=0) as run:
      self.assertEqual(portable_release.main(['p5-release','--write-pin','x']),0)
      self.assertEqual(visionworkshop_wizard.main(['p5-release','--write-pin','y']),0)
      self.assertEqual([c.args for c in run.call_args_list],[(['--write-pin','x'],),(['--write-pin','y'],)])

  def test_offline_candidate_validator_rebind_downloader_and_first_snapshot(self):
    from test_vision_train_sbs_delivery import sealedCandidate
    from vision_train_sbs_delivery import rebindBaseline
    from vision_train_sbs_delivery import validateCandidate
    sealed=self.path/'sealed'
    doc=sealedCandidate(sealed,installed=True)
    tag='v1.2.0-preview.1-r1'
    first=(sealed/'reports/initial-snapshot.json').read_bytes()
    pin=pub.inputs(sealed,tag,self.downloader,validate=validateCandidate)[1]
    def rebind(root,material,dest):
      return rebindBaseline(root,material,dest,threshold=1700,partSize=1200)
    out=self.path/'stage'
    res=pub.releaseCandidate(sealed,tag,self.downloader,out,[],pin,self.repo,
                             validate=validateCandidate,rebind=rebind)
    self.assertTrue(res['published'])
    self.assertEqual((sealed/'reports/initial-snapshot.json').read_bytes(),first)
    manifest=json.loads(self.repo.publicManifest(tag))
    self.assertEqual(manifest['source'],doc['source'])
    self.assertEqual(manifest['baseline_bootstrap']['name'],'VisionWorkshop-Setup.ps1')
    self.assertEqual(manifest['baseline_bootstrap']['source']['kind'],'github')
    files=self.repo.files[res['release_id']]
    full=b''.join(files[p['name']][1] for p in manifest['baseline']['parts'])
    self.assertEqual(sha(full),manifest['baseline']['sha256'])
    with zipfile.ZipFile(io.BytesIO(full)) as z:
      snaps=[n for n in z.namelist() if '/state/snapshots/' in n and n.endswith('.json')]
      self.assertEqual(len(snaps),1)
      snapshot=json.loads(z.read(snaps[0]))
      self.assertEqual(snapshot['materials']['core'],manifest['core']['archive'])
      self.assertEqual(snapshot['materials']['modules']['demo.resource'],
                       manifest['modules']['demo.resource']['archive'])
      self.assertIn(snapshot['id'].encode('ascii'),z.read('VisionWorkshop/state/boot.ini'))
      self.assertFalse(any(n.endswith(('release-manifest.json','offline-bundle.json')) for n in z.namelist()))
    if os.name == 'nt':
      blobDir=self.path/'api-fixture'; blobDir.mkdir()
      for asset,body in files.values(): (blobDir/str(asset['id'])).write_bytes(body)
      fixture={'release':self.repo.byId(res['release_id']),'assets':self.repo.assets(res['release_id'])}
      (blobDir/'fixture.json').write_bytes(pub.canonicalJson(fixture))
      ps=Path(__file__).resolve().parents[1]/'scripts/visionworkshop-downloader/verify-p5-fixture.ps1'
      media=self.path/'prepared'
      p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                        '-File',str(ps),str(blobDir),str(media)],capture_output=True,timeout=60)
      self.assertEqual(p.returncode,0,p.stdout.decode(errors='replace')+p.stderr.decode(errors='replace'))
      self.assertEqual(set(p.name for p in (media/tag).iterdir()),set(files))
      for name,(_,body) in files.items(): self.assertEqual((media/tag/name).read_bytes(),body)
