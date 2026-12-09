"""Compare actual Core/Torch payload samples before selecting the P5 compressor."""

import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import time
import zipfile


def sample(paths: list[Path], window: int) -> tuple[bytes, list[dict]]:
  output = io.BytesIO()
  records = []
  for path in paths:
    length = path.stat().st_size
    offsets = [0] if length <= 3 * window else [0, (length - window) // 2, length - window]
    with path.open('rb') as stream:
      for offset in offsets:
        stream.seek(offset)
        data = stream.read(length if len(offsets) == 1 else window)
        output.write(data)
        records.append({'file': path.name, 'source_bytes': length, 'offset': offset,
                        'length': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
  return output.getvalue(), records


def peakWorkingSet() -> int:
  import ctypes
  from ctypes import wintypes as win
  class Counters(ctypes.Structure):
    _fields_ = [('cb', win.DWORD), ('faults', win.DWORD),
                ('peak', ctypes.c_size_t), ('working', ctypes.c_size_t),
                ('remaining', ctypes.c_size_t * 6)]
  counters = Counters()
  counters.cb = ctypes.sizeof(counters)
  current = ctypes.WinDLL('kernel32').GetCurrentProcess
  current.restype = win.HANDLE
  memory = ctypes.WinDLL('psapi').GetProcessMemoryInfo
  memory.argtypes = [win.HANDLE, ctypes.POINTER(Counters), win.DWORD]
  if not memory(current(), ctypes.byref(counters), counters.cb):
    raise OSError('Cannot measure process memory')
  return counters.peak


def measure(kind: str, data: bytes) -> dict:
  import zstandard
  initial = peakWorkingSet()
  before = time.perf_counter()
  if kind == 'zip/lzma':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from vision_train_modular_archive import ZipLzmaCompressor
    dictionary = min(256 * 1024**2, max(1024**2, 1 << (len(data) - 1).bit_length()))
    encoder = ZipLzmaCompressor(dictionary)
    compressed = encoder.compress(data) + encoder.flush()
  else:
    encoder = zstandard.ZstdCompressor(level=int(kind), threads=0, write_checksum=True,
                                       write_content_size=False, write_dict_id=False)
    compressed = encoder.compress(data)
  elapsed = time.perf_counter() - before
  high = peakWorkingSet()
  start = time.perf_counter()
  if kind == 'zip/lzma':
    decoded = zipfile.LZMADecompressor().decompress(compressed)
  else:
    decoded = zstandard.ZstdDecompressor().decompress(compressed, max_output_size=len(data))
  if decoded != data:
    raise RuntimeError('Compression benchmark did not round-trip')
  return {'kind': kind, 'input': len(data), 'compressed': len(compressed),
          'compression_s': round(elapsed, 4), 'decompression_s': round(time.perf_counter() - start, 4),
          'peak_working_set_bytes': high, 'peak_delta_bytes': max(0, high - initial)}


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--core', nargs='+', type=Path)
  parser.add_argument('--torch', nargs='+', type=Path)
  parser.add_argument('--output', type=Path)
  parser.add_argument('--window', type=int, default=2 * 1024**2)
  parser.add_argument('--algorithm')
  parser.add_argument('--sample', nargs='+', type=Path)
  args = parser.parse_args()
  if args.algorithm:
    print(json.dumps(measure(args.algorithm, sample(args.sample, args.window)[0])))
    return
  if not args.core or not args.torch or not args.output:
    parser.error('Provide real --core and --torch payload files and --output')
  result = {'scope': 'Representative byte windows of real payloads; not full candidate timing.',
            'window': args.window, 'samples': {}}
  for label, files in [('core', args.core), ('torch', args.torch)]:
    raw, records = sample(files, args.window)
    tests = []
    for level in ('zip/lzma', '3', '6', '10'):
      output = subprocess.check_output([sys.executable, __file__, '--algorithm', level,
                                        '--window', str(args.window), '--sample', *map(str, files)])
      tests.append(json.loads(output))
    result['samples'][label] = {'slices': records, 'input_sha256': hashlib.sha256(raw).hexdigest(),
                                'results': tests}
  args.output.parent.mkdir(parents=True, exist_ok=True)
  with args.output.open('x', encoding='utf-8') as stream:
    json.dump(result, stream, indent=2)
    stream.write('\n')


if __name__ == '__main__':
  main()
