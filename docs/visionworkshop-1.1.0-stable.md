# VisionWorkshop 1.1.0 稳定版（协议 5，修订 1）

核心程序可独立启动；在组件中心按需安装功能。安装、停用和更新均显示对现有功能的影响。

**从旧版本迁移：** 本版不支持协议 3/4 原地升级。请先备份原项目，再将此 Release 的基线安装 ZIP 解压至新的独立目录。若基线分片，保持同一版本的全部基线分片与 `VisionWorkshop-Setup.ps1` 在一起，按该脚本说明安装。从新目录的 `VisionWorkshop.exe` 启动，打开原项目的副本检查数据、标注、配置及模型。不要覆盖旧安装或删除原项目。

**离线安装：** 在联网 Windows 上解压此 Release 的 `VisionWorkshop-Downloader.zip`，用其中的 `download.cmd -Tag v1.1.0-r1 -Destination <目标目录> -Yes` 下载并校验该版本。将下载的完整版本目录复制到离线电脑，在组件中心的“离线与维护”里选择该目录。
