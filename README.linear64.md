# FEBuilderGBA64 开发说明

这个仓库从传统 Windows 版 FEBuilderGBA 的 `8e3557912ddab708d11bf85ad311b41bb6630fd1` 分出。开发分支为 `codex/linear64`，五底版的实施进度统一记录在本仓库的 [执行规划](Plan/2026-11-22_传统_FEBuilder_五底版_64MiB_ROM_完整支持.md) 和 [进度视图](Plan/2026-11-22_传统_FEBuilder_五底版_64MiB_ROM_完整支持.html)。

## 合并官方更新

本机的 `upstream` 指向 [FEBuilderGBA 官方仓库](https://github.com/FEBuilderGBA/FEBuilderGBA.git)。开发分支跟踪 `upstream/master`。工作树干净时，在新仓库执行以下命令即可查看并合并上游提交。

```sh
git switch codex/linear64
git fetch upstream
git log --oneline HEAD..upstream/master
git merge upstream/master
```

也可以在该开发分支直接执行 `git pull --no-rebase`。遇到同一段代码的合并冲突时，结合官方变更和本分支的地址约束解决后重新跑回归。本机保留完整提交历史，较旧文件的内容由 Git 按需向上游获取。当前开发提交在本机保存。以后如需发布，可将自己的远程仓库命名为 `origin`，继续用 `upstream` 拉取官方更新。

## 构建传统 WinForms 版

在 Visual Studio Developer PowerShell 中，从仓库根目录运行以下命令。工程使用桌面 MSBuild、.NET Framework 4.0 引用程序集、Debug 和 x86。进入项目目录可让编译器正确查找相对路径的配置文件。

```powershell
Push-Location FEBuilderGBA
MSBuild.exe FEBuilderGBA.csproj /t:Build /p:Configuration=Debug /p:Platform=x86
Pop-Location
```

如果系统缺少 4.0 引用程序集，可解包微软的 `Microsoft.NETFramework.ReferenceAssemblies.net40` 版本 `1.0.3`。本次使用的 nupkg SHA-256 为 `54d6e20a1b61caf79395d6d71d091265e81f5a5705ac4ae52af45ca143c3c694`。在上述命令后追加 `"/p:TargetFrameworkRootPath=<解包目录>/build/"`，该目录下应有 `.NETFramework/v4.0/mscorlib.dll`。本次构建成功，SpeechLib 产生 MSB3305 警告。[微软参考包](https://www.nuget.org/packages/Microsoft.NETFramework.ReferenceAssemblies.net40/1.0.3)

生成的程序位于 `FEBuilderGBA/bin/Debug/FEBuilderGBA.exe`。单独复制产物做测试时，一并带上同目录的 `config/`、`7-zip32.dll` 和 `FEBuilderGBA.exe.config`，保留它们的相对位置。

## 复现基线检查

在 Windows 上从仓库根目录运行以下命令，将 `--rom` 指向自己的原版文件。脚本按容量、游戏头和 CRC32 核对身份，在临时副本上执行 FEB 的 `--lint`。通过条件为进程退出码 0、输出含 `System ALL GREEN!`、原件及临时副本的 SHA-256 一致。可用 `--report <文件>` 写入 JSON。

```powershell
python tests/linear64/baseline.py --exe FEBuilderGBA/bin/Debug/FEBuilderGBA.exe --rom "D:/ROMs/fe8u.gba"
python tests/linear64/inventory.py --check
```

2026-11-25 已在未改动的 FEB 基线上通过 FE8U 美版 16 MiB 的 FELint。其余四版的原版运行记录、GUI 操作和 64 MiB 高区用例待补。每次编译产生的 EXE 哈希可能不同，报告绑定实际运行的文件。[五底版指纹](tests/linear64/fixtures.json) · [本次 FE8U 实测](tests/linear64/evidence/fe8u-baseline.json)

入口索引由 `inventory.py` 从三套主窗体、简易菜单及其图像子菜单的 Designer 事件绑定和 `Program.ProcCommandLine` 生成。执行 `python tests/linear64/inventory.py` 会按当前源码重建索引。行号用于定位源码，底版候选范围来自各窗体；子窗体、动态分支、逐底版适用性及运行结果需在后续核对。[入口索引](tests/linear64/coverage.json)
