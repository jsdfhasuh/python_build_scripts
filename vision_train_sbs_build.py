"""Build a new P5 root and its immutable independent materials. Never publishes a release."""

import copy
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

from build_config import BuildConfigError
from build_records import fileHash
from build_records import rejectLinks
from scripts.build_windows_native import buildNativeExecutable
from scripts.build_windows_native import verifyIconData
from vision_train_sbs_archive import BLOCK
from vision_train_sbs_archive import ZSTD_VERSION
from vision_train_sbs_archive import ZSTD_WHEEL
from vision_train_sbs_archive import ZSTD_WHEEL_SHA256
from vision_train_sbs_archive import canonicalJson
from vision_train_sbs_archive import digestJson
from vision_train_sbs_archive import fileRows
from vision_train_sbs_archive import packageMaterial
from vision_train_sbs_archive import regularFiles
from vision_train_sbs_receipts import captureSource
from vision_train_sbs_receipts import selectPrevious
import vision_train_sbs_ocr as ocr
from vision_train_sbs_delivery import ABI, ENTRY, initialBoot, splitBaseline, verifyMaterial


def writeRecord(path: Path, value: object) -> None:
  with path.open('xb') as output:
    output.write(canonicalJson(value))


def coreSlot(version: str, buildId: str) -> str:
  # The slot is a physical key, not an alias for a version or the security identity.
  return 'core-' + digestJson([version, buildId])[:32]


def fontFiles(core: Path, profile: dict) -> list[dict]:
  """Bind the two offline-font receipt inputs without projecting the Core inventory."""
  from vision_train_modular_build import verifyPreparedCoreResource
  files = []
  for name in ('NotoSansCJKsc-Regular.otf', 'LICENSE-NotoSansCJK.txt'):
    relative = 'static/fonts/' + name
    matches = [r for r in profile['core_prepared_resources'] if r['path'] == relative]
    if len(matches) != 1:
      raise BuildConfigError('Missing or duplicate fixed font resource: ' + relative)
    declaration = matches[0]
    path = 'python/' + relative
    verifyPreparedCoreResource(core / path, declaration)
    files.append({'path': path, 'size': declaration['size'], 'sha256': declaration['sha256']})
  return files


def copyZstandard(wheel: Path, core: Path, lock: dict) -> None:
  rejectLinks(wheel)
  if wheel.name != ZSTD_WHEEL or fileHash(wheel) != ZSTD_WHEEL_SHA256:
    raise BuildConfigError('Supply the pinned Windows cp312 zstandard wheel, not the installed environment')
  with zipfile.ZipFile(wheel) as archive:
    names = set()
    for item in archive.infolist():
      if item.is_dir():
        continue
      path = Path(item.filename)
      if (path.is_absolute() or any(p in ('', '.', '..') for p in item.filename.split('/'))
          or path.parts[0] not in ('zstandard', 'zstandard-0.25.0.dist-info')
          or '\\' in item.filename or ':' in item.filename or item.filename.casefold() in names):
        raise BuildConfigError('Unexpected path in pinned zstandard wheel: ' + item.filename)
      names.add(item.filename.casefold())
      target = core / 'site-packages' / path
      target.parent.mkdir(parents=True, exist_ok=True)
      with archive.open(item) as source, target.open('xb') as output:
        shutil.copyfileobj(source, output, BLOCK)
  lock['distributions']['zstandard'] = {'version': ZSTD_VERSION, 'owner': 'core',
    'import_roots': ['zstandard'], 'requires_dist': [],
    'download': {'filename': ZSTD_WHEEL, 'sha256': ZSTD_WHEEL_SHA256,
                 'url': 'https://pypi.org/project/zstandard/' + ZSTD_VERSION + '/#files'}}


def moduleEntries(root: Path, imports: list[str], resources: dict[str, str], rows: list[dict]) -> list[str]:
  paths = {row['path'] for row in rows}
  entries = set()
  for logical, relative in resources.items():
    required = {relative + '/' + name for name in ocr.entryFiles(logical)}
    if required:
      if not required <= paths:
        raise BuildConfigError('Incomplete OCR resource entrypoints: ' + logical)
      entries.update(required)
    elif relative in paths:
      entries.add(relative)
    else:
      candidates = sorted(p for p in paths if p.startswith(relative + '/'))
      if not candidates:
        raise BuildConfigError('Resource owner does not physically provide ' + logical)
      # A declared directory is an import boundary; check a concrete file without a tree walk.
      entries.add(candidates[0])
  for name in imports:
    base = 'site-packages/' + name
    for relative in (base + '/__init__.py', base + '.py'):
      if relative in paths:
        entries.add(relative)
        break
    else:
      alternative = sorted(p for p in paths if (p.startswith(base + '.') and p.endswith('.pyd'))
                           or p.startswith(base + '/'))
      if alternative:
        entries.add(alternative[0])
  if not entries:
    raise BuildConfigError('Module has no declared working import or resource entry: ' + root.name)
  return sorted(entries)


def moduleRecord(moduleId: str, declaration: dict, ownership: dict, lock: dict,
                 resources: dict, files: list[dict], root: Path) -> dict:
  from vision_train_modular_build import nativeDirectories
  wheels = {}
  # The producer already resolved all extras, providers and marker edges for this consumer.
  # Never put the global lock digest, build IDs or release revisions into module compatibility.
  names = set(ownership['consumer_distributions'].get(moduleId, ())) | set(declaration['distributions'])
  for name in sorted(names):
    record = lock['distributions'][name]
    if 'download' in record:
      origin = record['download']
      wheels[name] = {'version': record['version'], 'owner': record['owner'],
                      'sha256': origin['sha256']}
    else:
      wheels[name] = {'version': record['version'], 'owner': record['owner'],
                      'git_commit': record['source']['commit']}
  contract = {'python': lock['python'], 'kind': declaration['kind'], 'requires': declaration['requires'],
              'import_roots': declaration['import_roots'], 'wheels': wheels,
              'python_paths': ['site-packages'] if declaration['import_roots'] else [],
              'dll_dirs': nativeDirectories(files, modulePayload=True), 'resources': resources,
              'entrypoints': moduleEntries(root, declaration['import_roots'], resources, files)}
  if moduleId in ocr.NATIVE_FILES:
    native = {row['path'] for row in files if row['path'].startswith((
      'site-packages/nvidia/', 'site-packages/paddle/', 'site-packages/paddle2onnx/'))
      and row['path'].lower().endswith(('.pyd', '.dll'))}
    contract['entrypoints'] = sorted(native.union(contract['entrypoints']))
  return {'protocol_version': 5, 'module_id': moduleId, 'contract': contract,
          'content_sha256': digestJson(files), 'contract_sha256': digestJson(contract)}


def bindPrevious(previous: Path, archive: dict, directory: Path) -> dict:
  paths = verifyMaterial(previous, archive)
  copied = copy.deepcopy(archive)
  for source, part in zip(paths, copied['parts'], strict=True):
    origin = part['source']
    relative = origin['path'] if origin['kind'] == 'offline' else 'materials/'+part['sha256']+'/'+part['name']
    target = directory / relative
    if target.exists() and (target.stat().st_size != part['size'] or fileHash(target) != part['sha256']):
      relative = 'materials/'+part['sha256']+'/'+part['name']
      target = directory / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if origin['kind'] == 'github':
      part['original_source'] = origin
    part['source'] = {'kind':'offline', 'path':relative}
    if target.exists():
      if target.stat().st_size != part['size'] or fileHash(target) != part['sha256']:
        raise BuildConfigError('Conflicting historical material: ' + target.name)
      continue
    try:
      target.hardlink_to(source)
    except OSError:
      with source.open('rb') as reader, target.open('xb') as writer:
        shutil.copyfileobj(reader, writer, BLOCK)
      if fileHash(target) != part['sha256']:
        raise BuildConfigError('Historical part copy did not verify: ' + target.name)
  return copied


def baselineZip(layout: Path, destination: Path, *, initialSnapshot: dict | None = None) -> dict:
  files = regularFiles(layout)
  overlay = {}
  if initialSnapshot is not None:
    files = [(name,path) for name,path in files if not name.startswith('state/')]
    overlay = {'state/install.lock':b'', 'state/boot.ini':initialBoot(initialSnapshot),
               'state/snapshots/'+initialSnapshot['id']+'.json':canonicalJson(initialSnapshot)}
  size = 0
  with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6,
                       allowZip64=True) as archive:
    # These empty managed directories are required before the first process can acquire a lease.
    for relative in ('state/leases', 'modules', 'staging', 'cache'):
      if not (layout / relative).is_dir():
        raise BuildConfigError('Incomplete baseline layout: ' + relative)
      info = zipfile.ZipInfo('VisionWorkshop/' + relative + '/', (1980, 1, 1, 0, 0, 0))
      info.create_system, info.external_attr = 3, (0o40755 << 16) | 0x10
      archive.writestr(info, b'')
    for relative, data in sorted(overlay.items()):
      info = zipfile.ZipInfo('VisionWorkshop/' + relative, (1980, 1, 1, 0, 0, 0))
      info.create_system, info.external_attr = 3, 0o100644 << 16
      info.compress_type = zipfile.ZIP_DEFLATED
      archive.writestr(info,data)
      size += len(data)
    for relative, path in files:
      size += path.stat().st_size
      info = zipfile.ZipInfo('VisionWorkshop/' + relative, (1980, 1, 1, 0, 0, 0))
      info.create_system, info.external_attr = 3, 0o100644 << 16
      info.compress_type = zipfile.ZIP_DEFLATED
      with path.open('rb') as source, archive.open(info, 'w', force_zip64=True) as output:
        shutil.copyfileobj(source, output, BLOCK)
  length, digest = destination.stat().st_size, fileHash(destination)
  name = destination.name
  return {'format': 'zip', 'size': length, 'sha256': digest, 'file_count': len(files)+len(overlay),
          'expanded_size': size, 'parts': [{'name': name, 'size': length, 'sha256': digest,
                                           'source': {'kind': 'offline', 'path': name}}]}


def verifyBaselineIcons(archive: Path, slot: str, branding: dict) -> None:
  """Check the shipping bytes before splitting the ZIP into volumes."""
  core = f'VisionWorkshop/versions/{slot}/'
  with zipfile.ZipFile(archive) as bundle:
    icon = bundle.read(core + 'python/' + branding['window_icon'])
    if hashlib.sha256(icon).hexdigest() != branding['window_icon_sha256']:
      raise BuildConfigError('Packaged window icon differs from the approved branding')
    launcher = bundle.read('VisionWorkshop/VisionWorkshop.exe')
    if launcher != bundle.read(core + 'launcher.bin'):
      raise BuildConfigError('Packaged launcher differs from the Core update payload')
    verifyIconData(launcher, icon, 'VisionWorkshop.exe')
    verifyIconData(bundle.read(core + ENTRY), icon, ENTRY)


def closure(chosen: list[str], records: dict) -> list[str]:
  seen, pending = set(), list(chosen)
  while pending:
    name = pending.pop()
    if name not in records:
      raise BuildConfigError('Unknown module selected for the baseline: ' + name)
    if name not in seen:
      seen.add(name)
      pending.extend(records[name]['requires'])
  return sorted(seen)


def finishCandidate(args, output: Path, reports: Path, core: Path, modules: Path,
                    source: Path, sourceState: dict, packagerState: dict, ownership: dict,
                    resources: dict, profile: dict, distributions: dict, applicationRoots: list,
                    sourcePackage: dict, lock: dict, buildInfo: dict, branding: dict,
                    crtRoot: Path, crtProfile: dict) -> dict:
  from vision_train_modular_build import buildFrozenCore, makeCatalog, nativeDirectories
  from vision_train_modular_build import copyFile
  if not re.fullmatch(r'[A-Za-z0-9._+\-]{1,96}', args.build_id):
    raise BuildConfigError('Invalid Core build ID')
  media = output / 'media'
  media.mkdir()
  sourceIds = {'app_sha': sourceState['commit'], 'packager_sha': packagerState['commit']}
  release = {'channel': args.channel, 'core_version': args.core_version,
             'release_revision': args.release_revision}
  layout = core.parents[1]
  history = []
  for path in (args.previous_media or []):
    previous = json.loads(path.read_bytes())
    if previous.get('protocol_version') != 5 or not isinstance(previous.get('modules'), dict):
      raise BuildConfigError('Prior media does not contain a P5 catalog')
    history.append((path,previous))
  missingHistory=[]
  copyZstandard(args.zstandard_wheel, core, lock)
  writeRecord(core / 'dependency-lock.json', lock)
  catalog = makeCatalog(profile, ownership, distributions, resources, sourcePackage)
  receiptDir = reports / 'shipped-wheel-evidence'
  receiptDir.mkdir()
  metadataCatalog, selected, reused, sourceSelections = {}, {}, [], {}
  for name, declaration in sorted(catalog.items()):
    base = modules / name
    files = fileRows(base / 'payload')
    record = moduleRecord(name, declaration, ownership, lock, resources.get(name, {}), files, base)
    writeRecord(base / 'module.json', record)
    writeRecord(base / 'module-files.json', files)
    receipt = captureSource(name, record, files, base / 'payload', distributions, lock)
    contractId, contentId = record['contract_sha256'], record['content_sha256']
    metadataCatalog[name] = {'label': declaration['label'], 'kind': declaration['kind'],
                             'requires': declaration['requires'], 'contract_sha256': contractId}
    previousRows=[(path,doc['modules'][name]) for path,doc in history if name in doc['modules']]
    previousRows.sort(key=lambda item:item[1].get('content_sha256') != contentId)
    archive=None
    for path,prior in previousRows:
      if prior.get('contract_sha256')!=contractId:
        continue
      used, differences = receipt, {}
      if prior.get('content_sha256')!=contentId:
        original=path.parent.parent/'reports/shipped-wheel-evidence'/(name+'.json')
        used,differences=selectPrevious(receipt,original,prior,distributions,media=path.parent)
        if not differences:
          continue
      try:
        archive=bindPrevious(path.parent,prior['archive'],media)
      except FileNotFoundError:
        missingHistory.append({'module':name,'archive_sha256':prior['archive']['sha256']})
        continue
      if differences:
        receipt,contentId=used,used['content_sha256']
        sourceSelections[name]=differences
      reused.append(name)
      break
    receiptPath=receiptDir/(name+'.json')
    writeRecord(receiptPath,receipt)
    if archive is None:
      rows = [{'path': 'payload/' + row['path'], 'size': row['size'], 'sha256': row['sha256']}
              for row in files]
      rows.extend({'path': p, 'size': (base / p).stat().st_size, 'sha256': fileHash(base / p)}
                  for p in ('module.json', 'module-files.json'))
      archive = packageMaterial(base, media, name + '-' + contentId[:20] + '-'
                                + contractId[:12] + '.tar.zst', files=sorted(rows, key=lambda r:r['path']))
    selected[name] = {**metadataCatalog[name], 'content_sha256': contentId, 'archive': archive,
                      'ownership_receipt_sha256': fileHash(receiptPath)}
  # P5 clients including 1.1.1 fetch the Core archive, never the baseline ZIP.
  nativeDir = output / 'compiler-launcher'
  nativeDir.mkdir()
  launcherSource = source / 'scripts/native/sbs-launcher.c'
  icon = Path(branding['icon_source'])
  launcher, log = buildNativeExecutable(nativeDir, launcherSource, 'VisionWorkshop.exe', 'sbs-launcher',
                                        ('user32.lib', 'shell32.lib'), compileOptions=('/utf-8',),
                                        icon=icon)
  launcherSha = fileHash(launcher)
  copyFile(launcher, layout / 'VisionWorkshop.exe')
  copyFile(launcher, core / 'launcher.bin')
  # No release revision, module content hashes or full payload tables in this metadata.
  preloads = [{'path': crtProfile['core_files'][name], 'sha256': crtProfile['files'][name]['sha256']}
              for name in crtProfile['preload_order']]
  filesBeforeFreeze = [{'path': name} for name, _ in regularFiles(core)]
  coreRecord = {'protocol_version': 5, 'launcher_api': 1, 'state_format': 1,
    'launcher_sha256': launcherSha,
    'core_build_id': args.build_id, 'version': args.core_version, 'source': sourceIds,
    'font_files': fontFiles(core, profile),
    'python': lock['python'], 'entrypoint': 'VisionWorkshopCore.exe',
    'dependency_lock_sha256': fileHash(core / 'dependency-lock.json'), 'catalog': metadataCatalog,
    'python_paths': ['python', 'site-packages', 'python/X-AnyLabeling'],
    'import_roots': sorted(set(applicationRoots) | {'zstandard'} | {name for name, owner in
                                  ownership['import_owners'].items() if owner == 'core'}),
    'dll_dirs': nativeDirectories(filesBeforeFreeze), 'preload_dlls': preloads,
    'entrypoints': ['VisionWorkshopCore.exe', '_internal/python312.dll', 'python/main.py',
                    'site-packages/zstandard/__init__.py']}
  writeRecord(core / 'core.json', coreRecord)
  buildFrozenCore(args.build_python.resolve(), buildInfo, core, coreRecord, output, reports,
                  icon, crtRoot, crtProfile, sbsSource=source,
                  sbsOptional=tuple(root for spec in catalog.values() for root in spec['import_roots']))
  files = fileRows(core)
  if (fileHash(layout / 'VisionWorkshop.exe') != launcherSha or not any(
      row['path'] == 'launcher.bin' and row['sha256'] == launcherSha for row in files)):
    raise BuildConfigError('The root and Core must contain the same launcher')
  from vision_train_modular_build import P5_RETIRED_ENTRIES, P5_RETIRED_SCRIPTS
  paths={row['path'] for row in files}
  required={'python/'+p for p in ('sbs_catalog.py','sbs_media.py','sbs_runtime.py','sbs_transfer.py',
            'module_runtime_check.py','module_runtime_check_snapshot.py','project__func/model_resources.py',
            'project__func/project_reopen.py')}
  if ocr.WORKER in catalog:
    required.update('python/' + p for p in (
      'ocr_worker_entry.py', 'module_runtime_check_ocr.py',
      'module_capabilities.py', 'backend/base.py',
      'kaggle_func/ocr_build.py', 'kaggle_func/ocr_cloud_entry.py', 'kaggle_func/runtime_bootstrap.py',
      'kaggle_func/build_contract.py', 'kaggle_func/payload_contract.py',
      'backend/ocr_recipe.py', 'backend/paddleocr_backend.py',
      'backend/ocr_checkpoint.py', 'backend/ocr_train_worker.py',
      'backend/ocr_export_worker.py', 'backend/ocr_native_probe.py', 'backend/ocr_onnx.py'))
  retired = {'python/'+p for p in P5_RETIRED_ENTRIES}
  retired.update('python/scripts/'+p for p in P5_RETIRED_SCRIPTS)
  if not required<=paths or paths & retired:
    raise BuildConfigError('The P5 Core is missing its product platform/diagnostics or contains pre-P5 runners')
  if {p['path'] for p in files if p['path'].lower().endswith(('python312.dll', 'python3.dll'))} != {
      '_internal/python312.dll', '_internal/python3.dll'}:
    raise BuildConfigError('Unexpected embedded Python runtime ownership')
  writeRecord(core / 'core-files.json', {'files': files})
  inventory = fileHash(core / 'core-files.json')
  manifest = fileHash(core / 'core.json')
  files.append({'path': 'core-files.json', 'size': (core / 'core-files.json').stat().st_size,
                'sha256': inventory})
  coreArchive = packageMaterial(core, media, 'VisionWorkshop-Core-' + manifest[:20] + '-'
                                + inventory[:12] + '.tar.zst', files=sorted(files, key=lambda r:r['path']))
  # Move, do not copy, selected slots into the new standalone layout.
  chosen = closure(args.install_module, selected)
  snapshot = {'protocol_version': 5, 'core': {'slot': core.name, 'manifest_sha256': manifest,
              'inventory_sha256': inventory}, 'modules': {}, 'release': release,
              'materials': {'core': coreArchive, 'modules': {}}, 'reason': 'initial-install'}
  for name in chosen:
    item = selected[name]
    slot = 'module-' + item['content_sha256'][:24] + '-' + item['contract_sha256'][:16]
    target = layout / 'modules' / name / slot
    target.parent.mkdir(parents=True, exist_ok=True)
    if name not in sourceSelections:
      (modules / name).rename(target)
    snapshot['modules'][name] = {'slot': slot, 'content_sha256': item['content_sha256'],
                                 'contract_sha256': item['contract_sha256']}
    snapshot['materials']['modules'][name] = item['archive']
  snapshot['id'] = digestJson(snapshot)[:32]
  # The app owns the on-disk boot grammar and the initial stable-only state.
  recordPath = reports / 'initial-snapshot.json'
  writeRecord(recordPath, snapshot)
  fromOriginal = set(chosen) & sourceSelections.keys()
  if fromOriginal:
    # Only selected originals not already staged need decoding. Use the same bounded P5 consumer.
    existing = {**snapshot, 'modules': {k:v for k,v in snapshot['modules'].items() if k not in fromOriginal},
                'materials': {'core': coreArchive, 'modules': {k:v for k,v in
                              snapshot['materials']['modules'].items() if k not in fromOriginal}}}
    existing['id'] = digestJson(existing)[:32]
    priorPath = reports / 'baseline-already-staged.json'
    writeRecord(priorPath, existing)
    for location in ('state', 'state/leases', 'staging', 'cache'):
      (layout / location).mkdir(exist_ok=True)
    subprocess.run([str(args.build_python), '-I', '-B', '-c',
      'import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]);'
      'from sbs_transfer import prepare_combination; '
      'snap=json.loads(Path(sys.argv[3]).read_bytes()); '
      'prepared=prepare_combination(Path(sys.argv[2]),snap,current=json.loads(Path(sys.argv[4]).read_bytes()),'
      'offline_root=Path(sys.argv[5])); assert prepared==snap',
      str(source), str(layout), str(recordPath), str(priorPath), str(media)], check=True, timeout=1800)
  subprocess.run([str(args.build_python), '-I', '-B', '-c',
    'import json,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);'
    'from sbs_runtime import initialise_layout;'
    'initialise_layout(Path(sys.argv[2]),json.loads(Path(sys.argv[3]).read_bytes()))',
    str(source), str(layout), str(recordPath)], check=True, timeout=60)
  baselineFile=media/('VisionWorkshop-'+args.core_version+'-r'+str(args.release_revision)+'.zip')
  baseline = baselineZip(layout, baselineFile)
  verifyBaselineIcons(baselineFile, core.name, branding)
  baseline, bootstrap = splitBaseline(baselineFile, baseline)
  releaseDoc = {'protocol_version': 5, 'launcher_api': 1, 'state_format': 1, **release,
                'release_notes': args.bound_notes, 'python': ABI, 'entrypoint': ENTRY,
                'source': sourceIds, 'core': {'core_build_id': args.build_id, 'source': sourceIds,
                'manifest_sha256': manifest, 'inventory_sha256': inventory, 'archive': coreArchive,
                'dependency_lock_sha256':coreRecord['dependency_lock_sha256']},
                'modules': selected, 'baseline': baseline}
  if bootstrap:
    releaseDoc['baseline_bootstrap']=bootstrap
  from vision_train_sbs_delivery import confirmPair
  confirmPair(source,Path(__file__).resolve().parent,sourceIds)
  writeRecord(media / 'release-manifest.json', releaseDoc)
  writeRecord(media / 'offline-bundle.json', releaseDoc)
  result = {'status': 'BUILT', 'protocol_version': 5, 'published': False,
            'scope': 'New independent offline Protocol-5 candidate; no public release.',
            'source': sourceIds, 'release': release, 'baseline': baseline, 'snapshot': snapshot['id'],
            'core_slot': core.name, 'core_manifest_sha256': manifest, 'core_inventory_sha256': inventory,
            'module_count': len(selected), 'reused_module_archives': reused,
            'missing_prior_parts_rebuilt_or_relocated':missingHistory,
            'release_manifest_sha256':fileHash(media/'release-manifest.json'),
            'local_reused_compressed_bytes':sum(selected[name]['archive']['size'] for name in reused),
            'verified_original_RECORD_selections': sourceSelections,
            'verified_icon_sha256': branding['window_icon_sha256'],
            'launcher_source_sha256': fileHash(launcherSource), 'launcher_sha256': launcherSha,
            'launcher_compile_log_sha256': fileHash(log)}
  writeRecord(reports / 'sbs-build-summary.json', result)
  return result
