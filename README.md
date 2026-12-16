# PyInstaller Build Helper

本仓库维护 Python 项目的 Windows 打包脚本、目标配置和 GitHub Actions，不包含被打包
应用本身的源码。VisionWorkshop 与其他产品使用独立的构建入口。

## VisionWorkshop：P5 模块化交付

在本仓运行 **python scripts/release_wizard_emo_vision_train.py**。直接回车只进入本地构建参数收集，不上传。
可选择校验既有候选、生成离线预检文件、查看正式发布要求或退出。

1. [本地构建、组件修订与验收](docs/p5-build.md)：build-sbs / revise-module → validate → 在隔离目录安装测试。
2. [发行预检与授权发布](docs/p5-publication.md)：p5-release --write-pin。正式 Stable 只走 visionworkshop-p5-stable.yml 的 stage → 审核 → publish-reviewed。
3. [下载器与离线安装](scripts/visionworkshop-downloader/README.md)：旧安装备份项目后迁至新目录。P5 按需更新组件，保留维修与回退。

旧版全量 ZIP、P4 Core/模块 ZIP 和对应工作流不再用于日常交付。单个旧包超限不阻断 P5；
P5 每个真实资产的上限、摘要、分片、历史来源、快照及审核校验仍然生效。不得删改历史发行物。

## 其他产品与兼容测试

其他产品使用自己的明确配置和专用入口。Emo Master 的安装包和 Runtime 校验流程不变，见
[配置字段](README-legacy.md)与[发布操作手册](docs/release-runbook.md)。
通用发布命令可能写入远端，不要作为本地构建使用。历史小型夹具只做兼容回归，不发布产品。

## 测试

```powershell
# 测试环境；不修改目标项目 requirements。
python -m pip install Pillow PyYAML zstandard==0.25.0
python -m unittest discover -s tests -v
```

Windows 小项目实包验收另需 PyInstaller 和 pefile，运行
`python scripts/verify_windows_portable.py`。测试工作流在独立环境准备这些工具。
小项目通过不代表真实 VisionWorkshop 的 Qt/GPU/硬件或跨名称更新已经通过；正式产品验收
单独记录，不以 dry-run、模拟编译或代码提交代替。

分支整合、恢复用提交和验证范围见 [2026-10-04 安全整合记录](docs/evidence/branch-integration-20261004.md)。
