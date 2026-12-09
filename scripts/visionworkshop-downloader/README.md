# VisionWorkshop 离线包下载器

适用于 Windows 10/11、Windows PowerShell 5.1 或更新版本。无需安装训练平台、Python 或第三方下载器。

## P5：新版独立安装

选择已公开的 P5 标签（如 `v1.1.0-preview.1-r2`，仅为格式示例），或传 `-Tag <标签> -Destination D:\VW-Packages -Yes`。工具先核对该标签对应的发行身份、兼容性、两仓提交和外部清单，再按真实的 GitHub Release/asset ID 获取根包、所有必需分片、离线描述与校验。属于旧发行的未变分片可以从旧目录复用；如需下载，会从原资产 ID 取，不假定资产都在当前标签内。

`-PlanOnly` 只准备受校验的元数据并显示需联网的文件与字节上限，不取载荷。完整运行会核对每片 SHA-256 与多片的有序整包 SHA-256。复制整个版本目录到离线 Windows，**解压根 ZIP 到一个新目录**，不要覆盖旧版本或用户项目；若根 ZIP 分卷，用随包的 `VisionWorkshop-Setup.ps1` 按其说明组装。双击新目录根下的 `VisionWorkshop.exe`，再用组件中心从离线目录安装所需能力。工具不安装 Python，不直接解包模型，不改变正在运行的客户端。

## P4：旧版模块介质

1. 解压下载器，双击 `download.cmd`。
2. 选择需要的公开模块版（如 v1.0.43-preview.1），输入保存目录或回车使用默认位置。
3. 核对下载计划，回车确认。工具自动下载 Core、所有索引模块及安装所需的小文件。
4. 下载完成后，将对应版本的整个目录复制到离线电脑，按其中的 INSTALL.md 安装。

同一保存根目录保留历史版本，切换到新版本时检查同名文件的真实大小和 SHA-256；一致才复制复用。不会删除旧版本，也不会自动安装或更新已安装的训练平台。首次完整包约 2.79 GB（以索引为准）；相同模块会占用新版本目录的磁盘空间，但不再次联网下载。

下载中断后再次执行即可。Windows 自带 curl.exe 时尝试续传同一哈希绑定的 .part 文件；不支持 Range 时仅重新下载该文件。较旧 Windows 缺少 curl.exe 时使用 PowerShell 下载，已完成的包仍可复用，但未完成单文件重新下载。

也可在 PowerShell 中指定版本及目录：
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\download.ps1 -Tag v1.0.43-preview.1 -Destination D:\VisionWorkshop-Packages -Yes
```
将 Tag 改为 v1.0.44-preview.1 并保持相同 Destination，即可复用旧版下载文件。`-PlanOnly` 只读取并校验发布元数据、扫描本地文件、显示计划，不下载 Core/模块 ZIP；`-Yes` 允许非交互执行。无 Tag 时列出公开模块版，不使用旧协议 releases/latest。

工具按 GitHub Release SHA-256、SHA256SUMS.txt、module-index.json 核对实际选取的安装资产。SHA256SUMS.txt 还列有完整发布的 CI 证据等资产；下载器不下载那些非安装文件，因此不要把缺少证据包误判为离线包缺失。软件导入时仍使用既有模块兼容性和完整性检查。

这个下载器用于准备离线安装介质，与程序内在线自动更新是两个独立流程。验收 1.0.43 到 1.0.44 的真实公网自动更新时，不要提前下载 1.0.44 Core 到程序自己的更新缓存。
