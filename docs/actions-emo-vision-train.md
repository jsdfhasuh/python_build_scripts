# VisionWorkshop Actions

本产品仅使用 P5，不在 Release Windows Build 中选择旧目标。

- 日常本地构建与隔离安装：[P5 构建](p5-build.md)。
- 不发布的 CI：visionworkshop-tests.yml（单测和兼容夹具）、visionworkshop-sbs-preflight.yml（本地候选、发行次序、向导和离线下载器）。独立下载器发版本另需授权。
- Stable：[P5 双阶段发布](p5-publication.md)；通过 stage 封存，复核后 publish-reviewed。未授权时在本地验收处停止。

公开历史发布物和诊断记录保留。小型 Windows 夹具不等于产品验收；旧完整 ZIP 超限不属于 P5 发布门禁。
