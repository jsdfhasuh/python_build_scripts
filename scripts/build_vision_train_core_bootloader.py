"""Build the guarded Windows bootloader from the pinned PyInstaller source archive."""

import argparse
import json
import hashlib
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from build_config import BuildConfigError
from build_records import fileHash
from build_records import rejectLinks


VERSION = '6.18.0'
SOURCE_SHA256 = 'cdc507542783511cad4856fce582fdc37e9f29665ca596889c663c83ec8c6ec9'
MAIN_SHA256 = '261f79aeb9dc82d8c4a7386727628e00181570fc029b407e7fc3849ae32d053f'
PREVIEW_1042_BOOTLOADER_SHA256 = '57b2568c3743d8dc17d60db786acbcf13fa24f3f64863c5cc6b39e943aafe893'
ADMISSION_CONTRACT = ('pyinstaller', 'upstream_archive_sha256', 'upstream_main_sha256',
                      'patched_main_sha256', 'guard_source_sha256', 'upgrade_launcher_source_sha256',
                      'upgrade_launcher_sha256')


def selectOriginalAdmission(baseline: Path, binary: Path, receipt: dict) -> None:
  original = baseline / 'source-admission-runw.exe'
  proof = baseline / 'source-admission-toolchain.json'
  rejectLinks(original)
  rejectLinks(proof)
  old = json.loads(proof.read_text(encoding='utf-8'))
  originPath = baseline / 'release-source.json'
  if originPath.exists():
    from vision_train_modular_reuse import readJson
    origin = readJson(originPath)
    indexPath = baseline / 'source-module-index.json'
    index, core = readJson(indexPath), readJson(baseline / 'source-build-summary.json')['core']
    encoded = (json.dumps(core, sort_keys=True, separators=(',', ':'), allow_nan=False) + '\n').encode()
    expected = core['admission_bootloader_sha256']
    if (origin.get('repository') != 'jsdfhasuh/emo-vision-train-release'
        or fileHash(indexPath) != origin.get('index_sha256')
        or hashlib.sha256(encoded).hexdigest() != index['core']['manifest_sha256']
        or not re.fullmatch('[a-f0-9]{64}', expected)
        or core['core_update_launcher_sha256'] != old.get('upgrade_launcher_sha256')):
      raise BuildConfigError('Release admission proof differs from indexed Core')
    provenance = {'admission_reused_from_release': {k: origin[k] for k in ('release_id','tag','index_sha256')}}
  else:
    # Explicit historical artifact mode only; this fixed legacy pin never selects a current release.
    expected = PREVIEW_1042_BOOTLOADER_SHA256
    provenance = {'admission_reused_from_run': 46133440850}
  if (old.get('bootloader_sha256') != expected
      or fileHash(original) != expected
      or any(key not in old or old[key] != receipt[key] for key in ADMISSION_CONTRACT)):
    raise BuildConfigError('Original Preview admission binary or guarded source contract differs')
  rebuilt = receipt['bootloader_sha256']
  shutil.copyfile(original, binary)
  if fileHash(binary) != expected:
    raise BuildConfigError('Selected Preview admission binary differs after copy')
  receipt.update(bootloader_sha256=expected,
                 fresh_bootloader_sha256=rebuilt, **provenance)


def buildNativeExecutable(output: Path, source: Path, executable: str, label: str,
                          libraries: tuple[str, ...], *,
                          compileOptions: tuple[str, ...] = ()) -> tuple[Path, Path]:
  vswhere = Path(os.environ['ProgramFiles(x86)']) / 'Microsoft Visual Studio/Installer/vswhere.exe'
  setup = subprocess.check_output([
    str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
    '-find', r'VC\Auxiliary\Build\vcvars64.bat', '-utf8',
  ], encoding='utf-8').strip()
  if not setup or not Path(setup).is_file():
    raise BuildConfigError('The x64 MSVC developer environment is unavailable')
  options = ''.join(' ' + option for option in compileOptions)
  script = output / f'build-{label}.cmd'
  script.write_text(
    '@echo off\n'
    f'call "{setup}"\n'
    'if errorlevel 1 exit /b %errorlevel%\n'
    f'cl.exe /nologo /std:c17 /O2 /W4 /WX /MT /DUNICODE /D_UNICODE{options} "{source}" '
    f'/Fe:{executable} /link /SUBSYSTEM:WINDOWS /Brepro {" ".join(libraries)}\n'
    'exit /b %errorlevel%\n', encoding='utf-8')
  log = output / f'{label}-build.log'
  with log.open('xb') as stream:
    subprocess.run(['cmd.exe', '/d', '/c', script.name], cwd=output, stdout=stream,
                   stderr=subprocess.STDOUT, check=True, timeout=180)
  return output / executable, log


def buildLauncher(output: Path) -> dict:
  source = Path(__file__).resolve().parent / 'native/core-upgrade-launcher.c'
  launcher, log = buildNativeExecutable(output, source, 'VisionWorkshopLauncher.exe',
                                        'upgrade-launcher', ('shell32.lib', 'bcrypt.lib'))
  return {'upgrade_launcher': str(launcher), 'upgrade_launcher_sha256': fileHash(launcher),
          'upgrade_launcher_source_sha256': fileHash(source), 'upgrade_launcher_log_sha256': fileHash(log)}


def build(sourceArchive: Path, output: Path, baseline: Path | None = None) -> dict:
  if sys.platform != 'win32' or sys.version_info[:3] != (3, 12, 10):
    raise BuildConfigError('Build the guarded bootloader with Windows CPython 3.12.10')
  rejectLinks(sourceArchive)
  rejectLinks(output)
  if fileHash(sourceArchive) != SOURCE_SHA256:
    raise BuildConfigError('PyInstaller source archive does not match the reviewed SHA-256')
  output.mkdir()
  with tarfile.open(sourceArchive, mode='r:gz') as archive:
    archive.extractall(output, filter='data')
  if fileHash(sourceArchive) != SOURCE_SHA256:
    raise BuildConfigError('PyInstaller source archive changed during extraction')
  source = output / ('pyinstaller-' + VERSION)
  bootloader = source / 'bootloader'
  main = bootloader / 'src/main.c'
  if fileHash(main) != MAIN_SHA256:
    raise BuildConfigError('Pinned PyInstaller Windows entrypoint differs')
  body = main.read_bytes()
  include = b'#if defined(WINDOWED)\n\n/* Entry point'
  entry = b'    return pyi_main(global_pyi_ctx);\n}\n\n#else /* defined(WINDOWED) */'
  if body.count(include) != 1 or body.count(entry) != 1:
    raise BuildConfigError('Cannot identify the exact Windows windowed entrypoint')
  body = body.replace(include, b'#if defined(WINDOWED)\n\n#include "core-admission.h"\n\n/* Entry point')
  body = body.replace(entry, entry.replace(b'pyi_main(', b'core_admitted_main('))
  header = Path(__file__).resolve().parent / 'native/core-admission.h'
  shutil.copyfile(header, bootloader / 'src/core-admission.h')
  main.write_bytes(body)
  command = [sys.executable, 'waf', 'all', '--target-arch=64bit']
  log = output / 'waf-build.log'
  with log.open('xb') as stream:
    subprocess.run(command, cwd=bootloader, stdout=stream, stderr=subprocess.STDOUT, check=True, timeout=600)
  compiled = bootloader / 'build/releasew/runw.exe'
  installed = source / 'PyInstaller/bootloader/Windows-64bit-intel/runw.exe'
  if fileHash(compiled) != fileHash(installed):
    raise BuildConfigError('Installed guarded bootloader differs from the compiled Windows PE')
  binary = output / 'runw.exe'
  shutil.copyfile(installed, binary)
  receipt = {'pyinstaller': VERSION, 'upstream_archive_sha256': SOURCE_SHA256,
             'upstream_main_sha256': MAIN_SHA256, 'patched_main_sha256': fileHash(main),
             'guard_source_sha256': fileHash(header), 'waf_build_log_sha256': fileHash(log),
             'bootloader_sha256': fileHash(binary), 'bootloader': str(binary)}
  receipt.update(buildLauncher(output))
  if baseline is not None:
    selectOriginalAdmission(baseline, binary, receipt)
  (output / 'bootloader-build.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
  return receipt


def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--source-archive', type=Path, required=True)
  parser.add_argument('--output', type=Path, required=True)
  parser.add_argument('--baseline-admission-root', type=Path)
  args = parser.parse_args()
  print(json.dumps(build(args.source_archive.absolute(), args.output.absolute(), args.baseline_admission_root)),
        flush=True)


if __name__ == '__main__':
  main()
