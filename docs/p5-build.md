# VisionWorkshop P5 离线构建

P5 是唯一日常通道，独立安装，不走旧版原地替换。其他产品保持独立流程。

## 本地验收（不上传）

从打包仓根目录运行 **python scripts/release_wizard_emo_vision_train.py**。选 1 输入参数进行本地构建，
选 2 核验候选根目录（不是 media 子目录），选 3 写入本地预检文件，选 4 了解授权发布。
命令行走同一构建、验证和预检函数。以下示例假定已按版本准备环境和材料；所有变量必须指向已复核的实际输入。

```powershell
python scripts/release_wizard_emo_vision_train.py build-sbs --source-root $app --expect-app-sha $appSha --expect-packager-sha $builderSha --build-python $buildPy --runtime-python $runtimePy --assets-root $assets --crt-root $crt --install-report $runtimeReport --install-report $providerReport --torch-install-report $runtimeReport --core-version $version --release-revision $revision --channel stable --zstandard-wheel $wheel --release-notes $notes --previous-media $history --output $candidate
python scripts/release_wizard_emo_vision_train.py validate --candidate $candidate
```

可按需重复传入 --install-module；没有历史来源时省略 --previous-media 并重建所需组件。
待验收目录应与旧 ZIP 和正式安装分离。旧完整包即使超限，也不是新根包、组件或分片的校验输入。
validate 仅核对候选本地内容，不授予发布资格；正式预检另要求匹配且干净的打包仓。

### 可选的 OCR 联合构建

仅在需要 OCR 时，给 `prepare`、`assets` 和 `build-sbs` 都传
`--profile ci/visionworkshop-paddleocr.json`。1.2.0 Stable 工作流显式选用此配方，
生成 15 个组件，首装仍用小根包。命令行省略配方时不读取 OCR 资源。

1. 在产品仓使用 `scripts/prepare_ocr_training.py --stage <输入根>/static/ocr` 准备训练副本，
   再执行 `scripts/prepare_ocr_cloud.py --home <输入根>/static/ocr` 生成云端清单，无需下载云端环境。
   在同一输入根继续执行 `scripts/prepare_ocr_training.py --v6 --stage <输入根>/static/ocr/v6`
   和 `scripts/prepare_ocr_cloud.py --v6 --home <输入根>/static/ocr`，两代材料共用训练组件。
   将产品仓 `build-inputs/ocr-official` 的配置和许可复制到独立原件目录，按 NOTICE.txt
   固定的版本补齐 det.onnx、rec.onnx。用
   `scripts/prepare_ocr_official.py --source <原件目录> --output <输入根>/static/models/ocr`
   核对六个文件、封装推理模型并验证样图。输入根和资源输出目录应分开。
2. 在打包仓运行 `python scripts/build_vision_train_modular.py prepare --profile ci/visionworkshop-paddleocr.json --output <依赖目录>`。
   使用生成的清单准备同一份 Windows cp312 运行环境，核对 preparation.json 中 Paddle GPU 3.2.2
   cu129 和 paddle2onnx 1.3.1 的轮子摘要，保留 pip 安装报告。沿用原 ORT GPU 和 OpenCV 提供方。
3. 已有完整的静态资源目录时，可将两份已核对副本放在其对应的 static 子目录，
   直接作为 `build-sbs --assets-root` 输入。若走原有在线 `assets` 准备流程，另传
   `--ocr-assets-root <输入根>`，OCR 输入仍只从本地读取。
4. 沿用上面的双仓构建与验证命令，按需用 `--install-module resource.ocr-inference`
   加入推理预置模型，用 `--install-module feature.paddleocr` 加入训练及其依赖。两者可同时选。
   训练工具、配方、模型和许可均核对完整目录摘要，变更这些资源时需重新联合构建。

## 构建约束与实测

- 完整构建：Windows x64，使用固定的 CPython 3.12.10、PyInstaller 6.18.0、PyQt5 5.15.9，及独立完成依赖/CRT 准备的解释器。运行 `scripts/build_vision_train_modular.py build-sbs --help`。指定 `--source-root`、两仓 `--expect-app-sha` / `--expect-packager-sha`、全新 `--output`、已核对的依赖报告/资源/CRT、固定 zstandard wheel、Core 版本、渠道、修订和一份实际 UTF-8 `--release-notes`。构建开始及写出清单前均核对干净 Git 来源。可重复指定 `--previous-media`，引用历史 P5 清单及同目录或按清单相对路径存放的原分片；缺片往前查找，无可复用候选则重打对应组件。已有但内容异常的材料必须先查明，不伪装成正常缓存缺失。
- 同 Core 资源修订：`revise-module --from-candidate <原候选> --source-root <产品仓> --expect-app-sha <40位> --expect-packager-sha <40位> --module-id <现有ID> --payload-dir <完整替换payload> --payload-sha256 <有序清单摘要> --release-revision <前次+1> --release-notes <说明> --output <新目录>`。清单摘要是 `vision_train_sbs_archive.digestJson(fileRows(payload))`。仅允许实际更改现有资源契约拥有的文件，不能用版本字段制造假变化，也不能修改来源锁定的第三方 RECORD/轮子、导入和 DLL 入口来冒充兼容。此类 ABI/所有权变化走联合构建。可连续产出 r2/r3；无需再冻结 Core。主清单记录本次双仓来源，Core 段保留原构建与双摘要。
- 输出：`media/release-manifest.json` 和 `offline-bundle.json`、所有有序分片、根包、`reports/initial-snapshot.json` 及 `sbs-build-summary.json`。小根包解压后运行 `VisionWorkshop/VisionWorkshop.exe`。大于 1.8 GiB 的根 ZIP 按 1.5 GiB 分卷，和 `VisionWorkshop-Setup.ps1` 放在一起；它只依靠系统 PowerShell/.NET，将验证后的根包安装到**不存在的新目录**，或用 `-OutputZip` 重建普通 ZIP，不启动应用、不覆盖旧装。
- 独立预检：`vision_train_sbs_delivery.validateCandidate(Path(candidate))` 在离线状态核对 Core 和所有模块的实际完整内容、启用模块、根快照、双仓及正式说明；发行编排和独立下载器另见 [P5 发布说明](p5-publication.md)。`rebindBaseline` 仅重封新输出，可绑定真实官方资产来源；不修改旧根或独立归档。默认未发布，不把本地复用字节当成官方资产已复用。
- 冻结验收：从**实际已签收 GUI（或其已授权 Worker）**进入“组件中心 → 离线诊断”，记录实际诊断 PID、快照与输出；用 `scripts/verify_vision_train_sbs_report.py --install <安装根> --report <实测JSON> --case <项目> --pid <观测PID> --snapshot <32位id>` 复核 PID、场景、当前快照身份和原生 DLL。此命令不会启动内部 EXE、伪造进程身份或把受控资源输出当成真实 GPU/现场业务验收。
