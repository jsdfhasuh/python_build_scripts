"""P5 candidate evidence, verified file locations, and final baseline rebinding.

All preparation is local. This module never creates a release or calls a hosting API.
"""

import base64
from bisect import bisect_right
import copy
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
import zipfile

from build_config import BuildConfigError
from build_config import validateFileName
from build_records import fileHash, rejectLinks
from vision_train_sbs_archive import BLOCK, PART_SIZE, SPLIT_THRESHOLD, canonicalJson, digestJson


ABI = {'version': '3.12.10', 'abi': 'cp312', 'platform': 'win_amd64'}
ENTRY = 'VisionWorkshopCore.exe'
REPO = 'jsdfhasuh/emo-vision-train-release'
BOOTSTRAP = 'VisionWorkshop-Setup.ps1'
ROOT = Path(__file__).resolve().parent


def require(ok: bool, message: str) -> None:
  if not ok:
    raise BuildConfigError(message)


def hashValue(text: object, length: int = 64) -> str:
  require(isinstance(text, str) and re.fullmatch('[a-f0-9]{' + str(length) + '}', text) is not None,
          'Invalid exact object hash')
  return text


def sourceIds(value: dict) -> dict:
  for k in ('app_sha', 'packager_sha'):
    hashValue(value[k], 40)
  return value


def expectedPair(app, builder, appSha, builderSha):
  ids = sourceIds({'app_sha':appSha,'packager_sha':builderSha})
  for state,expected in zip((app,builder), (appSha,builderSha), strict=True):
    require(state['commit']==expected and not state['dirty'] and state['submodules_ready'],
            'Expected two clean pinned source commits, with their declared submodules')
  return ids


def confirmPair(app, builder, ids):
  """Recheck just Git identities and dirty flags at the sealing boundary, not large payloads."""
  for root,key in ((app,'app_sha'),(builder,'packager_sha')):
    def git(*argv):
      return subprocess.check_output(['git','-C',str(root),*argv],timeout=120).decode('utf-8').strip('\r\n')
    require(git('rev-parse','HEAD')==ids[key] and not
            git('status','--porcelain=v1','--untracked-files=all','--ignore-submodules=none')
            and all(row.startswith(' ') for row in git('submodule','status','--recursive').splitlines()),
            'Source checkout changed before candidate sealing')


def readNotes(path: Path) -> str:
  rejectLinks(path)
  require(path.is_file() and 0 < path.stat().st_size <= 128 * 1024, 'Missing or oversized release notes')
  return notesText(path.read_text(encoding='utf-8-sig'))


def notesText(value: str) -> str:
  require(isinstance(value, str), 'The candidate has no release_notes')
  value = value.strip()
  require(0 < len(value.encode('utf-8')) <= 128 * 1024 and '\x00' not in value
          and value.casefold() not in ('todo', 'tbd', 'placeholder', '待填写', '待补充', '...'),
          'Provide actual UTF-8 release notes, not a placeholder')
  return value


def safeRelative(name: str) -> str:
  require(isinstance(name, str) and '\\' not in name and name and not name.startswith('/'),
          'Unsafe relative material path')
  for piece in name.split('/'):
    validateFileName(piece, 'P5 material path component')
    require(piece not in ('.', '..'), 'Material path traversal is not permitted')
  return name


def locatableSource(source: dict) -> None:
  if source.get('kind') == 'offline':
    safeRelative(source['path'])
    return
  require(source.get('kind') == 'github' and source.get('repository') == REPO
          and all(type(source.get(k)) is int and source[k] > 0 for k in ('asset_id', 'release_id'))
          and isinstance(source.get('tag'), str)
          and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.+_-]{0,127}', source['tag']) is not None,
          'A historical GitHub part must pin repository, release ID, tag and asset ID')


def materialIdentity(row: dict) -> tuple:
  require(row.get('format') in ('zip','tar.zst') and all(type(row.get(k)) is int and row[k] > 0
          for k in ('file_count','expanded_size','size')), 'Invalid material descriptor')
  hashValue(row['sha256'])
  parts = row.get('parts')
  require(isinstance(parts, list) and parts and len(parts) <= 4096, 'Invalid ordered part list')
  keys = []
  for p in parts:
    validateFileName(p['name'], 'Material part name')
    require(type(p.get('size')) is int and 0 < p['size'] <= SPLIT_THRESHOLD, 'Invalid material-part size')
    hashValue(p['sha256'])
    locatableSource(p['source'])
    if 'original_source' in p:
      require(p['original_source'].get('kind') == 'github', 'Invalid historical source')
      locatableSource(p['original_source'])
    keys.append((p['name'], p['size'], p['sha256']))
  require(len({n.casefold() for n, _, _ in keys}) == len(keys)
          and sum(s for _,s,_ in keys) == row['size'], 'Truncated or duplicate ordered parts')
  return (row['format'], row['sha256'], row['size'], row['expanded_size'], row['file_count'], tuple(keys))


def partPath(media: Path, part: dict) -> Path:
  source = part['source']
  locatableSource(source)
  if source['kind'] == 'offline':
    path = media / safeRelative(source['path'])
  else:
    # Publishing history may be accompanied by a verified local offline mirror.
    cand = media / 'materials' / hashValue(part['sha256']) / validateFileName(part['name'])
    path = cand if cand.is_file() else media / validateFileName(part['name'])
  rejectLinks(path)
  require(path.resolve().is_relative_to(media.resolve()), 'Part location escaped its media')
  return path


def verifyMaterial(media: Path, row: dict) -> list[Path]:
  materialIdentity(row)
  complete = hashlib.sha256()
  paths = []
  for part in row['parts']:
    path = partPath(media, part)
    expected = hashlib.sha256()
    total = 0
    with path.open('rb') as f:
      for data in iter(lambda: f.read(BLOCK), b''):
        expected.update(data)
        complete.update(data)
        total += len(data)
    require(total == part['size'] and expected.hexdigest() == part['sha256'],
            'Material part identity mismatch: ' + part['name'])
    paths.append(path)
  require(complete.hexdigest() == row['sha256'], 'Ordered archive bytes differ from the complete digest')
  return paths


class _Parts(io.RawIOBase):
  """Read a ZIP central directory over verified ordered files without a merged temporary ZIP."""
  def __init__(self, files):
    super().__init__()
    self.streams, self.ends, self.pos = [], [], 0
    try:
      for path in files:
        self.streams.append(path.open('rb'))
        self.ends.append((self.ends[-1] if self.ends else 0) + path.stat().st_size)
    except BaseException:
      self.close()
      raise

  def readable(self):
    return True

  def seekable(self):
    return True

  def tell(self):
    return self.pos

  def seek(self, offset, whence=0):
    target = offset + (0, self.pos, self.ends[-1])[whence]
    if target < 0:
      raise OSError('Read before first byte')
    self.pos = target
    return target

  def read(self, n=-1):
    end = self.ends[-1] if n < 0 else min(self.ends[-1], self.pos+n)
    result = bytearray()
    while self.pos < end:
      i = bisect_right(self.ends, self.pos)
      within = self.pos-(self.ends[i-1] if i else 0)
      self.streams[i].seek(within)
      data = self.streams[i].read(min(self.ends[i], end)-self.pos)
      require(bool(data), 'Part was truncated during ZIP inspection')
      result.extend(data)
      self.pos += len(data)
    return bytes(result)

  def close(self):
    for f in self.streams:
      f.close()
    super().close()


def verifyArchive(media, row, *, module=None):
  """Verify producer output itself: transport hashes alone cannot establish the archive belongs to this slot."""
  import zstandard
  archive=row['archive'];paths=verifyMaterial(media,archive)
  metas=('module.json','module-files.json') if module else ('core.json','core-files.json')
  records={};folded=set();metadata={}
  with _Parts(paths) as fd,zstandard.ZstdDecompressor().stream_reader(fd,closefd=False) as stream:
    with tarfile.open(fileobj=stream,mode='r|',bufsize=BLOCK) as tar:
      for member in tar:
        name=safeRelative(member.name)
        require(member.isreg() and not member.sparse and name.casefold() not in folded
                and set(member.pax_headers)<= {'path','size'},'Unexpected tar member: '+name)
        folded.add(name.casefold())
        require(len(folded)<=archive['file_count'],'Excess unlisted archive files')
        data=tar.extractfile(member)
        digest=hashlib.sha256()
        with data:
          if name in metas:
            require(0<member.size<=64*1024*1024,'Metadata outside the supported limit')
            raw=data.read(); metadata[name]=json.loads(raw);digest.update(raw)
          else:
            for block in iter(lambda:data.read(BLOCK),b''):
              digest.update(block)
        records[name]={'path':name,'size':member.size,'sha256':digest.hexdigest()}
  require(set(metadata)==set(metas) and len(records)==archive['file_count']
          and sum(r['size'] for r in records.values())==archive['expanded_size'],'Incorrect archive footprint')
  light,inv=metadata[metas[0]],metadata[metas[1]]
  if module is None:
    require(records['core.json']['sha256']==row['manifest_sha256']
            and records['core-files.json']['sha256']==row['inventory_sha256'] and light['source']==row['source']
            and light['core_build_id']==row['core_build_id'] and light['protocol_version']==5
            and light['entrypoint']==ENTRY and light['python']==ABI and
            records['dependency-lock.json']['sha256']==light['dependency_lock_sha256'],
            'Independent Core material has a different identity, ABI or dependency lock')
    require(all(path in records for path in light['entrypoints']), 'Independent Core lacks a required entry')
    if 'launcher_sha256' in light or 'launcher.bin' in records:
      payload = records.get('launcher.bin')
      require(payload and 0 < payload['size'] <= 8 * 1024 * 1024 and
              payload['sha256'] == light.get('launcher_sha256'), 'Core launcher payload mismatch')
    del records['core-files.json']
    require(sorted(records.values(),key=lambda r:r['path'])==inv['files'],'Independent Core inventory differs')
  else:
    contract=light['contract']
    require(light['protocol_version']==5 and light['module_id']==module and
            light['content_sha256']==row['content_sha256']==records['module-files.json']['sha256']==digestJson(inv)
            and light['contract_sha256']==row['contract_sha256']==digestJson(contract)
            and all(row[k]==contract[k] for k in ('requires','kind')) and contract['python']==ABI,
            'Independent module material belongs to another content, ownership or ABI: '+module)
    for key in metas:
      del records[key]
    require(all(p.startswith('payload/') for p in records)
            and sorted(({**r,'path':p[8:]} for p,r in records.items()),key=lambda r:r['path'])==inv
            and all('payload/'+safeRelative(p) in records for p in contract['entrypoints']),
            'Independent module payload differs from its full inventory/required entries: '+module)
  return light


def initialBoot(snapshot):
  sid, slot = snapshot['id'], snapshot['core']['slot']
  require(re.fullmatch('[a-f0-9]{32}', sid) and re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.+-]{0,63}', slot),
          'Invalid initial boot selection')
  return (f'stable={sid}|{slot}\npending=\nprevious=\nprevious_core=\npending_attempts=0\nfallback_reason=\n'
          ).encode('ascii')


def readFile(path):
  rejectLinks(path)
  return json.loads(path.read_bytes())


def verifyBaseline(parts, baseline, snapshot, doc, launcherSha):
  """Verify the sealed ZIP actually contains the immutable Core/selected slots, not an external index."""
  label = 'VisionWorkshop/'
  with _Parts(parts) as fd, zipfile.ZipFile(fd) as z:
    items = z.infolist()
    names = {i.filename:i for i in items}
    files = {i.filename for i in items if not i.is_dir()}
    require(len(names) == len(items) and len({p.casefold() for p in names}) == len(items)
            and len(files) == baseline['file_count']
            and sum(i.file_size for i in items if not i.is_dir()) == baseline['expanded_size'],
            'Baseline ZIP footprint differs')
    for i in items:
      require(i.filename.startswith(label) and not i.flag_bits & 1 and (i.external_attr>>16)&0o170000 ==
              (0o040000 if i.is_dir() else 0o100000), 'Invalid baseline ZIP root, member type or encryption')
      safeRelative(i.filename[:-1] if i.filename.endswith('/') else i.filename)
    require(z.read(label+'state/boot.ini') == initialBoot(snapshot) and
            z.read(label+'state/snapshots/'+snapshot['id']+'.json') == canonicalJson(snapshot),
            'Baseline points to a different initial snapshot')
    require({p for p in names if names[p].is_dir()}=={label+d+'/' for d in ('state/leases','modules','staging','cache')}
            and z.read(label+'state/install.lock')==b'' and label+'release-manifest.json' not in names
            and label+'offline-bundle.json' not in names, 'Baseline is not an independent clean initial install')
    def hashMember(path):
      with z.open(path) as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
    require(hashMember(label+'VisionWorkshop.exe') == launcherSha, 'Baseline launcher identity mismatch')
    expected = {label+'VisionWorkshop.exe',label+'state/boot.ini', label+'state/install.lock',
                label+'state/snapshots/'+snapshot['id']+'.json'}
    def inspectTree(base, table):
      for row in table:
        path = base + safeRelative(row['path'])
        require(path not in expected and path in names and names[path].file_size == row['size']
                and hashMember(path) == row['sha256'], 'Baseline inventory mismatch: ' + path)
        expected.add(path)
    corePath = label+'versions/'+snapshot['core']['slot']+'/'
    inv = z.read(corePath+'core-files.json')
    require(hashlib.sha256(inv).hexdigest() == doc['core']['inventory_sha256']
            and hashMember(corePath+'core.json') == doc['core']['manifest_sha256'], 'Wrong Core in baseline')
    expected.add(corePath+'core-files.json')
    inspectTree(corePath, json.loads(inv)['files'])
    core = json.loads(z.read(corePath+'core.json'))
    if 'launcher_sha256' in core:
      require(core['launcher_sha256'] == launcherSha == hashMember(corePath+'launcher.bin'),
              'Baseline and online Core launchers differ')
    require(core.get('core_build_id') == doc['core']['core_build_id'] and core.get('source') == doc['core']['source']
            and core.get('entrypoint') == ENTRY and core.get('python') == ABI
            and set(core['catalog']) == set(doc['modules']), 'Wrong Core build, ABI or incomplete catalog')
    for name, module in doc['modules'].items():
      intrinsic = core['catalog'][name]
      require(all(module[k] == intrinsic[k] for k in ('kind','requires','contract_sha256')),
              'Catalog violates the fixed Core ownership or compatibility constraint: ' + name)
    for name, selected in snapshot['modules'].items():
      module = doc['modules'][name]
      base = label+'modules/'+validateFileName(name)+'/'+validateFileName(selected['slot'])+'/'
      inventory = z.read(base+'module-files.json')
      declaration = json.loads(z.read(base+'module.json'))
      require(hashlib.sha256(inventory).hexdigest() == module['content_sha256'] == selected['content_sha256']
              and digestJson(declaration['contract']) == module['contract_sha256'] == selected['contract_sha256']
              and declaration['module_id'] == name and declaration['content_sha256'] == selected['content_sha256'],
              'Wrong installed module in baseline: ' + name)
      expected.update([base+'module-files.json',base+'module.json'])
      inspectTree(base+'payload/', json.loads(inventory))
    require(files == expected, 'Baseline contains unexpected mutable state, missing or extra files')
    return core


def checkSnapshot(snapshot, doc):
  require(snapshot.get('protocol_version')==5 and snapshot['id']==digestJson({k:v for k,v in snapshot.items() if k!='id'})[:32]
          and snapshot.get('release') ==
          {k:doc[k] for k in ('channel','core_version','release_revision')},
          'Snapshot release key mismatch')
  require(all(snapshot['core'][k]==doc['core'][k] for k in ('manifest_sha256','inventory_sha256'))
          and snapshot['materials']['core'] == doc['core']['archive']
          and set(snapshot['materials']['modules']) == set(snapshot['modules']),
          'Snapshot underlying Core/archives mismatch')
  for name, row in snapshot['modules'].items():
    require(all(row[k]==doc['modules'][name][k] for k in ('content_sha256','contract_sha256')) and
            snapshot['materials']['modules'][name]==doc['modules'][name]['archive'], 'Snapshot module mismatch')


def validateCandidate(candidateRoot: Path, *, requireNotes=True) -> dict:
  base=Path(candidateRoot).resolve(); media=base/'media'
  doc=readFile(media/'release-manifest.json')
  require(readFile(media/'offline-bundle.json')==doc and doc['protocol_version']==5
          and doc['launcher_api']==doc['state_format']==1 and doc['channel'] in ('preview','stable')
          and type(doc['release_revision']) is int and doc['release_revision']>=1
          and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)',doc['core_version']),
          'Invalid official-format candidate catalog')
  sourceIds(doc['source']);sourceIds(doc['core']['source'])
  if requireNotes:
    notesText(doc.get('release_notes'))
    require(doc.get('python') == ABI and doc.get('entrypoint') == ENTRY, 'Missing sealed ABI/entrypoint')
  summary=readFile(base/'reports/sbs-build-summary.json')
  require(summary.get('status')=='BUILT' and summary.get('published') is False
          and summary['source']==doc['source'] and summary['module_count']==len(doc['modules'])
          and all(summary['release'][k]==doc[k] for k in ('channel','core_version','release_revision')),
          'Build evidence does not identify this candidate')
  if requireNotes:
    require(summary.get('release_manifest_sha256') == fileHash(media/'release-manifest.json'),
            'Original build evidence does not bind the complete candidate metadata')
  for k in ('manifest_sha256','inventory_sha256'):
    require(summary['core_'+k]==hashValue(doc['core'][k]), 'Stale Core in build evidence')
  snap=readFile(base/'reports/initial-snapshot.json')
  require(snap['id']==summary['snapshot'], 'Build report selects a different snapshot')
  checkSnapshot(snap,doc)
  for name, row in doc['modules'].items():
    validateFileName(name);hashValue(row['content_sha256']);hashValue(row['contract_sha256'])
    require(row['archive']['format']=='tar.zst', 'Module is not a P5 archive')
    verifyArchive(media,row,module=name)
  require(doc['core']['archive']['format']=='tar.zst' and doc['baseline']['format']=='zip','Invalid Core/baseline format')
  independent=verifyArchive(media,doc['core'])
  if requireNotes:
    require(doc['core'].get('dependency_lock_sha256')==independent['dependency_lock_sha256'],'Missing sealed dependency-lock identity')
  paths=verifyMaterial(media,doc['baseline'])
  require(verifyBaseline(paths,doc['baseline'],snap,doc,hashValue(summary['launcher_sha256']))==independent,
          'Baseline and independent Core differ')
  if 'baseline_bootstrap' in doc:
    boot=doc['baseline_bootstrap']; p=partPath(media,boot)
    require(boot['name']==BOOTSTRAP and fileHash(p)==boot['sha256'] and p.stat().st_size==boot['size'],
            'Incomplete offline baseline bootstrap')
  require(len(doc['baseline']['parts'])==1 or 'baseline_bootstrap' in doc,'Missing baseline volume bootstrap')
  return doc


def splitBaseline(zipPath: Path, desc: dict, *, threshold=SPLIT_THRESHOLD, partSize=PART_SIZE):
  require(0 < partSize <= threshold and zipPath.is_file() and zipPath.stat().st_size==desc['size'],
          'Invalid baseline splitting inputs')
  if desc['size'] <= threshold:
    return desc, None
  parts=[]
  with zipPath.open('rb') as f:
    remain=desc['size']
    while remain:
      name=zipPath.name+'.part'+str(len(parts)+1).zfill(3)
      out=zipPath.parent/name; h=hashlib.sha256(); size=min(remain,partSize); remain-=size
      with out.open('xb') as w:
        left=size
        while left:
          chunk=f.read(min(left,BLOCK))
          require(bool(chunk), 'Baseline ZIP changed during sharding')
          w.write(chunk);h.update(chunk);left-=len(chunk)
      parts.append({'name':name,'size':size,'sha256':h.hexdigest(),'source':{'kind':'offline','path':name}})
    require(not f.read(1),'Baseline ZIP grew during sharding')
  updated=dict(desc,parts=parts)
  verifyMaterial(zipPath.parent,updated)
  pinned={'name':zipPath.name,'size':desc['size'],'sha256':desc['sha256'],
          'parts':[{k:p[k] for k in ('name','size','sha256')} for p in parts]}
  token=base64.b64encode(canonicalJson(pinned)).decode('ascii')
  template=(ROOT/'scripts'/'visionworkshop_p5_setup.ps1').read_text(encoding='utf-8-sig')
  require(template.count('__PINNED_PARTS_BASE64__')==1,'Broken baseline bootstrap template')
  setup=zipPath.parent/BOOTSTRAP
  with setup.open('x',encoding='utf-8-sig',newline='\r\n') as f:
    f.write(template.replace('__PINNED_PARTS_BASE64__',token))
  # Only remove the spool this call has just split, after verifying every actual part.
  zipPath.unlink()
  return updated, {'name':BOOTSTRAP,'size':setup.stat().st_size,'sha256':fileHash(setup),
                   'source':{'kind':'offline','path':BOOTSTRAP}}


def rebindBaseline(candidateRoot: Path, materialsDoc: dict, dest: Path, *,
                   threshold=SPLIT_THRESHOLD, partSize=PART_SIZE) -> dict:
  """Bind known materials into a new root ZIP; published assets and source trees are never modified."""
  from vision_train_sbs_build import baselineZip
  base=Path(candidateRoot).resolve(); dest=Path(dest).resolve()
  require(not dest.is_relative_to(base) and not base.is_relative_to(dest), 'Use a separate baseline output')
  if dest.exists():
    require(dest.is_dir() and not any(dest.iterdir()),'Baseline destination must be new or empty')
  else:
    dest.mkdir(parents=True)
  original=readFile(base/'media/release-manifest.json')
  snapshot=readFile(base/'reports/initial-snapshot.json')
  checkSnapshot(snapshot,original)
  candidate=copy.deepcopy(original); bound=copy.deepcopy(materialsDoc)
  def onlySource(old, new):
    require(materialIdentity(old)==materialIdentity(new),'Release rebinding changed immutable archive bytes')
    def cleaned(archive):
      return {**archive,'parts':[{k:v for k,v in p.items() if k in ('name','size','sha256')}
                                 for p in archive['parts']]}
    require(cleaned(old)==cleaned(new),'Release rebinding changed immutable archive metadata')
  onlySource(original['core']['archive'],bound['core']['archive'])
  candidate['core']['archive']=bound['core']['archive']
  for name, row in original['modules'].items():
    onlySource(row['archive'],bound['modules'][name]['archive'])
    candidate['modules'][name]['archive']=bound['modules'][name]['archive']
  for key in ('baseline','baseline_bootstrap','downloader'):
    candidate.pop(key,None);bound.pop(key,None)
  require(candidate==bound,'Publication changed content, compatibility, notes, catalog, or source identity')
  snapshot['materials']={'core':candidate['core']['archive'],'modules':{
      name:candidate['modules'][name]['archive'] for name in snapshot['modules']}}
  snapshot.pop('id');snapshot['id']=digestJson(snapshot)[:32]
  filename=original['baseline']['parts'][0]['name'].split('.zip.part')[0]
  if not filename.endswith('.zip'):
    filename+='.zip'
  zipPath=dest/validateFileName(filename)
  descriptor=baselineZip(base/'layout/VisionWorkshop',zipPath,initialSnapshot=snapshot)
  baseline,bootstrap=splitBaseline(zipPath,descriptor,threshold=threshold,partSize=partSize)
  verifyBaseline(verifyMaterial(dest,baseline),baseline,snapshot,candidate,
                 hashValue(readFile(base/'reports/sbs-build-summary.json')['launcher_sha256']))
  return {'baseline':baseline,'bootstrap':bootstrap,'snapshot':snapshot}
