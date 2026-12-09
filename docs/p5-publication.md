# VisionWorkshop P5：候选预检和正式发行

**本地预检不访问 GitHub，也不创建草稿。** 构建候选、下载器 ZIP 以及既有发行的公开清单都是明确的输入。未授权正式发行时，在预检处停止。主仓和构建仓的提交分别来自候选记录；模块专发保留原 Core 的双摘要、构建 ID 和原来源。

1. 在候选记录中指明的**干净构建仓提交**下，使用原构建环境。候选目录应包含完整 `layout/VisionWorkshop`、原冻结材料 `media` 与 `reports`。不要修改候选原件或把日志、凭据、CI 私有证据作为公开资产。候选正式清单必须带所展示的 `release_notes`、入口和 ABI。
2. 由该构建仓的固定源打包自带 Windows PowerShell 下载器；不会发往服务器：

   ```powershell
   python -c "from pathlib import Path; from scripts.prepare_visionworkshop_modular_release import package_downloader as p; p(Path('VisionWorkshop-Downloader.zip'))"
   ```

3. 在专用向导的 `p5-release` 模式或 `scripts/publish_visionworkshop.py p5-release` 执行本地预检。以下路径与标签是示例，并非已发布的版本：

   ```powershell
   python scripts/release_wizard_emo_vision_train.py p5-release --candidate D:\candidates\B --tag v1.1.0-preview.1-r1 --downloader .\VisionWorkshop-Downloader.zip --write-pin D:\review\p5-inputs.json
   ```

   若有兼容历史分片，在预检和后续正式命令都传相同的 `--history D:\review\historical-release-manifest.json`（可多次）。只有固定仓库的公开 release ID、标签、asset ID、文件名、大小和 SHA-256 全部符合时才免传；原片已不存在时用已验证的本地原件补传。若同一 ID 的内容变了，停止而不是掩盖变化。离线原件始终完整保留。

4. **仅在发布人已审核 pin 与候选，并获得本次公开授权后**，使用相同参数，把 `--write-pin <文件>` 改为 `--publish --approved-pin <已审核文件> --output <新的隔离输出目录>`。需要能向官方发布仓写入的既有 `gh` 登录。程序只向一个新草稿写入：实际分片 → 使用真实 ID 的重封根包及必要引导脚本，连同独立下载器 → 外部发行/离线清单和校验和。公开前复核完整资产、历史引用、大小、内容和同键竞争；仅公开该草稿一次，再用匿名公开入口核对清单。不会删除或覆盖任何现有 Release/asset。
5. 任一步异常即停止，不自动续发。报错中的阶段与 release ID 指明应人工核实什么；“公开结果未确认”不是“仍为草稿”。已公开只允许读取核对，不得重发。若确认为失败草稿，由发布人单独处理后，才可从完整预检输入重新执行。

Windows 10/11 下载器使用方法见[独立下载器说明](../scripts/visionworkshop-downloader/README.md)。受控仓库/PowerShell 测试不是公开发行、用户公网网络或无 Python 空机的验收。现有专项 CI 只做测试；本功能不增加自动生产发布触发。
