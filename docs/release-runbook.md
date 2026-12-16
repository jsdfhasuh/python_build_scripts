# Windows 发布操作手册

## VisionWorkshop

- [P5 本地构建和候选验收](p5-build.md)：专用向导默认本地，安装在隔离新目录。不要把旧完整 ZIP 超限计为 P5 失败。
- [P5 预检和发布](p5-publication.md)：核对两仓提交、历史分片、真实大小和摘要，Stable 按两阶段执行。
- [独立下载器](../scripts/visionworkshop-downloader/README.md)：获取包含来源分片的完整介质。

不要使用其他产品的命令为 VisionWorkshop 构建或发布。

## Emo Master Windows 发布

`emo-master` 使用同一发布脚本，但会额外生成 Inno Setup 当前用户安装程序。
正式 tag 去掉 `v` 后必须与 `src\emo_master\__init__.py` 中的 `__version__` 一致。

推荐先运行专用向导，它会固定选择 `emo-master`，并从源码自动读取应用版本作为 tag：

```powershell
python scripts\release_wizard_emo_master.py
```

本地只构建、不上传：

```powershell
$env:ISCC_PATH = 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
.\scripts\publish-local-release.ps1 `
  -Target emo-master `
  -ReleaseTag v0.6.0 `
  -SourceRoot C:\Users\jsdfhasuh\my_scripts\emo_master `
  -BuildOnly `
  -OutputDirectory .\artifacts\emo-master-v0.6.0
```

脚本会生成并核验：

- `emo-master-windows-v0.6.0.zip`
- `emo-master-setup-v0.6.0.exe`
- `manifest.json`

installer 目标会在打包过程中扫描禁用依赖，运行便携版自检，并完成静默安装、
安装版自检和静默卸载。卸载验收会确认程序目录删除且 `~/.emo_master` 用户数据保留。
如需用本机模型验收冻结程序，可运行：

```powershell
.\EmoMaster.exe --self-test `
  --model D:\path\best.onnx `
  --image D:\path\test.jpg `
  --expected-detections 4 `
  --result-json .\package-inference.json
```

真实模型和图片只作为本地输入，不应复制到源码仓、打包仓或 Release。推送应用仓
`v*` tag 后，应用仓先运行完整检查，再调用本仓 reusable workflow，最后由应用仓的
`GITHUB_TOKEN` 发布三个 assets。
