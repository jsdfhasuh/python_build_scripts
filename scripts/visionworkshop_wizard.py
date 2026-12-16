"""VisionWorkshop P5: build locally, verify offline, or prepare a publication pin."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_config import BuildConfigError
from console_utils import configureConsole


def prompt(label, default=None):
  suffix = f' [{default}]' if default else ''
  while True:
    value = input(f'{label}{suffix}: ').strip().strip('"')
    if value or default is not None:
      return value or default
    print('请填写必要参数，Ctrl+C 取消。')


def collectBuild():
  args = ['build-sbs']
  for field, label in (
      ('source-root', 'training_platform 源码目录'),
      ('expect-app-sha', '产品提交（完整 SHA）'),
      ('expect-packager-sha', '打包仓提交（完整 SHA）'),
      ('build-python', '构建环境 python.exe'),
      ('runtime-python', '依赖环境 python.exe'),
      ('assets-root', '已备资源目录'),
      ('crt-root', '已备 CRT 目录'),
      ('zstandard-wheel', '已锁定的 zstandard wheel'),
      ('torch-install-report', 'Torch 安装报告'),
      ('install-report', '依赖安装报告'),
      ('core-version', 'Core 版本（不含 v）'),
      ('release-notes', 'UTF-8 发行说明文件'),
      ('output', '新输出目录')):
    args += ['--' + field, prompt(label)]
  args += ['--release-revision', prompt('修订号', '1'),
           '--channel', prompt('渠道 preview / stable', 'preview')]
  for field, label in (('install-report', '其他依赖安装报告'), ('previous-media', '历史 P5 清单'),
                       ('install-module', '预装模块 ID')):
    while value := prompt(label + '（可重复，回车结束）', ''):
      args += ['--' + field, value]
  return args


def choose():
  print('VisionWorkshop · P5 模块化交付（本地，不上传）')
  print('1 本地构建   2 校验候选   3 生成发行预检文件   4 正式发布说明   0 退出')
  choice = prompt('请选择', '1')
  if choice == '1':
    return collectBuild()
  if choice == '2':
    return ['validate', '--candidate', prompt('候选根目录')]
  if choice == '3':
    args = ['p5-release', '--candidate', prompt('候选根目录'), '--tag', prompt('完整 P5 标签'),
            '--downloader', prompt('P5 下载器 ZIP'), '--write-pin', prompt('新预检文件路径')]
    while history := prompt('历史清单（可重复，回车结束）', ''):
      args += ['--history', history]
    return args
  if choice == '4':
    print('正式 Stable：visionworkshop-p5-stable.yml → stage → 审查封存回执 → publish-reviewed。')
    print('详见 docs/p5-publication.md；本地校验不上传，也不代表通过正式发布审核。')
  elif choice != '0':
    raise ValueError('无效选项')
  return []


def main(argv=None):
  configureConsole()
  raw = list(sys.argv[1:] if argv is None else argv)
  try:
    args = raw or choose()
    if not args:
      return 0
    if args[0] == 'p5-release':
      if args[1:] in (['-h'], ['--help']):
        print('p5-release --candidate DIR --tag TAG --downloader ZIP [--history FILE] --write-pin FILE')
        return 0
      # The shared parser makes --write-pin mutually exclusive with every remote action.
      if not any(arg.partition('=')[0] == '--write-pin' for arg in args[1:]):
        raise ValueError('本地向导只接受 --write-pin 预检；正式发布请使用独立 P5 工作流。')
      from vision_train_sbs_publish import main as publish
      return publish(args[1:])
    if args[0] in ('build-sbs', 'revise-module', 'prepare', 'crt', 'assets'):
      from vision_train_modular_build import main as build
      return build(args)
    parser = argparse.ArgumentParser(description=__doc__, epilog='P5: build-sbs | revise-module | validate | p5-release')
    parser.add_argument('operation', choices=['validate'])
    parser.add_argument('--candidate', required=True, type=Path)
    options = parser.parse_args(args)
    from vision_train_sbs_delivery import validateCandidate
    doc = validateCandidate(options.candidate)
    print(json.dumps({'protocol': 5, 'status': 'VERIFIED_LOCAL', 'published': False,
                      'channel': doc['channel'], 'core_version': doc['core_version'],
                      'release_revision': doc['release_revision'], 'modules': len(doc['modules'])}))
    return 0
  except (EOFError, KeyboardInterrupt):
    print('已取消。')
    return 1
  except (BuildConfigError, OSError, ValueError, RuntimeError) as exc:
    print(f'P5 操作失败：{exc}', file=sys.stderr)
    return 1


if __name__ == '__main__':
  raise SystemExit(main())
