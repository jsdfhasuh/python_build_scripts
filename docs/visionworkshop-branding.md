# VisionWorkshop 旧版打包诊断记录（历史）

现行入口为 [P5 构建](p5-build.md)和[受审发布](p5-publication.md)。
以下记录仅用于追溯旧冻结包与资源验收，不是新构建或发行条件。

非发布构建的 ZIP 超过现有单资产上限时，构建仍失败，不生成可交付的
`build-summary.json`，也不导出或暂存发布资产。只有 ZIP 完整内容、构建记录和归档
SHA-256 复查均通过时，才在输出目录的 `diagnostics/` 中保留超限 ZIP、
`oversize-archive.json` 和 `archive-members.json`。这些文件用于诊断和独立冻结验收；
`publishable: false` 与 `status: blocked-size` 不得改写为发布通过。

实际冻结包可分别运行 `scripts/verify_vision_train_frozen.py` 和
`scripts/verify_vision_train_patchcore_frozen.py`，两者均要求 `--zip`、`--source-root`
及全新的 `--output` 目录，并将 ZIP 内源码身份与 checkout 核对。前者观察启动器、DINO
worker 和 ONNX CPU schema；后者通过独立进程生成明确标注的人工 CKPT，使用真实冻结
EXE 导出完整 ONNX、比较分数/异常图/阈值判断，并在新冻结进程中重载最终图文件。
后者的 `--fixture-python` 可指定隔离的 CP312 夹具解释器；实际导出与 ORT 推理均由
冻结 EXE 执行。人工 memory bank 和图片验证软件通路，不代表训练、业务模型或 GPU
验收。诊断报告不改写原构建摘要，也不免除原有发布大小限制。

最终完整构建 [45544329988](https://github.com/jsdfhasuh/python_build_scripts/actions/runs/45544329988)
直接绑定打包器 `a63f320f86ca6dbfaf48d57afbd9853b8333ddc2` 和应用
`bb3772003f0b8cbd872d9342a48aa4a82d5bb861`，build ID 为
`20261125T041832Z-524aee200c44`；后续文档提交不是该产品包的构建提交。
两套冻结脚本均为 `PASS`，包括本次 DINO inspect 和 CNN 人工 CKPT 数值与最终图重载。
launcher 仅观察到 `CREATING_WINDOW` 并继续存活 5 秒；GUI 就绪与正常退出均为
`NOT_OBSERVED`，`close_messages: 0`，随后强制清理。独立 CPU schema smoke 的模型
数值资格仍为 `PENDING`，不得与已有逐样本比较的 CNN fixture 混为一项。

新完整 ZIP 仍不可发布；原 `673273a` 的 DINO 失败与 MSVCP A/B 诊断保留为历史证据。
构建身份、证据下载链接、每次独立的逐样本误差与图文件摘要、真实压缩字节比较，以及
未覆盖的产品验收范围统一记录在
[CP312 生产构建验证](evidence/visionworkshop-cp312-production-validation.md)。
本次未实施模型/CUDA 拆包、外置安装或更新协议变化；业务模型、DINO 模型推理、训练、
GPU、完整交互 GUI、产品 UI 模型导入和断电更新等未执行项保持 `NOT_RUN`。

外部仓库：`python -m unittest discover -s tests -v`。
应用仓库：`python scripts/verify_update_windows.py` 干净编译测试应用与真实更新器，执行连续更新及
主程序入口缺失时的独立恢复。`--reuse-build` 必须指向完全匹配当前运行时代码的明确构建。
测试夹具不能替代主产品冷启动、训练、GPU、现场长路径策略和断电验收。
