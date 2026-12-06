# VisionWorkshop Protocol 4 release maintenance

## Durable build baseline

Normal candidate, preflight and publication requests bind `reuse_baseline`: the
exact tag, SHA-256 of `module-index.json`, and optional numeric Release ID in
`jsdfhasuh/emo-vision-train-release`. They never query a historical Actions run
to recover an already released baseline. The current candidate Actions evidence
is still checked independently before publication; it is not a rolling archive
for the next version. Do not change an existing published asset in place.

The public v1.0.43-preview.1 baseline is Release 467309862. Its index SHA-256 is
`114a24b03b622a3085db98316be94bb2c92b5b8d34a3e3f6b8d8b2a85c4924ac`.
The build evidence is an ordinary Release asset and contains the installed
distribution inventory, the Windows bootloader source/build receipt, and the
original guarded binary. Independently downloaded Release evidence and the
old Actions evidence both contain the 278,528-byte PE whose SHA-256 is
`57b2568c3743d8dc17d60db786acbcf13fa24f3f64863c5cc6b39e943aafe893`.
The new Release index references the exact 11 old module asset bytes. This
retains the originals without extending Actions retention or re-uploading them
to a second archive. The withdrawn v1.0.42-preview.1 keeps its own Core, original
index and evidence as draft Release 462073510. Read it only with an existing
authorized credential and that exact numeric ID, never republish it. Normal
builds do not need a draft credential.

Select a new candidate with its existing Version/Build ID and the previous
Release's pinned index; no workflow edit is needed for a new version number.
Changing native bootloader inputs (including PyInstaller or the stable launcher)
cannot reuse the old native entry contract. Build for a separate installation
when that contract or the dependency lock changes; do not bypass the old
transaction or pretend the update was in-place.

## Asset scope

A complete published release always serves the Core, complete current module
catalog, and checksums and provenance metadata for offline users. A skipped
module upload in candidate CI is only a transfer optimization: the gate must
materialize the original ZIP from the exact declared Release and verify size,
SHA-256, manifest, dependency lock and ABI. A missing or incorrect rebuilt
artifact cannot be filled silently with an old ZIP.

Measure actual build wall time, candidate module bytes uploaded, Release bytes
downloaded to obtain original inputs, and client downloads separately. The
verified historical Core-only upgrade used 180,546,054 Core bytes and zero
module ZIPs. The aggregate 2,610,790,310 bytes for 11 modules represents the
maximum repeated candidate upload avoided when all match; it is not a savings
claim until measured for the new CI candidate.

## Channel and migration boundary

Preview and Stable retain distinct tag, build, index and Release identity
contracts. Preview product reports do not qualify Stable; actual qualification
is a separate gate and requires independent native product and field evidence,
not a flag that upgrades a report. The publication workflow remains Preview
only until a separately approved Stable publication is warranted. No new
release is authorized by a successful engineering candidate.

Protocol 3's deployed v1.0.41 updater reads GitHub's `/releases/latest`.
Preserve it as Latest while those users remain. A future qualified Protocol 4
stable publication in the same repository must explicitly avoid changing
Latest, check it afterward, and be approved as a distinct operation. Protocol 3
users migrate manually into a new installation directory and keep their old
installation for rollback. The existing Preview and Stable assets are never
replaced for this migration.

## v1.0.44 Preview 1 发布验收（2026-12-03）

[公开 Preview 与完整 21 件资产](https://github.com/jsdfhasuh/emo-vision-train-release/releases/tag/v1.0.44-preview.1)（Release ID `467755712`，北京时间 21:05）。本次只发布 Preview；Protocol 3 的 Latest 仍是 v1.0.41，未授予 Protocol 4 Stable 资格，也未覆盖 v1.0.43 或撤回版资产。

- 被测应用 `262d34c368a9b1af2bb97c53c35b6635a94d06fd`，发布时应用主线 `bbc81fe2d89bcd198e4f87a61ad4d9d7e7154583`（相同代码树）；被测打包 `8b0ddcb3dacb85196d9fa48e9ee0156064ac6d40`，发布时打包主线 `bb7a353d566faac2771e48fa4b6b0d8088b3ad88`（仅新增预检请求）。CPython 3.12.10 / cp312 / win_amd64，Protocol 4 / Module API 1。
- [Windows 冻结候选](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47076933363) 实际产品用例 26/26；[Windows、Ubuntu 便携回归](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47095409535) 均通过。[预检](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47091949301) 和[实际发布](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47111786591)均通过，草稿/公开版都逐项核对大小与 SHA-256。
- Core ZIP 180,573,745 B，SHA-256 `7c40346b4cb0085c3229047d34846232cf0f48eb594ff8891a54d784c6f433d9`。11 个独立模块 ZIP 从公开 v1.0.43 Preview 1 Release 467309862 复用，文件名、大小与摘要全部一致，共 2,610,790,310 B；候选 CI 未重复上传这些模块，完整离线发布仍包含 11 包。
- Windows 冻结安装从 v1.0.43 实际升级，只取 Core，原 11 个模块保留，重启后两次检查都未请求模块。此处使用受控 GitHub 响应源，不是公网客户端实测。EdgeSAM 仅用变化的诊断包验证安装、启用和回滚，模型权重未更换。不兼容依赖拒绝复用由专项测试覆盖。
- 当前版本的 NVIDIA GPU 实体模型推理、DINO 实际预测及原始数值验收、既有业务模型全量、Windows 物理断电、用户现场 GitHub 公网客户端自动更新均为 `NOT_RUN`。托管 CPU 测试和进程级恢复不能替代。Protocol 3 用户应使用独立目录试装，不覆盖原稳定版。

## 独立离线包下载器

Windows 用户可在 [下载器独立发布页](https://github.com/jsdfhasuh/python_build_scripts/releases/tag/visionworkshop-downloader-v1.0.0) 获取 VisionWorkshop-Downloader.zip。解压后双击 download.cmd，选择公开的模块化版本和保存根目录，自动准备索引内 Core + 全部模块 ZIP 及安装元数据。已有同名且真实大小、SHA-256 相同的本地包直接复用；不下载构建/产品证据。该工具不需要 Core、Python 或新增凭据，不会替代软件的在线更新器或安装事务。后续 Preview 发布预检与发布均从固定构建源码确定性打包下载器，作为额外发布资产纳入 SHA256SUMS.txt；索引的 Core/模块 asset_count 不变。历史 Preview 资产不改写。独立下载器由 VERSION 文件的显式版本变更触发轻量 Windows 测试和独立发布；不触发产品构建或 Stable 发布。旧下载器可继续读取新版协议 4 Release。
