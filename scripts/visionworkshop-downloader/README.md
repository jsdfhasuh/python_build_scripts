# VisionWorkshop 离线包下载器

适用于 Windows 10/11、Windows PowerShell 5.1 或更新版本。无需安装训练平台、Python 或第三方下载器。

## P5：新版独立安装

选择已公开的 P5 标签（如 `v1.1.0-preview.1-r2`，仅为格式示例），或传 `-Tag <标签> -Destination D:\VW-Packages -Yes`。工具先核对该标签对应的发行身份、兼容性、两仓提交和外部清单，再按真实的 GitHub Release/asset ID 获取根包、所有必需分片、离线描述与校验。属于旧发行的未变分片可以从旧目录复用；如需下载，会从原资产 ID 取，不假定资产都在当前标签内。

`-PlanOnly` 只准备受校验的元数据并显示需联网的文件与字节上限，不取载荷。完整运行会核对每片 SHA-256 与多片的有序整包 SHA-256。复制整个版本目录到离线 Windows，**解压根 ZIP 到一个新目录**，不要覆盖旧版本或用户项目；若根 ZIP 分卷，用随包的 `VisionWorkshop-Setup.ps1` 按其说明组装。双击新目录根下的 `VisionWorkshop.exe`，再用组件中心从离线目录安装所需能力。工具不安装 Python，不直接解包模型，不改变正在运行的客户端。

## 从旧版迁移

仅列出含修订号的 P5 正式版和预览版，不再以旧完整包或 P4 索引作为安装入口。旧版先备份项目，保留旧目录，另装 P5 并用项目副本验证；不要在原目录覆盖安装。

双击 download.cmd，或在 PowerShell 中运行：

    .\download.ps1 -Tag v1.1.3-r1 -Destination D:\VW-Packages -PlanOnly

去掉 -PlanOnly 后才会下载载荷。已核验的相同分片可复用；同一目录重试时，有 curl.exe 可尝试按摘要续传未完成分片，不支持续传时重新获取该片。不能只复制最新标签下的新增文件。
