"""Prepare Protocol 4 inputs from durable, verified GitHub Release assets, not Actions."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import sys
from urllib.request import Request, urlopen
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_config import BuildConfigError
from build_records import fileHash
from vision_train_modular_reuse import (INVENTORY_MEMBER, MAX_EVIDENCE_ARTIFACT_BYTES,
    MAX_MODULE_ARCHIVE_BYTES, REPOSITORY, readEvidenceMember, readJson, writeJson)


RELEASE_REPO = 'jsdfhasuh/emo-vision-train-release'
API = 'https://api.github.com/repos/' + RELEASE_REPO
IDENTITY = 'visionworkshop-modular-release-identity.json'
SUMS = 'SHA256SUMS.txt'
INDEX = 'module-index.json'
BUILD = 'modular-build-summary.json'
PRODUCT = 'modular-product-summary.json'
EVIDENCE = 'build-evidence.zip'
HEX = r'[0-9a-f]{64}'


def require(ok, reason):
  if not ok:
    raise BuildConfigError(reason)


def positive(n):
  return type(n) is int and n > 0


def api(path, accept):
  r = Request(API + path, headers={'Accept': accept, 'X-GitHub-Api-Version': '2022-11-28',
                                   'User-Agent': 'VisionWorkshop-release-origin'})
  if token := os.environ.get('GH_TOKEN'):
    r.add_unredirected_header('Authorization', 'Bearer ' + token)
  return urlopen(r, timeout=120)


def assetRecord(a):
  n = a['name']
  require(isinstance(n, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,180}', n)
          and positive(a['id']) and a.get('state') == 'uploaded' and positive(a['size'])
          and isinstance(a.get('digest'), str) and re.fullmatch('sha256:' + HEX, a['digest']),
          'Invalid Release asset identity, filename, size or API digest')
  return {k: a[k] for k in ('id', 'name', 'size', 'digest')}


def fetch(asset, target, limit):
  require(asset['size'] <= limit, 'Release asset exceeds size bound: ' + asset['name'])
  sha, total = hashlib.sha256(), 0
  with api('/releases/assets/' + str(asset['id']), 'application/octet-stream') as inp, target.open('xb') as out:
    while chunk := inp.read(1024**2):
      total += len(chunk)
      require(total <= asset['size'], 'Release download exceeded API size')
      sha.update(chunk)
      out.write(chunk)
  require(total == asset['size'] and 'sha256:' + sha.hexdigest() == asset['digest'],
          'Downloaded Release bytes differ from API identity: ' + asset['name'])


def objectRecord(path):
  return {'path': path.name, 'size': path.stat().st_size, 'sha256': fileHash(path)}


def packagedInventory(z, summary):
  """Bind module RECORD ownership to bytes shipped, not the build host installation."""
  pref = 'build-evidence/'
  packed = summary.get('packaged_installed_distributions')
  if packed is not None:
    name = 'packaged-installed-distributions.json'
    require(packed['path'] == name, 'Unexpected packaged distribution evidence path')
    body = readEvidenceMember(z, pref + 'modular-candidate/reports/' + name)
    require(len(body) == packed['size'] and hashlib.sha256(body).hexdigest() == packed['sha256'],
            'Packaged distribution evidence differs from its build summary')
    return json.loads(body)
  # First Protocol 4 Preview reused shipped modules before recording a distinct
  # packaged inventory. Recover only the individual retained RECORDs it proved.
  fresh = json.loads(readEvidenceMember(z, pref + INVENTORY_MEMBER))
  witnesses = [(m['module_id'], w)
               for m in summary['module_archives']
               for w in m.get('reuse_from', {}).get('staging_selection', {})
                         .get('original_install_receipts_retained', [])]
  if not witnesses:
    return fresh
  nested = pref + 'modular-reuse/'
  receipt = json.loads(readEvidenceMember(z, nested + 'reuse-source.json'))['installed_distributions']
  name = 'source-installed-distributions.json'
  require(receipt['path'] == name, 'Unexpected original distribution evidence path')
  body = readEvidenceMember(z, nested + name)
  require(len(body) == receipt['size'] and hashlib.sha256(body).hexdigest() == receipt['sha256'],
          'Original distribution evidence differs from its nested reuse receipt')
  old = json.loads(body)
  seen = set()
  for moduleId, w in witnesses:
    name = w['distribution']
    original = old['distributions'][name]
    installed = fresh['distributions'][name]
    wheel = w['wheel']
    source, rebuilt = w['source_record'], w['fresh_record']
    owner = summary['core']['catalog'][moduleId]['distributions']
    require(name not in seen and owner.get(name) == w['version'] == original['version'] == installed['version']
            and w['path'] == 'site-packages/' + original['metadata_path'] + '/RECORD'
            and original['metadata_path'] == installed['metadata_path']
            and w.get('runtime_rows_identical') is True
            and w.get('preparation_only_lists_identical') is True
            and wheel.get('version') == original['version']
            and all(wheel.get(k) and wheel[k] == old['provenance'][name].get(k)
                    == fresh['provenance'][name].get(k) for k in ('version', 'url', 'sha256'))
            and source['sha256'] == original['record_sha256']
            and rebuilt['sha256'] == installed['record_sha256']
            and source['size'] == rebuilt['size'], 'Invalid retained RECORD ownership or provenance')
    for side, record in (('source',source), ('fresh',rebuilt)):
      filename = name + '.' + side + '.RECORD'
      require(record['evidence_file'] == filename, 'Unexpected retained RECORD evidence name')
      evidence = readEvidenceMember(z, pref + 'modular-candidate/reports/module-reuse-receipts/'
                                    + moduleId + '/' + filename)
      require(len(evidence) == record['size'] and hashlib.sha256(evidence).hexdigest() == record['sha256'],
              'Retained RECORD witness bytes differ')
    fresh['distributions'][name] = original
    fresh['provenance'][name] = old['provenance'][name]
    seen.add(name)
  return fresh


def prepare(tag, indexSha, output, *, releaseId=None, metadataOnly=False, modulesOnly=False, admissionOnly=False):
  require(isinstance(tag, str) and re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+(?:-preview\.[1-9][0-9]*)?', tag)
          and re.fullmatch(HEX, indexSha) and (releaseId is None or positive(releaseId)),
          'Select exact release tag, pinned index digest, and optional numeric ID')
  path = '/releases/' + (str(releaseId) if releaseId else 'tags/' + tag)
  with api(path, 'application/vnd.github+json') as response:
    raw = response.read(4*1024**2+1)
  require(len(raw) <= 4*1024**2, 'Release metadata too large')
  release = json.loads(raw)
  require(release.get('tag_name') == tag and positive(release.get('id'))
          and (releaseId is None or release['id'] == releaseId)
          and (release.get('draft') is False or (release.get('draft') is True and releaseId is not None
                                                  and os.environ.get('GH_TOKEN'))),
          'Release tag, ID or draft authorization differs')
  assets = {a['name']: assetRecord(a) for a in release['assets']}
  require(len(assets) == len(release['assets']) == len({a['id'] for a in assets.values()}),
          'Ambiguous Release assets')
  require(assets[INDEX]['digest'] == 'sha256:' + indexSha, 'Release index differs from reviewed SHA')
  output.mkdir(parents=True, exist_ok=False)
  downloaded = []
  def get(name, dest, limit):
    fetch(assets[name], output / dest, limit)
    downloaded.append(name)
    return output / dest
  checksums = {}
  for line in get(SUMS, SUMS, 1024**2).read_text(encoding='utf-8').splitlines():
    m = re.fullmatch('(' + HEX + r')  ([\w.-]+)', line)
    require(m and m[2] not in checksums, 'Malformed or duplicate Release checksum')
    checksums[m[2]] = m[1]
  # Some source releases may also carry user documentation: verify all consumed assets,
  # not unrelated file names. The independently pinned index anchors the actual Core/modules.
  for name in (IDENTITY, INDEX, BUILD, PRODUCT, EVIDENCE):
    require(assets[name]['digest'] == 'sha256:' + checksums.get(name, ''), 'Release checksum mismatch: ' + name)
  index = readJson(get(INDEX, 'source-module-index.json', 8*1024**2))
  identity = readJson(get(IDENTITY, IDENTITY, 1024**2))
  summary = readJson(get(BUILD, 'source-build-summary.json', 32*1024**2))
  core = summary['core']
  require(identity.get('product') == 'VisionWorkshop' and identity.get('release_tag') == tag
          and identity.get('core_version') == core.get('version')
          and (tag == 'v' + core['version'] or tag.startswith('v' + core['version'] + '-preview.'))
          and identity.get('builder_commit') == index['build']['packager_sha']
          and identity.get('application_commit') == index['build']['app_sha']
          and identity.get('build_id') == index['build']['build_id']
          and positive(identity.get('candidate_run_id')) and positive(identity.get('candidate_run_attempt'))
          and core['build'] == index['build']
          and summary['status'] == 'BUILT' and summary['module_index'].get('verified') is True
          and summary['module_index']['sha256'] == indexSha
          and summary['module_index']['bytes'] == assets[INDEX]['size']
          and index['core']['manifest_sha256'] == summary['core_sha256']
          == hashlib.sha256((json.dumps(core, sort_keys=True, separators=(',', ':'), allow_nan=False)
                             + '\n').encode()).hexdigest(), 'Release/Core/build/index provenance differs')
  indexed = {x['module_id']: x for x in index['modules']}
  packages = {x['module_id']: x for x in summary['module_archives']}
  require(len(indexed) == len(index['modules']) and len(packages) == len(summary['module_archives'])
          and set(indexed) == set(packages) == set(core['catalog']), 'Incomplete/duplicate module set')
  def checkArchive(arc):
    a = assets[arc['name']]
    require(a['size'] == arc['bytes'] and a['digest'] == 'sha256:' + arc['sha256']
            and arc['sha256'] == checksums.get(a['name']), 'Release/archive identity differs: ' + a['name'])
  checkArchive(index['core']['archive'])
  mods = {}
  for mid, row in indexed.items():
    package, arc = packages[mid], row['archive']
    checkArchive(arc)
    require(re.fullmatch(r'(?:feature|resource|runtime)\.[a-z0-9][a-z0-9.-]*', mid)
            and PureWindowsPath(package['path']).name == arc['name']
            and package['bytes'] == arc['bytes'] and package['sha256'] == arc['sha256']
            and package['manifest_sha256'] == row['manifest_sha256']
            and package['verified'] is True, 'Module archive and original build records disagree')
    mods[mid] = {'release_asset': assets[arc['name']], 'archive_path': 'modules/' + arc['name'],
                 **{k: package[k] for k in ('bytes','sha256','manifest_sha256')}}
  origin = {'schema_version': 1, 'repository': RELEASE_REPO, 'release_id': release['id'], 'tag': tag,
            'index_sha256': indexSha, 'draft': release['draft'], 'assets': assets}
  full = not (metadataOnly or modulesOnly or admissionOnly)
  if full or modulesOnly:
    (output/'modules').mkdir()
    for m in mods.values():
      get(m['release_asset']['name'], m['archive_path'], MAX_MODULE_ARCHIVE_BYTES)
  if full:
    prod = readJson(get(PRODUCT, 'source-product-summary.json', 32*1024**2))
    require(prod['core_sha256'] == summary['core_sha256'] and prod['build'] == core['build']
            and prod.get('status') == identity['product_status'], 'Source product acceptance differs')
  if full or admissionOnly:
    archive = get(EVIDENCE, EVIDENCE, MAX_EVIDENCE_ARTIFACT_BYTES)
    with zipfile.ZipFile(archive) as z:
      if full:
        writeJson(output / 'source-installed-distributions.json', packagedInventory(z, summary))
      for member, dest in (('reports/core-admission-runw.exe','source-admission-runw.exe'),
                           ('reports/core-admission-toolchain.json','source-admission-toolchain.json')):
        (output / dest).write_bytes(readEvidenceMember(z, 'build-evidence/' + member))
    archive.unlink()
    tool = readJson(output / 'source-admission-toolchain.json')
    require(core['admission_bootloader_sha256'] == tool.get('bootloader_sha256') == fileHash(output/'source-admission-runw.exe')
            and core['core_update_launcher_sha256'] == tool.get('upgrade_launcher_sha256'),
            'Guarded binary and launcher must match the indexed Core manifest')
  if full:
    get(index['core']['archive']['name'], 'source-core.zip', MAX_MODULE_ARCHIVE_BYTES)
    runId = identity['candidate_run_id']
    writeJson(output/'reuse-source.json', {
        'schema_version':1,'type':'visionworkshop-module-reuse-source','repository':REPOSITORY,
        'source_run':{'id':runId, 'run_attempt':identity['candidate_run_attempt'],'status':'completed',
                      'head_sha':identity['builder_commit'],'html_url':'https://github.com/'+REPOSITORY+'/actions/runs/'+str(runId)},
        'release_origin':{k:origin[k] for k in ('repository','tag','release_id','index_sha256')},
        'build_summary':objectRecord(output/'source-build-summary.json'),
        'installed_distributions':objectRecord(output/'source-installed-distributions.json'),
        'source_product_acceptance':{**objectRecord(output/'source-product-summary.json'), 'status':prod['status'],
                                    'gpu_hardware':prod.get('gpu_hardware')}, 'modules':mods})
  origin['downloaded_bytes'] = sum(assets[n]['size'] for n in downloaded)
  origin['downloaded_assets'] = downloaded
  writeJson(output/'release-source.json', origin)
  return origin


if __name__ == '__main__':
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('--request', type=Path)
  p.add_argument('--release-tag')
  p.add_argument('--index-sha256')
  p.add_argument('--release-id', type=int)
  p.add_argument('--output', type=Path, required=True)
  modes = p.add_mutually_exclusive_group()
  modes.add_argument('--metadata-only', action='store_true')
  modes.add_argument('--modules-only', action='store_true')
  modes.add_argument('--admission-only', action='store_true')
  args = p.parse_args()
  if args.request is not None:
    if args.release_tag or args.index_sha256 or args.release_id:
      p.error('--request cannot be combined with an explicit Release identity')
    selection = readJson(args.request, maximumBytes=1024**2)['reuse_baseline']
    require(isinstance(selection, dict) and set(selection) in
            ({'release_tag','index_sha256'}, {'release_tag','index_sha256','release_id'}),
            'Request does not contain an exact Release baseline')
    args.release_tag, args.index_sha256 = selection['release_tag'], selection['index_sha256']
    args.release_id = selection.get('release_id')
  if not args.release_tag or not args.index_sha256:
    p.error('both tag and index digest are required')
  receipt = prepare(args.release_tag, args.index_sha256, args.output, releaseId=args.release_id,
                    metadataOnly=args.metadata_only, modulesOnly=args.modules_only, admissionOnly=args.admission_only)
  print('Verified Release',receipt['release_id'], 'Downloaded bytes', receipt['downloaded_bytes'])
