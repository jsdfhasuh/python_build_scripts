# Protocol 4 historical release evidence

Retired. Use [P5](p5-build.md) in a new directory and keep the prior install and project backup.
The evidence and assets below are historical; they do not authorize rebuilding, promoting or deleting a release.

## v1.0.44 Preview 1 发布验收（2026-12-03）

[公开 Preview 与完整 21 件资产](https://github.com/jsdfhasuh/emo-vision-train-release/releases/tag/v1.0.44-preview.1)（Release ID `467755712`，北京时间 21:05）。本次只发布 Preview；Protocol 3 的 Latest 仍是 v1.0.41，未授予 Protocol 4 Stable 资格，也未覆盖 v1.0.43 或撤回版资产。

- 被测应用 `262d34c368a9b1af2bb97c53c35b6635a94d06fd`，发布时应用主线 `bbc81fe2d89bcd198e4f87a61ad4d9d7e7154583`（相同代码树）；被测打包 `8b0ddcb3dacb85196d9fa48e9ee0156064ac6d40`，发布时打包主线 `bb7a353d566faac2771e48fa4b6b0d8088b3ad88`（仅新增预检请求）。CPython 3.12.10 / cp312 / win_amd64，Protocol 4 / Module API 1。
- [Windows 冻结候选](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47076933363) 实际产品用例 26/26；[Windows、Ubuntu 便携回归](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47095409535) 均通过。[预检](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47091949301) 和[实际发布](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/47111786591)均通过，草稿/公开版都逐项核对大小与 SHA-256。
- Core ZIP 180,573,745 B，SHA-256 `7c40346b4cb0085c3229047d34846232cf0f48eb594ff8891a54d784c6f433d9`。11 个独立模块 ZIP 从公开 v1.0.43 Preview 1 Release 467309862 复用，文件名、大小与摘要全部一致，共 2,610,790,310 B；候选 CI 未重复上传这些模块，完整离线发布仍包含 11 包。
- Windows 冻结安装从 v1.0.43 实际升级，只取 Core，原 11 个模块保留，重启后两次检查都未请求模块。此处使用受控 GitHub 响应源，不是公网客户端实测。EdgeSAM 仅用变化的诊断包验证安装、启用和回滚，模型权重未更换。不兼容依赖拒绝复用由专项测试覆盖。
- 当前版本的 NVIDIA GPU 实体模型推理、DINO 实际预测及原始数值验收、既有业务模型全量、Windows 物理断电、用户现场 GitHub 公网客户端自动更新均为 `NOT_RUN`。托管 CPU 测试和进程级恢复不能替代。Protocol 3 用户应使用独立目录试装，不覆盖原稳定版。
