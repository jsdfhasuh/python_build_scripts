"""Select immutable original module materials, without normalising third-party RECORDs."""

import base64
import hashlib
import json
from pathlib import Path

from build_config import BuildConfigError
from vision_train_modular_receipts import qualifyReceiptRows
from vision_train_modular_receipts import recordProjection
from vision_train_sbs_archive import digestJson


def captureSource(moduleId: str, record: dict, files: list[dict], payload: Path,
                  distributions: dict, lock: dict) -> dict:
  owners = {}
  for name, distribution in distributions.items():
    metadata = distribution['metadata_path']
    owners['site-packages/' + metadata + '/RECORD'] = (name, distribution)
  receipts = {}
  for item in files:
    relative = item['path']
    if relative not in owners:
      continue
    name, dist = owners[relative]
    if lock['distributions'][name]['owner'] != moduleId:
      raise BuildConfigError('Distribution RECORD has a different catalogue owner: ' + name)
    data = (payload / relative).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != item['sha256'] or sha != dist['record_sha256']:
      raise BuildConfigError('RECORD bytes no longer match their original wheel installation: ' + name)
    _, rows, omitted = recordProjection(data)
    if rows != dist['records'] or omitted != dist['preparation_only_files']:
      raise BuildConfigError('Independent installed RECORD evidence differs: ' + name)
    origin = lock['distributions'][name]['download']
    receipts[relative] = {'distribution': name, 'version': dist['version'],
                          'url': origin['url'], 'wheel_sha256': origin['sha256'],
                          'raw': base64.b64encode(data).decode('ascii')}
  return {'module_id': moduleId, 'content_sha256': record['content_sha256'],
          'contract_sha256': record['contract_sha256'], 'files': files, 'receipts': receipts}


def publishedReceipt(media: Path, previous: dict, fresh: dict) -> dict | None:
  '''Use the original public bytes only if they reproduce the pinned receipt exactly.'''
  import tarfile
  import zstandard
  from vision_train_sbs_archive import BLOCK
  from vision_train_sbs_delivery import _Parts, verifyMaterial

  archive = previous['archive']
  if not fresh['receipts'] or not all(p['source']['kind'] == 'github' for p in archive['parts']):
    return None
  try:
    paths = verifyMaterial(media, archive)
  except FileNotFoundError:
    return None
  receipts, files = {}, None
  # Wheel metadata is only a candidate: the old digest must also bind every URL and wheel SHA.
  with _Parts(paths) as fd, zstandard.ZstdDecompressor().stream_reader(fd, closefd=False) as stream:
    with tarfile.open(fileobj=stream, mode='r|', bufsize=BLOCK) as tar:
      for item in tar:
        path = item.name.removeprefix('payload/')
        if item.name != 'module-files.json' and not (
            item.name.startswith('payload/') and path in fresh['receipts']):
          continue
        if not item.isreg() or item.sparse or not 0 < item.size <= 64 * 1024**2:
          raise BuildConfigError('Invalid P5 archive evidence member')
        with tar.extractfile(item) as source:
          data = source.read()
        if item.name == 'module-files.json':
          files = json.loads(data)
        else:
          receipts[path] = {**fresh['receipts'][path], 'raw': base64.b64encode(data).decode('ascii')}
  old = {**fresh, 'content_sha256': previous['content_sha256'], 'files': files, 'receipts': receipts}
  return old if digestJson(old) == previous['ownership_receipt_sha256'] else None


def selectPrevious(fresh: dict, previousPath: Path, previous: dict,
                   distributions: dict, *, media: Path | None = None) -> tuple[dict, dict]:
  """Use a WHOLE prior archive only when every difference is an evidenced installer receipt."""
  if (previous.get('contract_sha256') != fresh['contract_sha256']
      or 'ownership_receipt_sha256' not in previous):
    return fresh, {}
  if previousPath.is_file():
    raw = previousPath.read_bytes()
    if hashlib.sha256(raw).hexdigest() != previous['ownership_receipt_sha256']:
      raise BuildConfigError('Historical wheel ownership receipt has changed')
    old = json.loads(raw)
  else:
    old = publishedReceipt(media, previous, fresh) if media else None
    if old is None:
      return fresh, {}
  if (old['module_id'] != fresh['module_id'] or old['contract_sha256'] != fresh['contract_sha256']
      or digestJson(old['files']) != old['content_sha256']
      or old['content_sha256'] != previous['content_sha256']):
    raise BuildConfigError('Historical records do not identify the requested module')
  changes = {}
  if len(old['files']) != len(fresh['files']):
    return fresh, {}
  for before, after in zip(old['files'], fresh['files'], strict=True):
    if before == after:
      continue
    path = before['path']
    if (path != after['path'] or before['size'] != after['size']
        or not path.endswith('.dist-info/RECORD')):
      return fresh, {}
    a = old['receipts'].get(path)
    b = fresh['receipts'].get(path)
    if not a or not b or {k:v for k,v in a.items() if k!='raw'} != {k:v for k,v in b.items() if k!='raw'}:
      return fresh, {}
    source = base64.b64decode(a['raw'], validate=True)
    freshData = base64.b64decode(b['raw'], validate=True)
    if (len(source) != before['size'] or hashlib.sha256(source).hexdigest() != before['sha256']
        or len(freshData) != after['size'] or hashlib.sha256(freshData).hexdigest() != after['sha256']):
      raise BuildConfigError('Source RECORD digest is not bound to the shipped file')
    dist = distributions[a['distribution']]
    try:
      changed = qualifyReceiptRows(source, freshData, dist, dist)
    except BuildConfigError:
      # This is an actual content change, NOT permission to patch any original bytes.
      return fresh, {}
    changes[path] = {'distribution': a['distribution'], 'wheel_sha256': a['wheel_sha256'],
                     'source_sha256': before['sha256'], 'fresh_sha256': after['sha256'],
                     'generated_only': changed}
  return (old, changes) if changes else (fresh, {})
