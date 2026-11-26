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

当前 64 位 Windows 便携包为 `dist/FEBuilderGBA64-mGBA-rom64-Windows-x64.zip`。FEB 是 x86 程序，随包的 mGBA 是 x64 程序。解压到可写目录后，F5 和线性工程的 Ctrl+F5 默认使用 `tools/mGBA-rom64/mGBA.exe`；已选过其他模拟器的用户可以在选项里更改。整包移动后，内置路径按 FEB 所在目录解析。另备 ARM GDB 可做 CPU 断点和单步。[可转发的 Word 使用指南](docs/FEBuilderGBA64-用户指南.docx) · [本版解压验收](tests/linear64/bundled-emulator.json)

构建前请准备 Event Assembler，再将上游 `mGBA-celio-2.0.0-rom64-netlink9-win64.zip` 中 `mGBA-celio-rom64-netlink9` 文件夹的内容解压至 `FEBuilderGBA/bin/Debug/tools/mGBA-rom64`。上游 ZIP 的 SHA-256 为 `fd8f4fa3f135f8b08b5c265fe5feeec9c81e65534e31d32e0f5b0107b03c3ea6`。打包脚本只收入清单中逐项校验通过的发行文件，含上游使用说明和源码差分。[mGBA 发行页](https://github.com/pm-start/mGBA_celio_edition/releases/tag/rom64-netlink-9) · [文件清单](tools/mgba-rom64-files.sha256)

```powershell
python tools/package-linear64.py --build FEBuilderGBA/bin/Debug --output dist/FEBuilderGBA64-mGBA-rom64-Windows-x64.zip
python tests/linear64/portable_checks.py --package dist/FEBuilderGBA64-mGBA-rom64-Windows-x64.zip --exe FEBuilderGBA/bin/Debug/FEBuilderGBA.exe --rom D:/ROMs/FE8U.gba --mgba FEBuilderGBA/bin/Debug/tools/mGBA-rom64/mGBA.exe --arm-bin C:/devkitPro/devkitARM/bin --report tests/linear64/bundled-emulator.json
```

此前的 `b8093f8c` 版对两处收藏的 423 个正常打开的 ROM 验证了编辑保存与启动。本版便携测试另从空目录运行编辑器、默认 F5 和 Ctrl+F5。[上版逐 ROM 结果](tests/linear64/corpus/README.md)

## 一键扩容

双击包根目录的 `FEBuilderGBA64-Expand.exe` 选取一个正常的火焰纹章 GBA 文件，也可把文件拖到 EXE 图标上。独立工具只需 Windows 的 .NET Framework 4.x。输出位于源文件旁的 `原名_64MiB` 文件夹，内含同名 ROM 和匹配的 `.feb64` 空间记录。新增字节全部填充 FF，FEB 从原长度与 32 MiB 中较大的位置开始按四字节对齐分配。已有同名输出时保留原工程。对于本来就有 64 MiB 的输入，只提示容量已满足。

开发者可用桌面 MSBuild 构建 `tools/ExpandRom64/ExpandRom64.csproj`；产物会放在 FEB 的 Debug 输出目录，再运行上面的打包命令。工具也接受 `FEBuilderGBA64-Expand.exe --convert "Game.gba"` 进行无界面转换。逐版验证包含普通打开、首次自动分配、真实文本重定位和保存重开。[扩容验收](tests/linear64/expand-tool.json)

## 复现基线检查

在 Windows 上从仓库根目录运行以下命令，将 `--rom` 指向自己的原版文件。脚本按容量、游戏头和 CRC32 核对身份，在临时副本上执行 FEB 的 `--lint`。通过条件为进程退出码 0、输出含 `System ALL GREEN!`、原件及临时副本的 SHA-256 一致。可用 `--report <文件>` 写入 JSON。

```powershell
python tests/linear64/baseline.py --exe FEBuilderGBA/bin/Debug/FEBuilderGBA.exe --rom "D:/ROMs/fe8u.gba"
python tests/linear64/inventory.py --check
```

五个底版的普通容量 FELint 已分别在上游基线和本分支运行。FE6J 为 8 MiB，其余四版为 16 MiB。每个报告记录实际运行的 EXE、输入 ROM 的摘要及原件完整性。测试 ROM 单独保存在本机，Git 只收录指纹、测试代码和结果。[五底版指纹](tests/linear64/fixtures.json) · [实测报告](tests/linear64/evidence)

入口索引由 `inventory.py` 从三套主窗体、简易菜单及其图像子菜单的 Designer 事件绑定和 `Program.ProcCommandLine` 生成。执行 `python tests/linear64/inventory.py` 会按当前源码重建索引。行号用于定位源码，底版候选范围来自各窗体；子窗体、动态分支、逐底版适用性及运行结果需在后续核对。[入口索引](tests/linear64/coverage.json)

运行 `python tests/linear64/inventory.py --routes --check` 可以用 .NET 7 SDK 的 Roslyn 复核根菜单。609 行记录覆盖 566 个绑定，显示处理器、调用目标以及各版可静态判定的条件。未求值的条件需要实际运行。[五底版根菜单路由](tests/linear64/root-routes.csv)

工程级清单另列出 325 对编译进工程的 Designer 与实现文件，含 2,836 处显式事件绑定，以及 1,152 个能定位到具体源码类型的 `JumpForm` 调用位置。CSV 的每行可按文件和行号回到源码；每个入口在不同底版上的实际操作结果需另行验证。[控件事件](tests/linear64/form-events.csv) · [窗体跳转](tests/linear64/form-links.csv)

工程还包含 838 处源码动态绑定或菜单注册，分布在 198 个文件中。可按行号定位标签点击、键盘事件、右键菜单以及 71 处文件拖入注册。条件栏保留注册点外围的代码条件。[动态注册清单](tests/linear64/form-registrations.csv)

逐入口矩阵把 Designer 事件、动态注册、实际子窗体上的通用写入按钮和命令行分派列到同一张表中。五列分别记录表单状态、实际写入后重开的结果或相应报告；`unverified` 表示该底版尚缺这一入口的运行证据。[五底版逐入口矩阵](tests/linear64/entry-evidence.csv)

## 使用线性扩展工程

打开超过 32 MiB 且不超过 64 MiB 的 GBA 文件后，详细菜单标题显示 `Linear64` 和原始字节数。文件偏移 `0x02000000` 对应总线地址 `0x0A000000`，最后一个可用字节位于 `0x0BFFFFFF`。保存、另存及 F5 测试副本均输出 67,108,864 字节，新增尾部填充 `FF`。普通容量工程沿用原输出长度。

从较短的线性工程保存后，FEB 会在 ROM 旁创建 `<文件名>.feb64` 目录，以 SHA-256 记录本编辑器可以继续分配的尾部。移动工程时可一并移动这个目录。缺少匹配记录时，现有字节仍可读取和原位编辑，自动分配会保护来源未知的区域，包括连续的 `00` 和 `FF`。

第一和第二模拟器默认为包内线性 mGBA。F5 使用当前会话生成副本，模拟器内存窗口从运行实例读取 Proc、事件和 RAM。在线性工程中保持第二模拟器参数为空，Ctrl+F5 会开启 GDB 服务。使用 ARM GDB 加载该 ROM 对应的 ELF，连接 `target remote 127.0.0.1:2345`。测试脚本会先验证监听端口属于此次启动的 mGBA 进程。[F5 实测](tests/linear64/evidence/ram-fe8u.json) · [高区 ARM/Thumb 断点实测](tests/linear64/evidence/debug-fe8u.json)

## 验证范围

五底版的根菜单矩阵记录了控件是否显示、是否启用，以及已经点击写入并在新进程中读回的字段。运行 `python tests/linear64/inventory.py --routes --runtime --check` 可让源码路由与五版运行报告相互核对。每个底版的运行状态来自各自的 WinForms 窗口。[运行矩阵](tests/linear64/runtime-menus.csv)

| 验证项 | 核对方式 |
| --- | --- |
| 五个底版的普通及 40 MiB 工程 | 打开真实详细菜单、捕获窗口标题、正常关闭。运行 FELint 比较诊断和输入摘要。 |
| 保存和临时副本 | 比较完整文件的预期摘要，覆盖最后一个字节、32 MiB+1、40/48/60 MiB、64 MiB−1、64 MiB，以及超限拒绝。 |
| 人物、职业、道具、歌曲表 | 按底版选择编辑器，搬迁两次，改动旧地址，然后保存、重开并通过实际编辑器的表查询回读。 |
| 文本 | 将真实文本表和 Huffman 文本移至高区，并在同一高区表中写入带 bit31 的未压缩文本指针。重开后从文本 ID 解码并逐项比较。批量翻译另从带 ID 的 TXT 导入到高区未压缩文本，保存重开后以分段模式导出，核对编号和内容。 |
| FE8U 头像 | 真实项目的高区头像再次搬迁后，重新渲染并比较全部像素。 |
| 原版字形、战斗地形与动画、音色采样 | 从对话字体查找日版「あ」或美版「A」，读取真实地形图、战斗动画的帧、两个朝向的 OAM 和调色板，以及乐器表引用的 DirectSound 采样。两次搬迁均回写指针，改写旧位置后保存重开。对照字形、地形与动画预览的像素及 WAV 导出的完整内容。 |
| UPS 与候选写入 | 比较 32→64 MiB UPS 应用结果的全部字节，验证拒绝、批准和撤销外部候选。批处理可用 `--allow-linear64` 明确批准候选首次跨界。 |
| FE8 项目回归 | 在「明日的黄金国度」的隔离副本上比较扩容前后的 FELint 输出。项目本身有诊断，判定依据是结果一致和输入未改动。[报告](tests/linear64/evidence/project-cli.json) |

在仓库根目录运行以下命令可复现检查。测试程序使用 Visual Studio 的 x86 测试平台与 .NET Framework 编译器。只传本机拥有的 ROM 路径。每个 JSON 的 `passed` 对应该脚本列出的用例。

```powershell
$feb = 'FEBuilderGBA/bin/Debug/FEBuilderGBA.exe'
$rom = 'D:/ROMs/FE8U.gba'
python tests/linear64/gui_checks.py --exe $feb --rom $rom --extended --report gui.json
python tests/linear64/run_checks.py --exe $feb --rom $rom --report io.json
python tests/linear64/cli_checks.py --exe $feb --project $rom --report cli.json
python tests/linear64/debug_checks.py --exe $feb --rom $rom --mgba 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe' --arm-bin 'C:/devkitPro/devkitARM/bin' --report gdb.json
python tests/linear64/debug_checks.py --ram --exe $feb --rom $rom --mgba 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe' --arm-bin 'C:/devkitPro/devkitARM/bin' --report ram.json
```

## 重建高区

在「ROM 重建」中选取与工程地区相符的干净底版。线性重建器用整个文件的 SHA-256 确认底版，从原版文本表、头像表、章节地图、战斗地形及音乐表追踪引用。可搬迁的对象包括标准 16 色调色板、Huffman 文本、主头像、小头像、章节地形图、战斗地形和 MP2K 歌曲头。FE6J、FE7U 的主头像按原版 LZ77 流校验，FE7J、FE8J、FE8U 的主头像按原版四字节头和 4096 字节图块校验。FE6 的小头像使用原始图块，FE7 和 FE8 使用 LZ77。重建器会校验每个压缩标记的长度和回溯距离，并检查地图宽高与图块数量是否相符。自定义小头像、地图、调色板和文本都可以迁入此前释放的同类资源位置。共享表项会一起更新。

战斗地形按五版指纹中的 66/106/106/115/115 个表项解析；每个图块流解压为 4096 字节，调色板占 32 字节。战斗地形与头像共用调色板时，两张表同时重定位。

现有空白区域保持原样。重建只回收已识别且全部引用都可追踪的旧位置。低区出现其他改动、高区出现未归类数据、两个对象部分重叠或来源类型冲突时，FEB 会报告冲突地址并保留输入和已有输出。这项约束会挡住许多装有自定义 ASM、事件或字库的实际改版。常规保存、原位编辑和运行各自使用原有入口。

命令行可显式选择原版。成功后生成同目录的 `project.R.gba` 和 `project.R.rebuild`。清单包含相对干净底版的差异、分配边界及校验值，重放只需清单和匹配的底版。可以从 FEB 的打开对话框直接打开清单，也可指定输出文件重放。

```powershell
& $feb '--rom=D:/ROMs/project.gba' --rebuild '--original=D:/ROMs/FE8U.gba'
& $feb '--rom=D:/ROMs/FE8U.gba' --rebuild '--apply-rebuild=D:/ROMs/project.R.rebuild' '--output=D:/ROMs/replayed.gba'
```

五底版用例从原版构造带真实资源的 64 MiB 工程，比较全部 67,108,864 个输出字节，并用独立进程重放清单、运行 FELint 和 mGBA。模拟器从更新后的表项取出 32 个调色板字节，并比较重建前后同一启动帧的像素。测试还会注入未知高区引用、低区代码变化、重叠资源、截断清单以及输出发布失败。这些用例覆盖启动和指定资源，逐章游戏过程另行验收。[逐底版报告](tests/linear64/evidence)

近满 32 MiB 工程通过完整指针字段分配数据时，FEB 先确认扩容，再更新原数据与指针。批处理可传 `--allow-linear64`。五底版另有地图、小头像、歌曲头及章节结束事件的两次搬迁对照，分别逐字节比较解压地图、像素、MIDI 导出和反汇编后的事件指令。`--lint --lint-details` 可查看具体错误类型和地址。

从「列表扩展」窗口可以把原表从 32 MiB 边界移入高区。拒绝首次扩展后仍可在同一窗口调整选项，同意后一次撤销即可复原。两个指针共用旧表时，只选择其中一个会保留旧表及其注释，并在新表复制注释与 FELint 标记。窗口支持新增记录清零、复制第一或第二条记录，以及缩表后的 `FF` 清除。五版测试还让完成回调在分配、写入和修改标记后失败，验证整份 ROM、标记和此前的重做记录均可恢复。回调已经更换父窗体所显示的表时，测试还核对原表址、行数与选中行。

BIN 和 EA 代码补丁的安装入口会在扩展工程上先确认兼容性未知的风险。批处理可用 `--allow-unknown-linear64-patch` 明确同意这项操作。丢弃一项尚未提交的补丁编辑会恢复该项记录的字节、长度与保存状态，并保留之前的重做历史。Thumb 短跳以 PC+4 为基准，B 的可表示位移是 −2048 至 +2046 字节，BL 是 −4194304 至 +4194302 字节。BIN 补丁的寄存器跳板支持完整高区地址。超距的直接跳转报告错误并进入本次补丁的回滚路径。父子 BIN 安装与必需依赖替换共用一条撤销记录。逐版测试在旧依赖已卸载、主补丁已重装时让必需的新依赖拒绝安装，核对整份 ROM、长度、保存标志、既有重做记录及符号注释。线性工程的卸载器保留输入末尾的连续零字节。任意第三方补丁的自有寻址和外部链接符号仍按项目验收。

线性工程写入高区需要支持 `--maximum-size` 的 ColorzCore。FEB 调用它时传入 `--maximum-size:04000000`。本机原有的旧核心会在 `ORG 0x02012004` 处报错。仓库中的准备脚本可以从 ColorzCore 源码和已有的 Event Assembler 资源包生成独立工具目录。默认输出在 FEB 程序旁的 `tools/EventAssembler64`。EA 选项留空时，扩展工程自动使用该目录。如果已有自定义 EA 路径，需要选取适配版本。测试所用引擎源码为提交 `7a3d18b341bc606af93bae936b29d5100df9a4ac`。[准备脚本](tools/prepare-linear64-ea.ps1) · [引擎源码](https://github.com/laqieer/ColorzCore/tree/7a3d18b341bc606af93bae936b29d5100df9a4ac)

```powershell
.\tools\prepare-linear64-ea.ps1 -EngineSource D:/src/ColorzCore -EventAssemblerPackage D:/tools/EventAssembler
```

五底版套件可用 `tests/linear64/verify.py` 一次运行。将五个已核对的原版按 `FE6J.gba`、`FE7J.gba`、`FE7U.gba`、`FE8J.gba`、`FE8U.gba` 命名，放在同一目录。指定真实 FE8 项目、已有高区头像的 FE8U 样本及模拟器路径。

```powershell
python tests/linear64/verify.py --exe $feb --fixtures D:/ROMs --project D:/ROMs/project.gba --portrait-rom D:/ROMs/FE8_FEB64_final.gba --mgba 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe' --arm-bin C:/devkitPro/devkitARM/bin --sevenzip 'D:/Program Files/7-Zip/7z.exe' --ea FEBuilderGBA/bin/Debug/tools/EventAssembler64/ColorzCore.exe --reports tests/linear64/evidence
```

## 五底版验收记录（203b6740 版）

本节完整五底版套件使用的 WinForms 程序 SHA-256 为 `203b6740714287af2cb3d9c30c22963f08661f6ac44efb2f56cbd0beeb5536f6`，对应源码提交为 `1cc8ed60`，配套 ColorzCore 为 `40559bb1a9671c46ddf070398806dab9edefd41c56a35934568bbbfdbe3f16d2`。重建报告记录每个对象的原址、目标、大小和引用数。归档用例需要 Python 的 pywin32，测试程序只向自己的 WinForms 对话框发送选择。

| 底版 | 高区重建与回滚 | 保存、资源与外部补丁 | 7z 编辑及保存对话框 | 游戏内 Proc 与 RAM | ARM/Thumb 断点 | 简易与详细菜单 |
| --- | --- | --- | --- | --- | --- | --- |
| FE6J | [重建](tests/linear64/evidence/rebuild-fe6j.json) | [读写](tests/linear64/evidence/io-fe6j.json) | [归档](tests/linear64/evidence/archive-fe6j.json) | [F5](tests/linear64/evidence/ram-fe6j.json) | [GDB](tests/linear64/evidence/debug-fe6j.json) | [简易](tests/linear64/evidence/menus-fe6j.json) · [详细](tests/linear64/evidence/details-fe6j.json) |
| FE7J | [重建](tests/linear64/evidence/rebuild-fe7j.json) | [读写](tests/linear64/evidence/io-fe7j.json) | [归档](tests/linear64/evidence/archive-fe7j.json) | [F5](tests/linear64/evidence/ram-fe7j.json) | [GDB](tests/linear64/evidence/debug-fe7j.json) | [简易](tests/linear64/evidence/menus-fe7j.json) · [详细](tests/linear64/evidence/details-fe7j.json) |
| FE7U | [重建](tests/linear64/evidence/rebuild-fe7u.json) | [读写](tests/linear64/evidence/io-fe7u.json) | [归档](tests/linear64/evidence/archive-fe7u.json) | [F5](tests/linear64/evidence/ram-fe7u.json) | [GDB](tests/linear64/evidence/debug-fe7u.json) | [简易](tests/linear64/evidence/menus-fe7u.json) · [详细](tests/linear64/evidence/details-fe7u.json) |
| FE8J | [重建](tests/linear64/evidence/rebuild-fe8j.json) | [读写](tests/linear64/evidence/io-fe8j.json) | [归档](tests/linear64/evidence/archive-fe8j.json) | [F5](tests/linear64/evidence/ram-fe8j.json) | [GDB](tests/linear64/evidence/debug-fe8j.json) | [简易](tests/linear64/evidence/menus-fe8j.json) · [详细](tests/linear64/evidence/details-fe8j.json) |
| FE8U | [重建及真实改版](tests/linear64/evidence/rebuild-fe8u.json) | [读写及真实头像](tests/linear64/evidence/io-fe8u.json) | [归档](tests/linear64/evidence/archive-fe8u.json) | [F5 和游戏事件](tests/linear64/evidence/ram-fe8u.json) | [GDB](tests/linear64/evidence/debug-fe8u.json) | [简易](tests/linear64/evidence/menus-fe8u.json) · [详细](tests/linear64/evidence/details-fe8u.json) |

五版均从简易菜单打开人物、职业、道具、歌曲及章节设置。详细菜单覆盖支援、章节 AI、武器相克、盗取道具、AI 目标、斗技场武器、死亡对话、战斗对话和状态选项顺序。FE7/8 另有首领音乐，FE8 还有世界地图、魔物、召唤和通信斗技场。详细菜单再加入补充表格后，按 FE6J、FE7J、FE7U、FE8J、FE8U 分别计 20、23、25、37、38 项。加上每版五个简易入口，在普通与高区副本各执行一次，共 336 次操作。其中 334 次写入成功。FE6J 原版的字符编码表也有一处受保护字段，搬迁后能正常写入。FE8U 原版的 AI 杖行为字段位于受保护的 0x000D869C，窗口拒绝写入，新进程读回原值。搬到高区后的同一字段可以写入。另起进程打开已保存的 ROM，从同一编辑器读回记录数和所选字段，并独立核对磁盘字节。FE6 人物编辑器按原版行为跳过编号零。另有 22 次 AI 脚本参数子窗回填，FE6J 验证人物与地形，其余四版另加范围、坐标与对话。更换目标、返回脚本并保存后，在磁盘上独立读回 0x0A 区操作数。[FE6J AI](tests/linear64/evidence/ai-operands-fe6j.json) · [FE8U AI](tests/linear64/evidence/ai-operands-fe8u.json)

键盘用例把第 15 个快捷键配置槽依次设为人物、职业和道具。在普通及高区工程中用 F6 开窗、Ctrl+K 写入、Ctrl+W 关闭，共 30 次，均由新进程读回。商店用例覆盖备战、章节和 FE8 的世界地图商店。每张商品表先后搬迁两次，每次都从商店编辑窗口修改列表并核对保存文件，共 20 次。报告列出五个底版各自实际存在的商店。[补充表格](tests/linear64/evidence/more-tables-fe8u.json) · [快捷键](tests/linear64/evidence/keys-fe8u.json) · [商店](tests/linear64/evidence/shops-fe8u.json)

普通和高区各用一幅超过 0x3000 字节的双块图像验证图像写入器。第二块现在写入自己的指针槽。独立读取磁盘上的两个指针，将两块数据拼回并与输入逐字节比较。其他用例核对调色板、选择器双击回填、事件模板的小端指针、C 字符串窗口写入，并检查图像撤销和重做。[图像与资源指针](tests/linear64/evidence/resource-pointers-fe8u.json)

五个底版各从命令行运行四种双 ROM 指针比较，覆盖两个普通文件、两个扩展文件及两个混合方向。另用真正的 `--makeups` 生成 UPS，独立解析长度、异或段和三个 CRC，将五个原版分别重放为预期的 64 MiB 文件。[双 ROM 比较](tests/linear64/evidence/pointer-cli-fe8u.json) · [UPS 独立重放](tests/linear64/evidence/ups-cli-fe8u.json)

八种图像窗口从各版详细菜单直接打开。分别从原表及第一次、第二次迁移后的表选择记录，比较相同记录的预览尺寸和解码后的 ARGB 像素。涉及背景图、人像小图、道具图标、移动和待机单位、战斗背景、战斗地形及通用敌兵头像。通用敌兵头像的调色板指针数组在图像指针数组起点后 32 字节处，两张数组共同搬迁。道具图标另用窗口导出 16 × 16 的索引 PNG，再通过文件拖入事件导入修改后的 PNG；每次写回都独立编码 GBA 的 4 bpp 图块并比对整份 ROM。[图像窗口](tests/linear64/evidence/graphic-previews-fe8u.json) · [图标 PNG](tests/linear64/evidence/icon-png-fe8u.json)

通用图像工具按实际 ROM 长度搜寻图像、调色板及 TSA 的指针，并检查末尾完整四字节。每个底版分别在 32、40、64 MiB 副本中从窗口导出 16 色压缩图、双图块压缩图及 224 色压缩图。测试独立解码 PNG，逐字节核对主图、第二图块和调色板，原文件摘要保持一致。[通用图像导出](tests/linear64/evidence/graphics-dump-fe8u.json)

字符编码编辑器会在写入前检查改动后的 Huffman 树是否仍有可达终止符。五版低区和高区分别重建整套码字并与独立遍历比对，共核对 8,728 项。删除唯一终止符的五次写入都保留了撤销位置、修改标记和数据摘要。[字符编码与菜单](tests/linear64/evidence/more-tables-fe6j.json)

歌曲交换从实际命令行向两个目标歌曲槽导入同一段双轨测试曲。独立检查 MP2K 歌曲头、B2/B3 跳转、乐器重编号和两个槽共享的 16 字节波形。普通与高区分别验证，向歌曲 0 写入会被拒绝并保持目标文件不变。[歌曲交换](tests/linear64/evidence/song-exchange-fe8u.json)

完整反汇编导出在文件尾按剩余字节读取，按半字建立结构索引。64 MiB 文件的索引数组占 128 MiB。测试在普通及扩展工程放置 `MOV r0, #42` 和 `BX LR`，从导出的完整文本读回指令及地址，扩展工程的测试代码位于 `0x0B000400`。FE6J 这份扩展样本生成的列表大小为 839,522,354 字节。[完整导出](tests/linear64/evidence/disasm-fe6j.json)

每个底版的重建样本放置 16 个高区对象，其中 15 个改变了地址。歌曲表按原版 FE6J 的 621 个槽和其余各版的 1,000 个槽枚举。歌曲头的标准布局为 8 字节加各轨道的 4 字节入口。原优先级和修改优先级的两份头分别归并或搬迁，音色和轨道入口逐一核对。对照包括自定义章节地图、战斗地形、主头像、小头像、文本和两张表共用的调色板。十种冲突会保留原件和已有输出，包括未知引用、低区代码变化、部分重叠、LZ77 错误回溯、章节地图尺寸错误、战斗地形解压长度错误，主头像布局损坏、歌曲轨道数非法，以及未知的音色或轨道指针。发布失败及截断清单另有独立检查。每个冲突给出源字节区间，能够解析引用时列出实际目标；无法确定时报告 `undetermined`。在已经编辑并有重做历史的会话中，另行验证失败会保留内存内容、注释、脏标记、已有清单和 ROM，随后仍可重做先前的编辑。

实际 `FE8_FEB64_final.gba` 的首个重建冲突位于头像表第 1 项的调色板字段 `0x088ACBE8`。其目标已从原版的 `0x088AB524` 改为低区的 `0x08B6E6D4`，超出了当前重建器对变更表项的处理范围。与核对过的 FE8U 原版比较，前 16 MiB 中有 851,699 个不同字节，分布在 373 个 4 KiB 页。FEB 保留了原件和原有输出。mGBA 冷启动这份工程时，从另一表项 `0x088ACC34` 取到 `0x0A047F18`，逐字节核对了头像的 4100 字节。[实际项目重建与冷启动](tests/linear64/evidence/rebuild-fe8u.json)

### 词典、共享文本与字体

FE8J 和 FE8U 的词典主表、章节标题表、据点标题表各有 56、9、12 行。测试搬迁两次，每次重开后核对全部条目和 133 个不同文本编号的解码值。FE6J、FE7J 和 FE7U 的原版没有注册这三个入口。线性工程的文本编辑和批量翻译复用独占字节，两个编号共用同一地址、或一个编号指向另一段文字中间时，编辑会为新内容另行分配。测试在改写共享后缀、撤销及导入整段译文后逐项解码。

五版将物品及对白的完整原版字形库各搬迁两次。按 FE6J、FE7J、FE7U、FE8J、FE8U 计，每版去重后分别有 2,903、3,473、193、3,573、307 个字形记录。逐字符检查宽度及 64 字节像素，另把 PNG 导入新分配的高区，覆盖撤销、重做、保存、重开和第二张图片缺失时的回滚。[FE6J 读写](tests/linear64/evidence/io-fe6j.json) · [FE8U 读写](tests/linear64/evidence/io-fe8u.json)

游戏内字库另以原版对白作对照。每 30 帧采一次屏，直到第 600 帧，同时读取 EWRAM 中的对白。整库迁到高区后，同一对白在全部采样帧逐像素一致；只改高区字形的像素后，文字出现的采样帧有可测差异。FE7J 的字形变化首次出现在第 330 帧。[FE6J](tests/linear64/evidence/font-play-fe6j.json) · [FE7J](tests/linear64/evidence/font-play-fe7j.json) · [FE7U](tests/linear64/evidence/font-play-fe7u.json) · [FE8J](tests/linear64/evidence/font-play-fe8j.json) · [FE8U](tests/linear64/evidence/font-play-fe8u.json)

### 汉化补丁的专用字库

`FontZHForm` 把相邻中文字形间距固定为 0x54 字节。为核对这种布局，比对了三个实际汉化工程与对应干净底版。从两个候选根分别取覆盖 3,072 项的 258,008 字节，统计变化字节，并在整份 ROM 查找候选根的四字节小端总线地址。

| 实际汉化样本 | 游戏代码 | 两个候选根的文件偏移 | 每段相对原版的变化字节 |
| --- | --- | --- | ---: |
| 封印之剑 Superxyj 简中 | AFEJ | 0x58EF28、0x58EF54 | 744 |
| 烈火之剑 CGP 简中 | AE7J | 0xBC0698、0xBC06C4 | 734 |
| 无名英雄 20260712 汉化公测版 | BE8J | 0x577FF4、0x578020 | 1,748 |

三个样本都未检出直接指向上述候选根的完整总线地址。游戏仍可能通过寄存器加法、相对引用或不同字库引擎取字。上述静态比较无法确定这三个汉化引擎实际采用的字形地址，也无法据此安全重定位；此分支保留为待验收。五版原生字库的游戏画面对照见上节。[汉化样本指纹与区间摘要](tests/linear64/zh-layout-observations.json) · [复核脚本](tests/linear64/zh_layout_checks.py)

在狼组与火花天龙剑的三份日版汉化中，可以复现 FEB 的配对字库。原生指令从下表的指针槽装入基址。每个字符占 84 字节，对话字形在前，第二种字形位于同一记录的 +44。测试把字库从原址移至总线地址 `0x0A140000`，再从那里搬到 `0x0B140000`，保留原址内容，分别比较原址、高区、高低区各改同一个字，以及只改第二种字形。未改字时每个采样帧完全相同，高低区对同一字的修改也产生完全相同的画面。报告记录游戏、码表及模拟器的 SHA-256。[复现脚本](tests/linear64/zh_engine_checks.py)

| 游戏和场景 | 字库指针槽（总线） | 文本 ID、字符及码值 | 对照帧与变化像素 |
| --- | --- | --- | --- |
| 封印之剑，正常开始新游戏后的序章世界地图 | `0x08005714` | `0xA76`，“在” `92DE` | 第 1200 帧，48 个像素。[报告](tests/linear64/zh-evidence/zh-engine-fe6j.json) |
| 烈火之剑，游戏对白 | `0x080052F0` | `0x7CB`，“泥” `8DA8` | 第 600 帧，44 个像素。[报告](tests/linear64/zh-evidence/zh-engine-fe7j.json) |
| 圣魔之光石，游戏对白 | `0x08003C34` | `0x8C9`，“竟” `8A80` | 第 270 帧，53 个像素。[报告](tests/linear64/zh-evidence/zh-engine-fe8j.json) |

另用上游原版 FEB 的“中文（ZH_TBL）”字体窗口，查找同一字，增加一个单位字宽并点击写入。三次都能在游戏中看到变化，但也都改写了紧邻的另一字形头。原版窗口隐藏了单字 PNG 导入按钮，使用固定字库基址。上述画面对照只证明这些具体汉化引擎可以从高区取字。第三方 UTF-8、Anti-Huffman 等方案需要按各自引擎识别。[封印之剑原版编辑器](tests/linear64/zh-evidence/zh-original-editor-fe6j.json) · [烈火之剑原版编辑器](tests/linear64/zh-evidence/zh-original-editor-fe7j.json) · [圣魔之光石原版编辑器](tests/linear64/zh-evidence/zh-original-editor-fe8j.json)

新版 FEB 在“中文（ZH_TBL）”窗口中匹配每版原生选字代码的 16 字节指令，再从该代码的指针槽读取当前字库基址。单个字符的对白记录占 44 字节，物品记录占 40 字节。头部四字节依次记录图像宽度、高度、排版前进宽度和保留值，随后是连续的 2 bpp 像素。导入单字 PNG 时逐像素打包，并校验记录剩余容量。三份汉化各在普通容量和高区分别导入对白、物品 PNG，共 12 组。逐组核对预览、实际写入、整份 ROM 的撤销和重做，以及所有无关字节。对白字形另在游戏中确认变化，物品字形已验证到编辑器保存和游戏启动。三版各有七项边界回归，覆盖最后一条完整记录、非整字节的图像、非法字符、截断记录、无效指针、未知指令和窗口重绘期间的关闭操作。[测试脚本](tests/linear64/zh_editor_checks.py) · [FE8J 高区对白](tests/linear64/zh-evidence/zh-linear-dialogue-fe8j.json) · [FE8J 高区物品](tests/linear64/zh-evidence/zh-linear-item-fe8j.json) · [边界检查](tests/linear64/zh-evidence/zh-guards-fe8j.json)

#### 瓜群圣魔修改模板 v3.11（FE8U）

用户提供的模板大小为 18,739,392 字节，SHA-256 为 `648674e077c66428c69e0b3d7547d2a3294b7c5676b938e4505e42c0555ad5c9`。美版详细菜单中的“字体”打开 `FontForm`。文件偏移 `0x44D2` 的六字节指令为 `00 00 00 4B 18 47`，随后指向 Thumb 例程 `0x0815D49D`。FEB 将这种签名识别为 DrawUTF8。UTF-8 文本与字形使用不同的表。开场文本 ID `0x08DB` 的表项为 `0x891106C0`，去除 Anti-Huffman 标记后指向 `0x091106C0`。字形用 Unicode 低八位选桶，再沿 72 字节记录的链表查找。[测试脚本](tests/linear64/utf8_project_checks.py)

在字体窗口搜索“玛”，物品和对白的字形地址分别为 `0x0909FF98` 和 `0x09028F40`。测试用副本把两条记录先分别放在 `0x0A160000`、`0x0A160100`，另一组放在 `0x0B160000`、`0x0B160100`，并更新各自的前驱指针。对照组保留原始字宽 8 和 12；编辑组只把对白字宽从 12 改为 15。逐案核对整份输出、游戏读取的序章文本及“玛基维尔大陆”的画面。“fe8u不知名网友修改版”是本机另一个 UTF-8 改版，ROM 指纹和文本表项均与 v3.11 不同，已单独登记。[瓜群模板新版 FEB](tests/linear64/zh-evidence/utf8-gua-v311-fe8u.json) · [原版 FEB 普通容量对照](tests/linear64/zh-evidence/utf8-gua-upstream-fe8u.json) · [另一份 FE8U 改版](tests/linear64/zh-evidence/utf8-project-fe8u.json)

瓜群模板另做整库测试。保留两张低区桶表，把每个桶首和每条记录的后继指针更新到新址。第一遍由原址搬到 `0x0A140000` 起始的连续空间，第二遍从第一处搬到 `0x0B140000`。每一遍从磁盘读回，分别检查 7,005 个物品字符和 7,009 个对白字符的 FEB 查询结果、宽度与像素，并用 mGBA 比较 44 个序章采样帧。只把“玛”的对白字宽从 12 改为 15 时，变化出现在第 1020 至 1170 帧的六个采样画面。第 1170 帧变化 426 个像素，普通容量和高区结果相同。这项测试覆盖字库搬迁；全 ROM 重建对自定义 ASM 的处理另见“重建高区”。[整库报告](tests/linear64/zh-evidence/utf8-gua-banks-fe8u.json) · [复现脚本](tests/linear64/utf8_bank_checks.py)

用本机的瓜群模板复现实验时，先运行单字对照，再将同一份报告传给整库测试。渲染对照图写入 `--screens` 所指目录。

```powershell
$rom = 'G:/FE8/2汉化---圣魔之光石美版瓜群圣魔修改模板 v3.11.gba'
$mgba = 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe'
$feb = 'FEBuilderGBA/bin/Debug/FEBuilderGBA.exe'
python tests/linear64/utf8_project_checks.py --exe $feb --rom $rom --mgba $mgba --report gua-editor.json --screens gua-frames
python tests/linear64/utf8_bank_checks.py --exe $feb --rom $rom --mgba $mgba --reference gua-editor.json --report gua-banks.json
```

203b6740 版曾在缺少 Anti-Huffman 的 FE8U 40 MiB 副本上报告依赖安装失败，却仍然保存 ROM 并以 0 退出。b8093f8c 版在写入翻译文本、调整菜单和保存前检查这项依赖。一键翻译和命令行 `--translate --importfont` 拒绝时均以 1 退出。使用《圣魔之光石（美）现代版－固定成长》的隔离副本实测，两条失败路径都保留了 40 MiB 的原始字节。已有补丁的《火纹最终幻想汉化版》副本成功保存为 64 MiB，从指针槽 `0x0A124320` 能读回新文本地址 `0x0A800000`。

### 原游戏中的对白、主头像和音乐

对白用原版游戏事件加载。每版先独立解码 Huffman 流，在 EWRAM 中找到解码结果的前 32 字节，再逐帧比较采样画面。原址与高区的同一段对白在所有采样帧逐像素相同，改用另一段高区对白后画面发生变化。

主头像沿用同一段对白，将实际出现的人物图块先后放在 `0x0A037000`、`0x0B018000`。两个高区样本与原址的采样画面一致。只替换第二个高区位置的头像图块后，在同一帧测量变化的像素和边界。报告记录了人物编号、指针槽、图块长度、帧号和各组画面摘要。

音乐在 mGBA 中由游戏自己的 MP2K 驱动播放。FE6J 通过原生事件点曲，其余四版走开机流程。测试找到活动播放器的歌曲头，读取五个指定帧的 Direct Sound 混音缓冲。低区和高区同一首曲子的五份采样逐字节一致，高区改曲后采样发生变化。报告记录的是游戏混音数据。

| 底版 | 游戏对白 | 游戏主头像 | Direct Sound 混音 |
| --- | --- | --- | --- |
| FE6J | [帧与文本](tests/linear64/evidence/dialogue-fe6j.json) | [头像对照](tests/linear64/evidence/portrait-play-fe6j.json) | [曲目与采样](tests/linear64/evidence/music-fe6j.json) |
| FE7J | [帧与文本](tests/linear64/evidence/dialogue-fe7j.json) | [头像对照](tests/linear64/evidence/portrait-play-fe7j.json) | [曲目与采样](tests/linear64/evidence/music-fe7j.json) |
| FE7U | [帧与文本](tests/linear64/evidence/dialogue-fe7u.json) | [头像对照](tests/linear64/evidence/portrait-play-fe7u.json) | [曲目与采样](tests/linear64/evidence/music-fe7u.json) |
| FE8J | [帧与文本](tests/linear64/evidence/dialogue-fe8j.json) | [头像对照](tests/linear64/evidence/portrait-play-fe8j.json) | [曲目与采样](tests/linear64/evidence/music-fe8j.json) |
| FE8U | [帧与文本](tests/linear64/evidence/dialogue-fe8u.json) | [头像对照](tests/linear64/evidence/portrait-play-fe8u.json) | [曲目与采样](tests/linear64/evidence/music-fe8u.json) |

原生事件另有 14 组脚本布局。测试先用 FEB 的事件文本编译器写入脚本，重新反汇编各条命令并逐字节核对磁盘文件，再由 mGBA 运行原游戏的事件引擎。FE8J/U 的两层事件调用从高区进入低区子事件再进入高区，交换地址并修改内层行为后，RAM 标记由 27 变为 23。FE7J/U 的两次顺序调用验证了相同的返回顺序；额外构造的两层 CALL 在全低区与混合布局均留下中间值 6。FE6J 使用该版事件原有的 Thumb 子程序调用来验证低区和高区之间的返回。[FE6J](tests/linear64/evidence/event-flow-fe6j.json) · [FE7U](tests/linear64/evidence/event-flow-fe7u.json) · [FE8U](tests/linear64/evidence/event-flow-fe8u.json)

F5 用各版原游戏的 GAMECTRL 和原生事件分派函数运行高区脚本，核对 FEB 的 Proc 树、事件地址、运行行和两类 RAM 的写回。事件从 `0x0A012000` 开始，各版报告记录采样时的实际执行行。关闭实例后，调试器报告断开；打开第二个工程并再次 F5，五版都读取到第二个工程专有的 `0x0A019000`。单位窗用受控的 RAM 选择指向高区的原版人物记录，逐像素核对头像并检查姓名，最后恢复选择。GDB 用匹配的 ELF 按函数名 `arm_fn` 和 `thumb_fn` 设置硬件断点，并检查指令、状态位和返回地址。完整游戏流程及各编辑入口的验收范围见下方逐入口矩阵。

实际工程另从 FE8 详细菜单点击 Ctrl+F5 对应的调试项，检查 GDB 监听端口属于 FEB 登记的子进程。用户的《明日的黄金国度》在隔离副本中扩至 40 MiB；已有高区头像的 FE8U 工程保持 64 MiB。两次调试都在原游戏入口 `0x080000C0` 命中硬件断点，撤断后单步到 `0x080000C4`。GDB 读回的入口指令、卡带头，以及头像工程的指针槽和高区 4100 字节都与磁盘一致。两次都用从独立 FE8U 反汇编工程的 `src/crt0.s` 重建的局部 ELF，按函数名 `crt0` 设置硬件断点。可执行段 `[0x080000C0, 0x08000228)` 共 360 字节，已在干净底版、这两个工程和两次模拟器读回中逐字节核对。该 ELF 给出原版启动与中断单元的符号。改版新增函数需要各自的构建符号。[明日的黄金国度](tests/linear64/evidence/project-gdb.json) · [64 MiB 头像工程](tests/linear64/evidence/portrait-project-gdb.json)

有匹配的工程 ELF 时，可在完整套件命令追加 `--project-elf D:/build/project.elf` 或 `--portrait-elf D:/build/portrait.elf`。测试会先比对 ELF 中映射到卡带的可执行代码段与 ROM 的相应字节，再交给 GDB。每份报告分别记录 ELF 摘要和匹配区间。

可用与原版 SHA-1 匹配的 FE8U 反汇编工程复现启动单元。以下命令中四个路径均由调用者指定。生成后，将同一 ELF 的路径传给上面的两个参数，即可复现两份实际工程的断点验收。

```powershell
python tests/linear64/stock_startup_symbols.py --source D:/src/fireemblem8u --arm-bin C:/devkitPro/devkitARM/bin --original D:/fixtures/FE8U.gba --output D:/build/fe8u-startup.elf
```

## 交付包与证据核对

203b6740 版发布审计校验 139 份五底版与工程报告，以及同一程序的 12 份汉化字形编辑报告、3 份字形边界报告、2 份 FE8U UTF-8 工程报告和 1 份瓜群模板整库搬迁报告，并核对三份独立的日版汉化游戏画面对照及瓜群模板的上游 FEB 对照。审计还校验五个干净底版的 SHA-256、FEB 与 EA 的构建身份、mGBA 的一致性，以及便携包摘要。每个底版另保留两份上游对照报告。主要计数为 75 次重定位、50 项冲突回滚、334 次菜单写入、2 次受保护字段拒绝、30 次快捷键写入、20 次商店写入、22 次 AI 操作数回填、20 次双 ROM 指针对照和 20 次歌曲导入。40 个「底版 × 图像窗体」组合产生 240 张预览对照，另有 15 次 PNG 往返、10 份完整反汇编导出及 14 组事件布局。

```powershell
python tests/linear64/audit_release.py --reports tests/linear64/evidence --zh-reports tests/linear64/zh-evidence --exe D:/FEB-203b6740/FEBuilderGBA.exe --package dist/FEBuilderGBA64-Windows-x86-203b6740.zip
python tests/linear64/inventory.py --routes --runtime --check
```

逐入口矩阵共有 3,787 行。五列中分别有 3,133、3,125、3,112、3,096、3,081 个单元标为 `unverified`。这些单元也含尚未判定地区适用性的控件，不能用来计算功能通过率。当前仍需核对更多编辑与导入入口、受限地址字段、未建模的资源引用及装有自定义引擎的工程。
