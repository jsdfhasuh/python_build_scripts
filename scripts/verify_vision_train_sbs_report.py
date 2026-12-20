"""Verify evidence emitted by a real GUI/worker-authorized P5 diagnostic. Never launch the internal Core."""

import argparse
from pathlib import Path
import json
import os
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from build_records import fileHash, rejectLinks
from path_boundary import ioPath, logicalPath
from vision_train_sbs_archive import digestJson
from vision_train_sbs_delivery import ABI, ENTRY, hashValue, readFile, require, safeRelative
from vision_train_sbs_ocr import PADDLE, WORKER


def matchesInstalledFile(reported: str, expected: Path) -> bool:
  if not isinstance(reported, str):
    return False
  actual = Path(reported)
  plain = logicalPath(expected)
  extended = ioPath(expected)
  if (not actual.is_absolute() or '..' in actual.parts
      or Path(actual.anchor) not in (Path(plain.anchor), Path(extended.anchor))):
    return False
  try:
    # A genuine 8.3 spelling may differ lexically. Do not follow an out-of-slot
    # symlink or junction to make it equal. samefile alone also accepts hard links.
    if actual not in (plain, extended):
      rejectLinks(actual)
    return (extended.is_file() and logicalPath(actual.resolve(strict=True)) == plain
            and os.path.samefile(reported, extended))
  except (OSError, RuntimeError):
    return False


def verifyCompute(root: Path, snapshot: dict, report: dict) -> None:
  """Compare loaded libraries with the selected physical slots without importing product code."""
  isOcr = report['case'] == 'ocr'
  rows = report.get('compute_files')
  require(report.get('compute_role') == ('ocr' if isOcr else 'desktop') and isinstance(rows, list),
          'Missing or inconsistent diagnostic process role')
  cuda = ('cudart', 'cublas', 'cudnn', 'cufft', 'curand', 'cusolver', 'cusparse', 'nvrtc',
          'nvjitlink', 'nvblas', 'cupti', 'libiomp', 'libomp', 'libgomp')
  providers = {cuda: PADDLE if isOcr else 'runtime.torch', ('torch', 'c10'): 'runtime.torch',
               ('libpaddle', 'phi.dll'): PADDLE, ('paddle2onnx',): WORKER,
               ('onnxruntime',): 'runtime.ort'}
  allowed = {PADDLE, WORKER, 'runtime.ort'} if isOcr else {'runtime.torch', 'runtime.ort'}

  def provider(name):
    return next((value for keys, value in providers.items() if name.startswith(keys)), None)

  inventories, seen = {}, set()
  for item in rows:
    owner = item['owner']
    name = Path(item['path']).name.casefold()
    expected = provider(name) or owner
    require(owner in allowed and owner == expected and owner in snapshot['modules']
            and name not in seen and name.endswith(('.dll', '.pyd')),
            'Duplicate or unexpected compute provider: ' + name)
    seen.add(name)
    require({k: item[k] for k in ('path', 'sha256', 'bytes')} in report['native_files'],
            'Compute evidence absent from the native file report')
    if owner not in inventories:
      slot = snapshot['modules'][owner]
      directory = root / 'modules' / owner / safeRelative(slot['slot'])
      table = readFile(directory / 'module-files.json')
      require(digestJson(table) == slot['content_sha256'], 'Wrong diagnostic module inventory')
      inventories[owner] = directory / 'payload', {row['path']: row for row in table}
    payload, files = inventories[owner]
    path = logicalPath(Path(item['path']).resolve())
    require(path.is_relative_to(payload), 'Out-of-slot compute library')
    pinned = files.get(path.relative_to(payload).as_posix())
    require(pinned and matchesInstalledFile(item['path'], path)
            and item['bytes'] == pinned['size'] == ioPath(path).stat().st_size
            and item['sha256'] == pinned['sha256'] == fileHash(ioPath(path)),
            'Compute library differs from the mounted inventory')
  for item in report['native_files']:
    name = Path(item['path']).name.casefold()
    expected = provider(name)
    if expected:
      require(dict(item, owner=expected) in rows,
              'Native compute library omitted from the provider report')
  if isOcr:
    result = report['result']
    require(isinstance(result.get('gpu'), str) and result['gpu'].strip()
            and result.get('convolution_backward') == 'PASS' and result.get('paddle2onnx') == '1.3.1'
            and result.get('onnx_runtime', {}).get('cpu') == 'PASS',
            'Incomplete Paddle GPU, conversion or ONNX CPU result')
    required = {'cublas64_12.dll', 'cudnn64_9.dll', 'cudart64_12.dll', 'libiomp5md.dll', 'libpaddle.pyd'}
    require(required <= seen, 'Missing OCR compute libraries')
    for prefix in ('paddle2onnx_cpp2py_export', 'onnxruntime_pybind11_state'):
      require(any(name.startswith(prefix) and name.endswith('.pyd') for name in seen),
              'Missing OCR native extension: ' + prefix)


def verifyReport(install, reportPath, *, case, expectedPid, snapshotId):
  root=Path(install).resolve();sid=hashValue(snapshotId,32)
  report=readFile(Path(reportPath));snapshot=readFile(root/'state/snapshots'/(sid+'.json'))
  require(snapshot['id']==sid and snapshot['protocol_version']==5,'Wrong P5 snapshot')
  slot=snapshot['core']['slot'];core=(root/'versions'/slot).resolve()
  require(core.parent==root/'versions' and fileHash(core/'core.json')==snapshot['core']['manifest_sha256'],
          'Actual installed Core differs from the selected snapshot')
  mounted=readFile(core/'core.json')
  expected={'core_sha256':snapshot['core']['manifest_sha256'],'modules':{
      k:v['content_sha256'] for k,v in snapshot['modules'].items()},'generation':int(digestJson(snapshot)[:15],16)}
  require(report.get('case')==case and report.get('status')=='PASS' and report.get('frozen') is True
          and type(expectedPid) is int and expectedPid>0 and report.get('pid')==expectedPid
          and report.get('python')==ABI['version'] and report.get('platform')=='win32'
          and mounted['python']==ABI and mounted['entrypoint']==ENTRY
          and matchesInstalledFile(report['executable'], core/ENTRY)
          and report.get('runtime_identity')==expected and report.get('network_attempts')==[]
          and isinstance(report.get('result'),dict) and bool(report['result']),
          'Not a successful offline result from the specified case/PID/Core/mounted snapshot')
  table=core/'core-files.json'
  require(fileHash(table)==snapshot['core']['inventory_sha256'],'Wrong diagnostic Core inventory')
  native='_internal/python312.dll';rows=readFile(table)['files']
  entry=next((r for r in rows if r['path']==ENTRY),None)
  require(entry and (core/ENTRY).stat().st_size==entry['size'] and fileHash(core/ENTRY)==entry['sha256'],
          'Installed diagnostic executable differs from the pinned Core inventory')
  pinned=next((r for r in rows if r['path']==native),None)
  dlls=[v for v in report['python_files'] if Path(v['path']).name.casefold()=='python312.dll']
  require(pinned and len(dlls)==1 and matchesInstalledFile(dlls[0]['path'], core/native)
          and dlls[0]['bytes']==pinned['size'] and dlls[0]['sha256']==pinned['sha256']==fileHash(core/native)
          and dlls[0] in report['native_files'],'No native DLL evidence matching this slot')
  if case == 'ocr' or 'compute_files' in report or 'compute_role' in report or WORKER in mounted.get('catalog', {}):
    verifyCompute(root, snapshot, report)
  if case=='dataloader-spawn':
    child=report['result']['steps']['worker'];callback=child['callback'];lease=callback['lease']
    require(child['status']==callback['status']=='PASS' and callback['runtime_identity']==expected
            and child['parent_observed']==callback['process'] and callback['process']['pid']!=expectedPid
            and all(lease.get(k) is True for k in ('shared','stream_open','fd_valid','win32_lock_state_present'))
            and lease['snapshot_id']==sid,'No matching real child observation or active P5 slot lease')
  return {'case':case,'status':'PASS','pid':expectedPid,'snapshot':sid,'core_build_id':mounted['core_build_id'],
          'source':mounted['source'],'report_sha256':fileHash(Path(reportPath))}


if __name__=='__main__':
  p=argparse.ArgumentParser(description=__doc__)
  p.add_argument('--install',type=Path,required=True);p.add_argument('--report',type=Path,required=True)
  p.add_argument('--case',required=True);p.add_argument('--pid',type=int,required=True)
  p.add_argument('--snapshot',required=True)
  a=p.parse_args()
  print(json.dumps(verifyReport(a.install,a.report,case=a.case,expectedPid=a.pid,snapshotId=a.snapshot)))
