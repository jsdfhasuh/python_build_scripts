"""Deterministic Protocol-5 archive material. Nothing here modifies an installed product."""

import hashlib
import json
import os
from pathlib import Path
import tarfile
import tempfile

from build_config import BuildConfigError
from build_config import validateFileName
from build_records import fileHash
from build_records import rejectLinks
from path_boundary import ioPath
from path_boundary import logicalPath


ZSTD_VERSION = '0.25.0'
ZSTD_WHEEL = 'zstandard-0.25.0-cp312-cp312-win_amd64.whl'
ZSTD_WHEEL_SHA256 = 'ffef5a74088f1e09947aecf91011136665152e0b4b359c42be3373897fb39b01'
SPLIT_THRESHOLD = 18 * 1024**3 // 10
PART_SIZE = 3 * 1024**3 // 2
BLOCK = 1024**2
DEFAULT_LEVEL = 6


def canonicalJson(value: object) -> bytes:
  # Byte-for-byte with the application's update_contract.canonical_json.
  return (json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                     separators=(',', ':')) + '\n').encode('utf-8')


def digestJson(value: object) -> str:
  return hashlib.sha256(canonicalJson(value)).hexdigest()


def regularFiles(root: Path) -> list[tuple[str, Path]]:
  """Return logical archive names paired with local paths for I/O only."""
  root = logicalPath(root)
  rejectLinks(root)
  files, folded = [], set()

  def scanError(error):
    raise error

  # Walk explicitly so a junction cannot silently add a second tree to the package.
  for directory, dirs, names in os.walk(ioPath(root), followlinks=False, onerror=scanError):
    base = logicalPath(directory)
    for name in [*dirs, *names]:
      item = Path(base, name)
      rejectLinks(item)
      validateFileName(name, 'P5 archive member')
      key = item.relative_to(root).as_posix().casefold()
      if key in folded:
        raise BuildConfigError('Case-insensitive name collision in P5 archive: ' + key)
      folded.add(key)
    for name in names:
      item = Path(base, name)
      diskPath = ioPath(item)
      if not diskPath.is_file():
        raise BuildConfigError('Only regular files can be distributed: ' + str(item))
      files.append((item.relative_to(root).as_posix(), diskPath))
  return sorted(files)


def fileRows(root: Path, *, exclude: tuple[str, ...] = ()) -> list[dict]:
  return [{'path': name, 'size': path.stat().st_size, 'sha256': fileHash(path)}
          for name, path in regularFiles(root) if name not in exclude]


class _VerifiedReader:
  def __init__(self, stream):
    self.stream = stream
    self.digest = hashlib.sha256()

  def read(self, size: int) -> bytes:
    block = self.stream.read(size)
    self.digest.update(block)
    return block


def packageMaterial(root: Path, directory: Path, name: str, *, files: list[dict],
                    level: int = DEFAULT_LEVEL, partSize: int = PART_SIZE,
                    splitThreshold: int = SPLIT_THRESHOLD) -> dict:
  """Make one normal zstd frame. Only the build host may stage the compressed stream."""
  import zstandard
  if zstandard.__version__ != ZSTD_VERSION:
    raise BuildConfigError('Use the pinned zstandard wheel: ' + ZSTD_VERSION)
  if (not name.endswith('.tar.zst') or Path(name).name != name or '\\' in name
      or not 0 < partSize <= splitThreshold or not files):
    raise BuildConfigError('Invalid archive name, volume limits or inventory')
  ordered = regularFiles(root)
  if [(p, f.stat().st_size) for p, f in ordered] != [(r['path'], r['size']) for r in files]:
    raise BuildConfigError('Material inputs differ from their frozen inventory')
  directory.mkdir(parents=True, exist_ok=True)
  with tempfile.TemporaryDirectory(prefix='.p5-material-', dir=directory) as temporary:
    work = Path(temporary)
    spool = work / name
    compressor = zstandard.ZstdCompressor(level=level, threads=0, write_checksum=True,
                                          write_content_size=False, write_dict_id=False)
    with spool.open('xb') as disk:
      with compressor.stream_writer(disk, closefd=False) as writer:
        with tarfile.open(fileobj=writer, mode='w|', format=tarfile.PAX_FORMAT,
                          bufsize=BLOCK) as tar:
          for (relative, path), row in zip(ordered, files, strict=True):
            member = tarfile.TarInfo(relative)
            member.uid = member.gid = member.mtime = 0
            member.uname = member.gname = ''
            member.mode, member.size = 0o644, row['size']
            with path.open('rb') as stream:
              reader = _VerifiedReader(stream)
              tar.addfile(member, reader)
              if reader.digest.hexdigest() != row['sha256'] or stream.read(1):
                raise BuildConfigError('Payload changed during packaging: ' + relative)
      disk.flush()
      os.fsync(disk.fileno())
    total = spool.stat().st_size
    digest = fileHash(spool)
    parts = []
    if total <= splitThreshold:
      parts.append((spool, total, digest))
    else:
      with spool.open('rb') as source:
        for i in range((total + partSize - 1) // partSize):
          path = work / (name + '.part' + str(i + 1).zfill(3))
          need, partHash = min(partSize, total - i * partSize), hashlib.sha256()
          with path.open('xb') as output:
            left = need
            while left:
              data = source.read(min(left, BLOCK))
              if not data:
                raise BuildConfigError('Compressed input changed while sharding')
              output.write(data)
              partHash.update(data)
              left -= len(data)
          parts.append((path, need, partHash.hexdigest()))
        if source.read(1):
          raise BuildConfigError('Compressed input changed while sharding')
    descriptor = {'format': 'tar.zst', 'size': total, 'sha256': digest,
                  'file_count': len(files), 'expanded_size': sum(row['size'] for row in files),
                  'parts': []}
    for path, length, partHash in parts:
      target = directory / path.name
      if target.exists():
        if target.stat().st_size != length or fileHash(target) != partHash:
          raise BuildConfigError('A different material already uses this name: ' + target.name)
      else:
        path.rename(target)
      descriptor['parts'].append({'name': target.name, 'size': length, 'sha256': partHash,
                                  'source': {'kind': 'offline', 'path': target.name}})
    return descriptor
