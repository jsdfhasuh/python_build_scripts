"""Publish one reviewed P5 candidate to one new draft. No automatic retry or overwrite."""

import argparse
import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path
from urllib.request import Request
from urllib.request import urlopen

from build_config import BuildConfigError
from build_records import fileHash
from build_records import rejectLinks
from vision_train_sbs_archive import canonicalJson
from vision_train_sbs_archive import digestJson

REPO = 'jsdfhasuh/emo-vision-train-release'
MANIFEST, OFFLINE, SUMS = 'release-manifest.json', 'offline-bundle.json', 'SHA256SUMS.txt'
DOWNLOADER = 'VisionWorkshop-Downloader.zip'
TAG = re.compile(r'v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-preview\.([1-9]\d*))?-r([1-9]\d*)', re.ASCII)
HASH, SHA = re.compile('[a-f0-9]{64}'), re.compile('[a-f0-9]{40}')
NAME = re.compile(r'[a-zA-Z0-9][\w.+-]{0,180}', re.ASCII)


def demand(ok, reason):
  if not ok:
    raise BuildConfigError(reason)


def releaseKey(tag):
  m = TAG.fullmatch(tag) if isinstance(tag, str) else None
  return (('preview' if m[4] else 'stable'), '.'.join(m.groups()[:3]), int(m[5])) if m else None


def parts(doc):
  return [part for row in [doc['core'], *doc['modules'].values()] for part in row['archive']['parts']]


def identity(row):
  return {key: row[key] for key in ('name', 'size', 'sha256')}


def record(path):
  rejectLinks(path)
  demand(path.is_file() and 0 < path.stat().st_size < 2 * 1024**3, 'Invalid asset size: ' + path.name)
  return {'name': path.name, 'size': path.stat().st_size, 'sha256': fileHash(path)}


def checkRecord(row):
  demand(isinstance(row, dict) and isinstance(row.get('name'), str) and NAME.fullmatch(row['name'])
         and not row['name'].endswith('.') and row['name'].split('.')[0].upper() not in
         {'CON', 'PRN', 'AUX', 'NUL', *(f'{p}{i}' for p in ('COM','LPT') for i in range(1,10))}
         and type(row.get('size')) is int and 0 < row['size'] < 2 * 1024**3
         and isinstance(row.get('sha256'), str) and HASH.fullmatch(row['sha256']),
         'Invalid asset name, size or SHA-256')


def source(release, asset):
  return {'kind': 'github', 'repository': REPO, 'release_id': release['id'],
          'tag': release['tag_name'], 'asset_id': asset['id']}


def matches(asset, row):
  return (isinstance(asset, dict) and type(asset.get('id')) is int and asset['id'] > 0
          and asset.get('state') == 'uploaded' and asset.get('name') == row['name']
          and type(asset.get('size')) is int and asset['size'] == row['size']
          and asset.get('digest') == 'sha256:' + row['sha256'])


def distinct(rows, field):
  result = {}
  for row in rows:
    k = row[field]
    demand(k not in result, 'Duplicate remote ' + field)
    result[k] = row
  return result


class GitHub:
  """Small release-ID-scoped adapter; all writes target the fixed official repository."""

  def call(self, endpoint, *, method='GET', data=None, path=None, pages=False):
    args = ['gh', 'api', endpoint, '--hostname', 'github.com', '--method', method]
    body = None
    if data is not None:
      args += ['--input', '-']
      body = json.dumps(data).encode('utf-8')
    elif path is not None:
      args += ['--input', str(path), '-H', 'Content-Type: application/octet-stream']
    if pages:
      args += ['--paginate', '--slurp']
    p = subprocess.run(args, input=body, capture_output=True)
    demand(p.returncode == 0, 'GitHub request failed: ' + p.stderr.decode('utf-8', 'replace')[:500])
    result = json.loads(p.stdout)
    if pages:
      demand(isinstance(result, list) and all(isinstance(page, list) for page in result),
             'Unexpected paged GitHub response')
      return [row for page in result for row in page]
    return result

  def releases(self):
    return self.call(f'repos/{REPO}/releases?per_page=100', pages=True)

  def byId(self, releaseId):
    return self.call(f'repos/{REPO}/releases/{releaseId}')

  def assets(self, releaseId):
    return self.call(f'repos/{REPO}/releases/{releaseId}/assets?per_page=100', pages=True)

  def create(self, tag, notes):
    return self.call(f'repos/{REPO}/releases', method='POST', data={
      'tag_name': tag, 'name': 'VisionWorkshop ' + tag, 'body': notes,
      'draft': True, 'prerelease': releaseKey(tag)[0] == 'preview', 'make_latest': 'false'})

  def upload(self, releaseId, path):
    from urllib.parse import quote
    name = quote(path.name, safe='')
    return self.call(f'https://uploads.github.com/repos/{REPO}/releases/{releaseId}/assets?name={name}',
                     method='POST', path=path)

  def publish(self, releaseId):
    return self.call(f'repos/{REPO}/releases/{releaseId}', method='PATCH', data={'draft': False})

  def publicManifest(self, tag):
    # No credential: the public, normal user-facing entry itself must work.
    with urlopen(f'https://github.com/{REPO}/releases/download/{tag}/{MANIFEST}', timeout=40) as stream:
      return stream.read(4 * 1024**2 + 1)

  def publicDownload(self, tag, row, *, prefix=False):
    url = f'https://github.com/{REPO}/releases/download/{tag}/{row["name"]}'
    request = Request(url, headers={'Range':'bytes=0-0'} if prefix else {})
    with urlopen(request, timeout=40) as stream:
      if prefix and stream.status == 206:
        demand(stream.headers.get('Content-Range') == f'bytes 0-0/{row["size"]}',
               'Public root shard length/range differs')
      return stream.read(1 if prefix else row['size'] + 1)


def validateLocal(root):
  from vision_train_sbs_delivery import validateCandidate
  doc = validateCandidate(root, requireNotes=True)
  here = Path(__file__).resolve().parent
  head = subprocess.run(['git','-C',str(here),'rev-parse','HEAD'], capture_output=True, text=True)
  demand(head.returncode == 0 and head.stdout.strip() == doc['source']['packager_sha'],
         'Use the exact packager commit recorded by this release')
  changed = subprocess.run(['git','-C',str(here),'status','--porcelain','--untracked-files=all',
                            '--','*.py','scripts/visionworkshop-downloader','scripts/visionworkshop_p5_setup.ps1'],
                           capture_output=True, text=True)
  demand(changed.returncode == 0 and not changed.stdout.strip(),
         'Use an unmodified packager checkout for production preflight')
  return doc


def bindRoot(root, doc, dest):
  from vision_train_sbs_delivery import rebindBaseline
  return rebindBaseline(root, doc, dest)


def inputs(root, tag, downloader, histories=(), *, validate=validateLocal):
  doc = validate(root)
  key = releaseKey(tag)
  demand(key and key == (doc['channel'], doc['core_version'], doc['release_revision'])
         and doc['protocol_version'] == 5 and doc['launcher_api'] == doc['state_format'] == 1
         and doc.get('python') == {'version':'3.12.10','abi':'cp312','platform':'win_amd64'}
         and doc.get('entrypoint') == 'VisionWorkshopCore.exe', 'Tag, protocol or compatibility mismatch')
  notes = doc.get('release_notes')
  demand(isinstance(notes, str) and 0 < len(notes.strip()) <= 100000, 'Reviewed release notes required')
  demand(downloader.name == DOWNLOADER, 'Select the independently packaged downloader ZIP')
  demand(0 < downloader.stat().st_size <= 8 * 1024**2, 'Unexpected standalone downloader size')
  for info in (doc['source'], doc['core']['source']):
    demand(all(isinstance(info.get(k),str) and SHA.fullmatch(info[k]) for k in ('app_sha','packager_sha')),
           'Both build and release source repositories must be pinned')
  build = root / 'reports' / 'sbs-build-summary.json'
  rejectLinks(build)
  summary = json.loads(build.read_bytes())
  demand(summary['published'] is False and summary['source'] == doc['source']
         and HASH.fullmatch(summary['launcher_sha256']), 'Invalid candidate evidence')
  pin = {'protocol_version':5, 'repository':REPO, 'tag':tag, 'release_source':doc['source'],
         'core_source':doc['core']['source'], 'candidate_sha256':digestJson(doc),
         'evidence_sha256':fileHash(build), 'launcher_sha256':summary['launcher_sha256'],
         'downloader':record(downloader), 'history_sha256':[]}
  # Pin external downloader bytes to this packager, not just to a supplied file.
  import zipfile
  with zipfile.ZipFile(downloader) as zipped:
    files = ('download.cmd', 'download.ps1', 'README.md', 'VERSION')
    demand(sorted(zipped.namelist()) == sorted(files), 'Unexpected standalone downloader ZIP content')
    for name in files:
      actual = Path(__file__).parent / 'scripts/visionworkshop-downloader' / name
      demand(zipped.getinfo(name).file_size == actual.stat().st_size
             and zipped.read(name) == actual.read_bytes(), 'Downloader differs from packaged source: ' + name)
  prior = {}
  for path in histories:
    rejectLinks(path)
    demand(0 < path.stat().st_size <= 4*1024**2, 'Historical release manifest is too large')
    raw = path.read_bytes()
    prev = json.loads(raw)
    demand(prev.get('protocol_version') == 5, 'Not a P5 historical manifest')
    pin['history_sha256'].append(hashlib.sha256(raw).hexdigest())
    for p in parts(prev):
      checkRecord(p)
      s = p.get('source', {})
      demand(s.get('kind') == 'github' and s.get('repository') == REPO and releaseKey(s.get('tag'))
             and all(type(s.get(k)) is int and s[k] > 0 for k in ('release_id','asset_id')),
             'Historical shards require immutable references into the official repository')
      prior.setdefault((p['name'],p['size'],p['sha256']), []).append(s)
  return doc, pin, prior


def releaseCandidate(root, tag, downloader, output, history, reviewed, remote, *,
                     validate=validateLocal, rebind=bindRoot):
  stage, draftId = 'preflight', None
  try:
    rejectLinks(output)
    clean, candidate = output.resolve(), root.resolve()
    demand(not clean.exists() and not clean.is_relative_to(candidate) and not candidate.is_relative_to(clean),
           'Use a new output directory outside the immutable candidate')
    doc, pin, prior = inputs(root, tag, downloader, history, validate=validate)
    demand(pin == reviewed, 'Candidate, release notes, two-repo sources or reviewed inputs changed')
    doc = copy.deepcopy(doc)
    # The operator resolves/clears failed remote drafts; never auto-resume or delete a draft.
    releases = remote.releases()
    key = releaseKey(tag)
    siblings = [r for r in releases if (releaseKey(r.get('tag_name')) or ())[:2] == key[:2]]
    demand(not any(releaseKey(r['tag_name'])[2] == key[2] for r in siblings),
           'Release key already exists; inspect the draft or published entry manually')
    previous = [releaseKey(r['tag_name'])[2] for r in siblings if r.get('draft') is False]
    demand(key[2] == max(previous, default=0) + 1, 'Release revision must follow its channel/Core history')
    output.mkdir(parents=True, exist_ok=False)
    stage = 'create new draft'
    draft = remote.create(tag, doc['release_notes'])
    draftId = draft.get('id')
    def checkRelease(r, isDraft):
      demand(type(draftId) is int and draftId > 0 and r.get('id') == draftId
             and r.get('tag_name') == tag and r.get('draft') is isDraft and
             r.get('prerelease') is (key[0] == 'preview') and r.get('body') == doc['release_notes'],
             'Draft ID, tag, audience, notes or publication state changed')
    checkRelease(draft, True)
    expected, seen, reused, historyCache = {}, {}, {}, {}
    def upload(path, row):
      checkRecord(row)
      demand(row['name'].casefold() not in seen and path.name == row['name'],
             'Duplicate or conflicting upload: ' + row['name'])
      seen[row['name'].casefold()] = True
      asset = remote.upload(draftId, path)
      demand(matches(asset, row), 'Uploaded SHA/size/name differs: ' + row['name'])
      expected[row['name']] = (asset['id'], identity(row))
      return source(draft, asset)
    def original(s, row, known):
      rid = s['release_id']
      old = known.get(rid)
      if old is None:
        return False
      demand(old.get('tag_name') == s['tag'] and old.get('draft') is False,
             'Historical Release identity or audience changed: ' + s['tag'])
      if rid not in historyCache:
        historyCache[rid] = distinct(remote.assets(rid), 'id')
      asset = historyCache[rid].get(s['asset_id'])
      if asset is None:
        return False
      demand(matches(asset, row), 'Historical asset ID changed content: ' + row['name'])
      return True
    known = distinct(releases, 'id')
    stage = 'bind and upload independent shards'
    for p in parts(doc):
      checkRecord(p)
      token = (p['name'], p['size'], p['sha256'])
      local = root / 'media' / p['name']
      demand(p['source'] == {'kind':'offline', 'path':p['name']}, 'Unvalidated local candidate material')
      existing = next((s for s in prior.get(token, ()) if original(s, p, known)), None)
      if existing:
        demand(p['name'].casefold() not in seen, 'Duplicate logical material')
        seen[p['name'].casefold()] = True
        p['source'] = dict(existing)
        reused[p['name']] = (existing, identity(p))
      else:
        p['source'] = upload(local, p)
    stage = 'seal baseline and uploader-independent downloader'
    layout = output / 'baseline'
    rebound = rebind(root, doc, layout)
    doc['baseline'] = rebound['baseline']
    for p in doc['baseline']['parts']:
      p['source'] = upload(layout / p['name'], p)
    bootstrap = rebound.get('bootstrap')
    doc.pop('baseline_bootstrap', None)
    if bootstrap:
      doc['baseline_bootstrap'] = {**identity(bootstrap), 'source':upload(layout / bootstrap['name'], bootstrap)}
    doc['downloader'] = {**pin['downloader'], 'source':upload(downloader, pin['downloader'])}
    stage = 'write external manifests and checksums'
    # The root only contains shard origins. Neither manifest nor checksum attempts to name itself.
    for name in (MANIFEST, OFFLINE):
      path = output / name
      path.write_bytes(canonicalJson(doc))
      upload(path, record(path))
    sums = {name: row['sha256'] for name, (_,row) in expected.items()}
    sums.update({name: row['sha256'] for name, (_,row) in reused.items()})
    checksum = output / SUMS
    checksum.write_bytes(''.join(f'{sums[n]}  {n}\n' for n in sorted(sums)).encode('ascii'))
    upload(checksum, record(checksum))
    stage = 'final pre-publication verification'
    checkRelease(remote.byId(draftId), True)
    sameKey = [r['id'] for r in remote.releases() if releaseKey(r.get('tag_name')) == key]
    demand(sameKey == [draftId], 'Competing release now occupies the same identity')
    rows = remote.assets(draftId)
    distinct(rows, 'id')
    current = distinct(rows, 'name')
    demand(set(current) == set(expected), 'Draft asset membership changed; draft retained')
    for name, (aid,row) in expected.items():
      demand(matches(current[name],row) and current[name]['id'] == aid, 'Draft asset changed: ' + name)
    historyCache.clear()
    known = {rid: remote.byId(rid) for rid in {s['release_id'] for s,_ in reused.values()}}
    for name, (s,row) in reused.items():
      demand(original(s,row,known), 'Reused immutable shard changed before publication: ' + name)
    demand(fileHash(output / MANIFEST) == expected[MANIFEST][1]['sha256']
           and fileHash(output / OFFLINE) == expected[OFFLINE][1]['sha256']
           and fileHash(downloader) == pin['downloader']['sha256'], 'Final local material changed')
    stage = 'publish once (outcome may be unknown; inspect remotely)'
    checkRelease(remote.publish(draftId), False)
    stage = 'post-publication public entry smoke (do not republish)'
    demand(remote.publicManifest(tag) == canonicalJson(doc), 'Public release manifest differs')
    body = remote.publicDownload(tag, doc['downloader'])
    demand(len(body) == doc['downloader']['size'] and
           hashlib.sha256(body).hexdigest() == doc['downloader']['sha256'], 'Public downloader differs')
    first = doc['baseline']['parts'][0]
    with (layout / first['name']).open('rb') as local:
      demand(remote.publicDownload(tag, first, prefix=True) == local.read(1),
             'Public root entry first-byte smoke failed')
    return {'release_id':draftId,'tag':tag,'published':True,'uploaded_assets':len(expected),
            'uploaded_bytes':sum(row['size'] for _,row in expected.values()),
            'historical_shards':len(reused),'reused_bytes':sum(row['size'] for _,row in reused.values())}
  except (KeyError, TypeError, BuildConfigError, OSError, ValueError, RuntimeError,
          subprocess.SubprocessError) as exc:
    raise BuildConfigError(f'P5 {stage}; release={draftId or "unconfirmed"}; '
                           f'stopped without retry or cleanup: {exc}') from exc


def main(argv):
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('--candidate', required=True, type=Path)
  p.add_argument('--tag', required=True)
  p.add_argument('--downloader', required=True, type=Path)
  p.add_argument('--history', action='append', default=[], type=Path)
  action = p.add_mutually_exclusive_group(required=True)
  action.add_argument('--write-pin', type=Path, help='Local preflight only; never contacts GitHub')
  action.add_argument('--publish', action='store_true', help='Create and publish one new draft')
  p.add_argument('--approved-pin', type=Path)
  p.add_argument('--output', type=Path)
  args = p.parse_args(argv)
  if not args.publish:
    demand(not args.approved_pin and not args.output, 'Preflight only accepts --write-pin')
    _,pin,_ = inputs(args.candidate,args.tag,args.downloader,args.history)
    with args.write_pin.open('xb') as stream:
      stream.write(canonicalJson(pin))
    print('Local preflight only; no GitHub access. Pin SHA-256: ' + digestJson(pin))
  else:
    demand(args.approved_pin and args.output, 'Explicit --approved-pin and new --output required')
    result = releaseCandidate(args.candidate,args.tag,args.downloader,args.output,args.history,
                              json.loads(args.approved_pin.read_bytes()), GitHub())
    print(json.dumps(result, indent=2))
  return 0
