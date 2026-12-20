"""Produce a new same-Core release containing an actual compatible module change, without freezing Core."""

import copy
import json
from pathlib import Path
import shutil
import tarfile
import zipfile

from build_config import validateFileName
from build_records import fileHash, gitState, rejectLinks
from vision_train_sbs_archive import BLOCK, canonicalJson, digestJson, fileRows, packageMaterial
from vision_train_sbs_build import baselineZip, bindPrevious, writeRecord
from vision_train_sbs_ocr import RESOURCE_PATHS
from vision_train_sbs_delivery import (ABI, ENTRY, _Parts, confirmPair, expectedPair, hashValue, initialBoot,
    notesText, partPath, readFile, readNotes, require, safeRelative, sourceIds, splitBaseline, validateCandidate)


def moduleEvidence(media, name, prior):
  """Read only the sealed light manifest and canonical inventory, not deployment staging or a receipt projection."""
  import zstandard
  paths=[partPath(media,p) for p in prior['archive']['parts']]
  with _Parts(paths) as raw, zstandard.ZstdDecompressor().stream_reader(raw,closefd=False) as stream:
    with tarfile.open(fileobj=stream,mode='r|') as tar:
      docs={}
      for entry in tar:
        if entry.name in ('module.json','module-files.json'):
          require(entry.isreg() and entry.name not in docs and 0<entry.size<=64*1024*1024,
                  'Invalid previous module evidence')
          docs[entry.name]=tar.extractfile(entry).read()
        if len(docs)==2:
          break
  require(len(docs)==2, 'Previous archive has no module metadata')
  light=json.loads(docs['module.json']);rows=json.loads(docs['module-files.json'])
  require(canonicalJson(rows)==docs['module-files.json'] and light['protocol_version']==5
          and light['module_id']==name and digestJson(rows)==light['content_sha256']==prior['content_sha256']
          and digestJson(light['contract'])==light['contract_sha256']==prior['contract_sha256'],
          'Previous module is not the declared content and compatibility contract')
  return light,rows


def validateChange(old, new, contract):
  before={r['path']:r for r in old};after={r['path']:r for r in new}
  changed=sorted(k for k in before.keys()|after.keys() if before.get(k)!=after.get(k))
  require(bool(changed),'A module revision must change actual payload bytes')
  require(not set(contract['resources']).intersection(RESOURCE_PATHS.values()),
          'OCR code, recipes and models require a reviewed joint build')
  roots={safeRelative(v) for v in contract['resources'].values()}
  def allowed(p):
    return not p.casefold().startswith(('site-packages/','native/','licenses/')) and any(
      p==base or p.startswith(base+'/') for base in roots)
  require(all(allowed(p) for p in changed),'Change affects wheel/CRT/ownership or an undeclared resource; issue a reviewed joint build')
  require(all(p in after for p in contract['entrypoints']) and all(
    any(p==base or p.startswith(base+'/') for p in after) for base in roots),
    'The replacement removes a required entry or resource; a different Core contract is required')
  return changed


def copyBase(media, baseline, layout, oldSlot=None):
  """Restore the sealed ZIP, not potentially used mutable state from another install. No shared writable slots."""
  paths=[partPath(media,p) for p in baseline['parts']]
  with _Parts(paths) as fd,zipfile.ZipFile(fd) as z:
    for member in z.infolist():
      relative=member.filename.removeprefix('VisionWorkshop/').rstrip('/')
      if not relative or relative=='state' or relative.startswith('state/'):
        continue
      if oldSlot and (relative==oldSlot or relative.startswith(oldSlot+'/')):
        continue
      target=layout/safeRelative(relative)
      if member.is_dir():
        target.mkdir(parents=True,exist_ok=True)
      else:
        target.parent.mkdir(parents=True,exist_ok=True)
        with z.open(member) as source,target.open('xb') as out:
          shutil.copyfileobj(source,out,BLOCK)
  for folder in ('modules','state/snapshots','state/leases','staging','cache'):
    (layout/folder).mkdir(parents=True,exist_ok=True)


def buildRevision(previous, output, *, moduleId, payload, payloadHash, revision, notes, sources, seal=None):
  oldRoot=Path(previous).resolve(); out=Path(output).resolve(); inputs=Path(payload).absolute()
  name=validateFileName(moduleId);hashValue(payloadHash);sourceIds(sources);notes=notesText(notes)
  rejectLinks(inputs);require(inputs.is_dir(),'Replacement payload directory is missing')
  require(not out.exists() and not out.is_relative_to(oldRoot) and not out.is_relative_to(inputs)
          and not inputs.resolve().is_relative_to(out),'Use a fresh independent output directory')
  old=validateCandidate(oldRoot,requireNotes='release_notes' in readFile(oldRoot/'media/release-manifest.json'))
  require(name in old['modules'] and type(revision) is int and revision==old['release_revision']+1,
          'Select an existing owner and the next integer revision of the same Core/channel')
  prior=old['modules'][name]
  light,original=moduleEvidence(oldRoot/'media',name,prior)
  rows=fileRows(inputs);require(digestJson(rows)==payloadHash,'Replacement payload does not match its supplied inventory hash')
  changed=validateChange(original,rows,light['contract'])
  media=out/'media';reports=out/'reports';receipts=reports/'shipped-wheel-evidence'
  media.mkdir(parents=True);receipts.mkdir(parents=True)
  doc=copy.deepcopy(old);doc.update(source=sources,release_revision=revision,release_notes=notes,python=ABI,entrypoint=ENTRY)
  doc.pop('baseline_bootstrap',None);doc.pop('downloader',None)
  doc['core']['archive']=bindPrevious(oldRoot/'media',old['core']['archive'],media)
  snap=readFile(oldRoot/'reports/initial-snapshot.json');snap.pop('id')
  snap['release']['release_revision']=revision;snap['materials']['core']=doc['core']['archive']
  layout=out/'layout/VisionWorkshop'
  slot='module-'+payloadHash[:24]+'-'+prior['contract_sha256'][:16]
  oldSlot='modules/'+name+'/'+snap['modules'][name]['slot'] if name in snap['modules'] else None
  copyBase(oldRoot/'media',old['baseline'],layout,oldSlot)
  core=readFile(layout/'versions'/snap['core']['slot']/'core.json')
  doc['core']['dependency_lock_sha256']=core['dependency_lock_sha256']
  prepared=layout/'modules'/name/slot if oldSlot else out/'module-staging'/name
  for row in rows:
    target=prepared/'payload'/safeRelative(row['path']);target.parent.mkdir(parents=True,exist_ok=True)
    with (inputs/row['path']).open('rb') as inputFile,target.open('xb') as outFile:
      shutil.copyfileobj(inputFile,outFile,BLOCK)
  light=dict(light,content_sha256=payloadHash)
  writeRecord(prepared/'module.json',light);writeRecord(prepared/'module-files.json',rows)
  allRows=[{'path':'payload/'+r['path'],'size':r['size'],'sha256':r['sha256']} for r in rows]
  allRows.extend({'path':n,'size':(prepared/n).stat().st_size,'sha256':fileHash(prepared/n)}
                 for n in ('module.json','module-files.json'))
  archive=packageMaterial(prepared,media,name+'-'+payloadHash[:20]+'-'+prior['contract_sha256'][:12]+'.tar.zst',
                          files=sorted(allRows,key=lambda r:r['path']))
  for mod,row in doc['modules'].items():
    oldReceipt=oldRoot/'reports/shipped-wheel-evidence'/(mod+'.json')
    if 'ownership_receipt_sha256' in row:
      require(fileHash(oldReceipt)==row['ownership_receipt_sha256'],'Wrong historical ownership receipt: '+mod)
      if mod!=name:
        shutil.copyfile(oldReceipt,receipts/(mod+'.json'))
    if mod==name:
      evidence=readFile(oldReceipt) if 'ownership_receipt_sha256' in row else None
      if evidence is None:
        require(not light['contract'].get('wheels'),'No sealed wheel ownership receipt; use a joint build')
        evidence={'module_id':name,'receipts':{},'contract_sha256':prior['contract_sha256']}
      require(evidence['module_id']==name and evidence['contract_sha256']==prior['contract_sha256'],
              'Wrong ownership evidence for replacement module')
      evidence.update(content_sha256=payloadHash,files=rows)
      writeRecord(receipts/(name+'.json'),evidence)
      row.update(content_sha256=payloadHash,archive=archive,ownership_receipt_sha256=digestJson(evidence))
    else:
      row['archive']=bindPrevious(oldRoot/'media',old['modules'][mod]['archive'],media)
    if mod in snap['modules']:
      snap['materials']['modules'][mod]=row['archive']
  if oldSlot:
    snap['modules'][name].update(slot=slot,content_sha256=payloadHash)
  snap['id']=digestJson(snap)[:32]
  writeRecord(layout/'state/snapshots'/(snap['id']+'.json'),snap);writeRecord(reports/'initial-snapshot.json',snap)
  (layout/'state/boot.ini').write_bytes(initialBoot(snap));(layout/'state/install.lock').write_bytes(b'')
  basePath=media/('VisionWorkshop-'+doc['core_version']+'-r'+str(revision)+'.zip')
  doc['baseline'],bootstrap=splitBaseline(basePath,baselineZip(layout,basePath))
  if bootstrap:
    doc['baseline_bootstrap']=bootstrap
  if seal is not None:
    seal()
  for filename in ('release-manifest.json','offline-bundle.json'):
    writeRecord(media/filename,doc)
  result={'status':'BUILT','protocol_version':5,'published':False,'kind':'module-only',
    'source':sources,'release':snap['release'],'snapshot':snap['id'],'core_slot':snap['core']['slot'],
    'module_count':len(doc['modules']),'core_manifest_sha256':doc['core']['manifest_sha256'],
    'core_inventory_sha256':doc['core']['inventory_sha256'],'core_build_id':doc['core']['core_build_id'],
    'core_source':doc['core']['source'],'launcher_sha256':fileHash(layout/'VisionWorkshop.exe'),
    'release_manifest_sha256':fileHash(media/'release-manifest.json'),'changed_module':name,'changed_files':changed,
    'reused_module_archives':sorted(set(doc['modules'])-{name}),'parent_catalog_sha256':fileHash(oldRoot/'media/release-manifest.json')}
  writeRecord(reports/'sbs-build-summary.json',result)
  return result


def runRevision(args):
  from vision_train_modular_build import ROOT
  app=args.source_root.resolve()
  ids=expectedPair(gitState(app),gitState(ROOT),args.expect_app_sha,args.expect_packager_sha)
  return buildRevision(args.from_candidate,args.output,moduleId=args.module_id,payload=args.payload_dir,
    payloadHash=args.payload_sha256,revision=args.release_revision,notes=readNotes(args.release_notes),
    sources=ids,seal=lambda:confirmPair(app,ROOT,ids))
