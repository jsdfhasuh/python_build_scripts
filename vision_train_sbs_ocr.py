"""Opt-in PaddleOCR additions to the existing Windows P5 product profile."""

from pathlib import Path

from build_config import BuildConfigError
from vision_train_sbs_archive import digestJson
from vision_train_sbs_archive import fileRows


TRAINING = 'resource.ocr-training'
INFERENCE = 'resource.ocr-inference'
RESOURCE_PATHS = {TRAINING: 'static/ocr', INFERENCE: 'static/models/ocr'}
WORKER = 'feature.paddleocr'
PADDLE = 'runtime.paddle'
# Include dependencies used by the reviewed PaddleOCR sources and the converter,
# even when the converter wheel does not declare them in its METADATA.
SOURCE_REQUIREMENTS = ['paddlepaddle-gpu', 'onnx', 'onnxruntime-gpu', 'pyclipper',
                       'scikit-image', 'shapely']


def extendProfile(base: dict, additions: dict) -> dict:
  """Do not install a second copy of any shared provider."""
  # Both Torch vision and Paddle need safetensors. Neither can load the other
  # framework's private CUDA or OpenMP paths in the same process.
  base['seeds']['runtime.vision'].remove('safetensors')
  base['seeds']['core'].append('safetensors')
  for owner, packages in additions['seeds'].items():
    base['seeds'].setdefault(owner, []).extend(packages)
  for key in ('extra_pins', 'extra_archives', 'labels', 'resources'):
    if base[key].keys() & additions[key].keys():
      raise BuildConfigError('OCR extension conflicts with the base profile: ' + key)
    base[key].update(additions[key])
  return base


def verifyDirectory(root: Path, declaration: dict) -> None:
  if not root.is_dir() or digestJson(fileRows(root)) != declaration['inventory_sha256']:
    raise BuildConfigError('Missing or changed OCR material, including code or licenses: '
                           + str(root))


def bindCatalog(catalog: dict, ownership: dict) -> None:
  """Keep the inference-only combination independent of the training framework."""
  owners = ownership['distribution_owners']
  if (owners.get('safetensors') != 'core' or owners.get('paddlepaddle-gpu') != PADDLE
      or owners.get('paddle2onnx') != WORKER or owners.get('pyclipper') != 'runtime.ort'
      or any(owner != PADDLE for name, owner in owners.items() if name.startswith('nvidia-'))):
    raise BuildConfigError('Incorrect OCR runtime ownership')
  catalog[INFERENCE]['requires'] = ['runtime.ort']
  catalog[WORKER]['requires'] = sorted(set(catalog[WORKER]['requires']) |
                                       {PADDLE, 'runtime.ort', 'runtime.science', TRAINING})
  for name, row in catalog.items():
    if name not in (WORKER, PADDLE) and set(row['requires']) & {WORKER, PADDLE}:
      raise BuildConfigError('Non-OCR module depends on a private Paddle runtime: ' + name)
  pending = [WORKER]
  seen = set()
  while pending:
    name = pending.pop()
    if name in seen:
      continue
    if name == 'runtime.torch':
      raise BuildConfigError('OCR worker cannot mount Torch')
    seen.add(name)
    pending.extend(catalog[name]['requires'])


NATIVE_FILES = {
  PADDLE: (
    'paddle/base/libpaddle.pyd', 'paddle/libs/libiomp5md.dll', 'paddle/libs/phi.dll',
    'nvidia/cublas/bin/cublas64_12.dll', 'nvidia/cuda_runtime/bin/cudart64_12.dll',
    'nvidia/cudnn/bin/cudnn64_9.dll', 'nvidia/cufft/bin/cufft64_11.dll',
    'nvidia/curand/bin/curand64_10.dll', 'nvidia/cusolver/bin/cusolver64_11.dll',
    'nvidia/cusparse/bin/cusparse64_12.dll', 'nvidia/nvjitlink/bin/nvJitLink_120_0.dll',
  ),
  WORKER: ('paddle2onnx/paddle2onnx_cpp2py_export.cp312-win_amd64.pyd',),
}


def verifyNative(inventory: dict) -> None:
  """The two CUDA stacks may share basenames only behind the process boundary."""
  files = inventory['files']
  for owner, paths in NATIVE_FILES.items():
    for path in paths:
      if files.get(path, {}).get('owner') != owner:
        raise BuildConfigError('Missing or misplaced OCR native dependency: ' + path)
  private = {Path(path).name.casefold() for path in files
             if path.startswith(('paddle/', 'nvidia/')) and path.lower().endswith('.dll')}
  for path, record in files.items():
    if (Path(path).name.casefold() in private
        and record['owner'] not in (PADDLE, 'runtime.torch')):
      raise BuildConfigError('Shared DLL conflicts with private Paddle runtime: ' + path)


def entryFiles(logical: str) -> list[str]:
  if logical == RESOURCE_PATHS[INFERENCE]:
    return ['PP-OCRv6_small_det.onnx', 'PP-OCRv6_small_rec.onnx']
  if logical == RESOURCE_PATHS[TRAINING]:
    paths = ['PaddleOCR/tools/train.py', 'PaddleOCR/tools/export_model.py',
             'PaddleOCR/ppocr/utils/dict/ppocrv5_dict.txt', 'cloud/ocr_resources.json',
             'cloud/PaddleOCR/tools/train.py', 'cloud/PaddleOCR/ppocr/utils/dict/ppocrv5_dict.txt']
    for role in ('det', 'rec'):
      for tier in ('mobile', 'server'):
        name = f'PP-OCRv5_{tier}_{role}'
        paths.extend([f'PaddleOCR/configs/{role}/PP-OCRv5/{name}.yml',
                      f'weights/{name}_pretrained.pdparams'])
    paths.extend(['v6/manifest.json', 'v6/PaddleOCR/LICENSE', 'v6/PaddleOCR/tools/train.py',
                  'v6/PaddleOCR/tools/export_model.py', 'v6/cloud/ocr_resources.json',
                  'v6/cloud/PaddleOCR/tools/train.py', 'v6/cloud/PaddleOCR/LICENSE'])
    for prefix in ('v6/', 'v6/cloud/'):
      for dictionary in ('ppocrv6_dict.txt', 'ppocrv6_tiny_dict.txt'):
        paths.append(f'{prefix}PaddleOCR/ppocr/utils/dict/{dictionary}')
    for role in ('det', 'rec'):
      for tier in ('tiny', 'small', 'medium'):
        name = f'PP-OCRv6_{tier}_{role}'
        paths.extend([f'v6/PaddleOCR/configs/{role}/PP-OCRv6/{name}.yml',
                      f'v6/weights/{name}_pretrained.pdparams'])
    return paths
  return []
