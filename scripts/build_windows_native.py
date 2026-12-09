"""Compile small stock Win32 entry points, independently of a PyInstaller bootloader."""

import os
from pathlib import Path
import subprocess

from build_config import BuildConfigError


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
