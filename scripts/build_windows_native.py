"""Compile small stock Win32 entry points, independently of a PyInstaller bootloader."""

import os
from pathlib import Path
import shutil
import struct
import subprocess

from build_config import BuildConfigError


def buildNativeExecutable(output: Path, source: Path, executable: str, label: str,
                          libraries: tuple[str, ...], *,
                          compileOptions: tuple[str, ...] = (),
                          icon: Path | None = None) -> tuple[Path, Path]:
  vswhere = Path(os.environ['ProgramFiles(x86)']) / 'Microsoft Visual Studio/Installer/vswhere.exe'
  setup = subprocess.check_output([
    str(vswhere), '-latest', '-products', '*', '-requires', 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
    '-find', r'VC\Auxiliary\Build\vcvars64.bat', '-utf8',
  ], encoding='utf-8').strip()
  if not setup or not Path(setup).is_file():
    raise BuildConfigError('The x64 MSVC developer environment is unavailable')
  options = ''.join(' ' + option for option in compileOptions)
  resources = ''
  if icon is not None:
    # Fixed relative names keep the branding path out of the RC and batch syntax.
    shutil.copyfile(icon, output / 'app-icon.ico')
    (output / 'app-icon.rc').write_text('1 ICON "app-icon.ico"\n', encoding='ascii')
    resources = ('rc.exe /nologo /fo app-icon.res app-icon.rc\n'
                 'if errorlevel 1 exit /b %errorlevel%\n')
    libraries = (*libraries, 'app-icon.res')
  script = output / f'build-{label}.cmd'
  script.write_text(
    '@echo off\n'
    f'call "{setup}"\n'
    'if errorlevel 1 exit /b %errorlevel%\n'
    f'{resources}'
    f'cl.exe /nologo /std:c17 /O2 /W4 /WX /MT /DUNICODE /D_UNICODE{options} "{source}" '
    f'/Fe:{executable} /link /SUBSYSTEM:WINDOWS /Brepro {" ".join(libraries)}\n'
    'exit /b %errorlevel%\n', encoding='utf-8')
  log = output / f'{label}-build.log'
  with log.open('xb') as stream:
    subprocess.run(['cmd.exe', '/d', '/c', script.name], cwd=output, stdout=stream,
                   stderr=subprocess.STDOUT, check=True, timeout=180)
  return output / executable, log


def verifyIconData(executable: bytes, icon: bytes, name: str) -> None:
  """Check the Windows icon group and its referenced frames against the validated ICO."""
  import pefile

  frames, groups = {}, []
  try:
    with pefile.PE(data=executable, fast_load=True) as image:
      image.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
      directory = getattr(image, 'DIRECTORY_ENTRY_RESOURCE', None)
      if not directory:
        raise BuildConfigError(f'{name} has no Windows icon resources')
      for kind in directory.entries:
        if kind.id not in (3, 14):  # RT_ICON and RT_GROUP_ICON
          continue
        for entry in kind.directory.entries:
          for language in entry.directory.entries:
            resource = language.data.struct
            data = image.get_data(resource.OffsetToData, resource.Size)
            if kind.id == 3:
              frames[entry.id] = data
            else:
              groups.append(data)
  except pefile.PEFormatError as exc:
    raise BuildConfigError(f'Cannot read Windows icon resources in {name}: {exc}') from exc

  count = struct.unpack_from('<H', icon, 4)[0]
  if len(groups) != 1 or groups[0][:6] != icon[:6] or len(groups[0]) != 6 + 14 * count:
    raise BuildConfigError(f'{name} has a missing or incorrect Windows icon group')
  group = groups[0]
  for index in range(count):
    # In a group entry a 16-bit resource ID replaces the ICO's 32-bit file offset.
    src, dst = 6 + 16 * index, 6 + 14 * index
    size, offset = struct.unpack_from('<II', icon, src + 8)
    length, frameId = struct.unpack_from('<IH', group, dst + 8)
    if (group[dst:dst+2] != icon[src:src+2] or length != size
        or frames.get(frameId) != icon[offset:offset+size]):
      raise BuildConfigError(f'{name} icon frame {index} does not match the supplied ICO')
