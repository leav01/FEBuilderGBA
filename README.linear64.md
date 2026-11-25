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

五个底版的普通容量 FELint 已分别在上游基线和本分支运行。FE6J 为 8 MiB，其余四版为 16 MiB。每个报告记录实际运行的 EXE、输入 ROM 的摘要及原件完整性。测试 ROM 单独保存在本机，Git 只收录指纹、测试代码和结果。[五底版指纹](tests/linear64/fixtures.json) · [实测报告](tests/linear64/evidence)

入口索引由 `inventory.py` 从三套主窗体、简易菜单及其图像子菜单的 Designer 事件绑定和 `Program.ProcCommandLine` 生成。执行 `python tests/linear64/inventory.py` 会按当前源码重建索引。行号用于定位源码，底版候选范围来自各窗体；子窗体、动态分支、逐底版适用性及运行结果需在后续核对。[入口索引](tests/linear64/coverage.json)

运行 `python tests/linear64/inventory.py --routes --check` 可以用 .NET 7 SDK 的 Roslyn 复核根菜单。609 行记录覆盖 566 个绑定，显示处理器、调用目标以及各版可静态判定的条件。未求值的条件需要实际运行。[五底版根菜单路由](tests/linear64/root-routes.csv)

工程级清单另列出 325 对编译进工程的 Designer 与实现文件，含 2,836 处显式事件绑定，以及 1,152 个能定位到具体源码类型的 `JumpForm` 调用位置。CSV 的每行可按文件和行号回到源码；每个入口在不同底版上的实际操作结果需另行验证。[控件事件](tests/linear64/form-events.csv) · [窗体跳转](tests/linear64/form-links.csv)

## 使用线性扩展工程

打开超过 32 MiB 且不超过 64 MiB 的 GBA 文件后，详细菜单标题显示 `Linear64` 和原始字节数。文件偏移 `0x02000000` 对应总线地址 `0x0A000000`，最后一个可用字节位于 `0x0BFFFFFF`。保存、另存及 F5 测试副本均输出 67,108,864 字节，新增尾部填充 `FF`。普通容量工程沿用原输出长度。

从较短的线性工程保存后，FEB 会在 ROM 旁创建 `<文件名>.feb64` 目录，以 SHA-256 记录本编辑器可以继续分配的尾部。移动工程时可一并移动这个目录。缺少匹配记录时，现有字节仍可读取和原位编辑，自动分配会保护来源未知的区域，包括连续的 `00` 和 `FF`。

在选项中把第一个模拟器设为支持线性映射和 Lua 脚本的 mGBA。本机验证的路径是 `D:/Program Files/mGBA/rom64-netlink9/mGBA.exe`。F5 使用当前会话生成副本，FEB 的模拟器内存窗口通过运行实例的脚本读取 Proc、事件和 RAM。第二个模拟器选同一程序并将参数留空时，Ctrl+F5 会开启 GDB 服务。使用 ARM GDB 加载该 ROM 对应的 ELF，连接 `target remote 127.0.0.1:2345`。测试脚本会先验证监听端口属于此次启动的 mGBA 进程。[F5 实测](tests/linear64/evidence/ram-fe8u.json) · [高区 ARM/Thumb 断点实测](tests/linear64/evidence/debug-fe8u.json)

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

在「ROM 重建」中选取与工程地区相符的干净底版。线性重建器用整个文件的 SHA-256 确认底版，从原版文本表、头像表和章节设置中的地图编号追踪引用。可搬迁的对象包括标准 16 色调色板、Huffman 文本、主头像、小头像、章节地形图和战斗地形。FE6J、FE7U 的主头像按原版 LZ77 流校验，FE7J、FE8J、FE8U 的主头像按原版四字节头和 4096 字节图块校验。FE6 的小头像使用原始图块，FE7 和 FE8 使用 LZ77。重建器会校验每个压缩标记的长度和回溯距离，并检查地图宽高与图块数量是否相符。自定义小头像、地图、调色板和文本都可以迁入此前释放的同类资源位置。共享表项会一起更新。

战斗地形按五版指纹中的 66/106/106/115/115 个表项解析；每个图块流解压为 4096 字节，调色板占 32 字节。战斗地形与头像共用调色板时，两张表同时重定位。

现有空白区域保持原样。重建只回收已识别且全部引用都可追踪的旧位置。低区出现其他改动、高区出现未归类数据、两个对象部分重叠或来源类型冲突时，FEB 会报告冲突地址并保留输入和已有输出。这项约束会挡住许多装有自定义 ASM、事件或字库的实际改版。常规保存、原位编辑和运行各自使用原有入口。

命令行可显式选择原版。成功后生成同目录的 `project.R.gba` 和 `project.R.rebuild`。清单包含相对干净底版的差异、分配边界及校验值，重放只需清单和匹配的底版。可以从 FEB 的打开对话框直接打开清单，也可指定输出文件重放。

```powershell
& $feb '--rom=D:/ROMs/project.gba' --rebuild '--original=D:/ROMs/FE8U.gba'
& $feb '--rom=D:/ROMs/FE8U.gba' --rebuild '--apply-rebuild=D:/ROMs/project.R.rebuild' '--output=D:/ROMs/replayed.gba'
```

五底版用例从原版构造带真实资源的 64 MiB 工程，比较全部 67,108,864 个输出字节，并用独立进程重放清单、运行 FELint 和 mGBA。模拟器从更新后的表项取出 32 个调色板字节，并比较重建前后同一启动帧的像素。测试还会注入未知高区引用、低区代码变化、重叠资源、截断清单以及输出发布失败。这些用例覆盖启动和指定资源，逐章游戏过程另行验收。[逐底版报告](tests/linear64/evidence)

近满 32 MiB 工程通过完整指针字段分配数据时，FEB 先确认扩容，再更新原数据与指针。批处理可传 `--allow-linear64`。五底版另有地图、小头像、歌曲头及章节结束事件的两次搬迁对照，分别逐字节比较解压地图、像素、MIDI 导出和反汇编后的事件指令。`--lint --lint-details` 可查看具体错误类型和地址。

BIN 和 EA 代码补丁的安装入口会在扩展工程上先确认兼容性未知的风险。批处理可用 `--allow-unknown-linear64-patch` 明确同意这项操作。丢弃一项尚未提交的补丁编辑会恢复该项记录的字节、长度与保存状态，并保留之前的重做历史。Thumb 短跳以 PC+4 为基准，B 的可表示位移是 −2048 至 +2046 字节，BL 是 −4194304 至 +4194302 字节。BIN 补丁的寄存器跳板支持完整高区地址。超距的直接跳转报告错误并进入本次补丁的回滚路径。父子 BIN 安装与必需依赖替换共用一条撤销记录。逐版测试在旧依赖已卸载、主补丁已重装时让必需的新依赖拒绝安装，核对整份 ROM、长度、保存标志、既有重做记录及符号注释。线性工程的卸载器保留输入末尾的连续零字节。任意第三方补丁的自有寻址和外部链接符号仍按项目验收。

线性工程写入高区需要支持 `--maximum-size` 的 ColorzCore。FEB 调用它时传入 `--maximum-size:04000000`。本机原有的旧核心会在 `ORG 0x02012004` 处报错。仓库中的准备脚本可以从 ColorzCore 源码和已有的 Event Assembler 资源包生成独立工具目录。默认输出在 FEB 程序旁的 `tools/EventAssembler64`。EA 选项留空时，扩展工程自动使用该目录。如果已有自定义 EA 路径，需要选取适配版本。测试所用引擎源码为提交 `7a3d18b341bc606af93bae936b29d5100df9a4ac`。[准备脚本](tools/prepare-linear64-ea.ps1) · [引擎源码](https://github.com/laqieer/ColorzCore/tree/7a3d18b341bc606af93bae936b29d5100df9a4ac)

```powershell
.\tools\prepare-linear64-ea.ps1 -EngineSource D:/src/ColorzCore -EventAssemblerPackage D:/tools/EventAssembler
```

五底版套件可用 `tests/linear64/verify.py` 一次运行。将五个已核对的原版按 `FE6J.gba`、`FE7J.gba`、`FE7U.gba`、`FE8J.gba`、`FE8U.gba` 命名，放在同一目录。指定真实 FE8 项目、已有高区头像的 FE8U 样本及模拟器路径。

```powershell
python tests/linear64/verify.py --exe $feb --fixtures D:/ROMs --project D:/ROMs/project.gba --portrait-rom D:/ROMs/FE8_FEB64_final.gba --mgba 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe' --arm-bin C:/devkitPro/devkitARM/bin --sevenzip 'D:/Program Files/7-Zip/7z.exe' --ea FEBuilderGBA/bin/Debug/tools/EventAssembler64/ColorzCore.exe --reports tests/linear64/evidence
```

## 五底版验收记录

本次交付的 WinForms 程序 SHA-256 为 `6c1be541b336115410ad0df9d6735a0b0b33d51ccd73262a6fd4b7ea6396da5b`，配套 ColorzCore 为 `40559bb1a9671c46ddf070398806dab9edefd41c56a35934568bbbfdbe3f16d2`。重建报告记录每个对象的原址、目标、大小和引用数。归档用例需要 Python 的 pywin32，测试程序只向自己的 WinForms 对话框发送选择。

| 底版 | 高区重建与回滚 | 保存、资源与外部补丁 | 7z 编辑及保存对话框 | 游戏内 Proc 与 RAM | ARM/Thumb 断点 | 五类菜单 |
| --- | --- | --- | --- | --- | --- | --- |
| FE6J | [重建](tests/linear64/evidence/rebuild-fe6j.json) | [读写](tests/linear64/evidence/io-fe6j.json) | [归档](tests/linear64/evidence/archive-fe6j.json) | [F5](tests/linear64/evidence/ram-fe6j.json) | [GDB](tests/linear64/evidence/debug-fe6j.json) | [写入与重开](tests/linear64/evidence/menus-fe6j.json) |
| FE7J | [重建](tests/linear64/evidence/rebuild-fe7j.json) | [读写](tests/linear64/evidence/io-fe7j.json) | [归档](tests/linear64/evidence/archive-fe7j.json) | [F5](tests/linear64/evidence/ram-fe7j.json) | [GDB](tests/linear64/evidence/debug-fe7j.json) | [写入与重开](tests/linear64/evidence/menus-fe7j.json) |
| FE7U | [重建](tests/linear64/evidence/rebuild-fe7u.json) | [读写](tests/linear64/evidence/io-fe7u.json) | [归档](tests/linear64/evidence/archive-fe7u.json) | [F5](tests/linear64/evidence/ram-fe7u.json) | [GDB](tests/linear64/evidence/debug-fe7u.json) | [写入与重开](tests/linear64/evidence/menus-fe7u.json) |
| FE8J | [重建](tests/linear64/evidence/rebuild-fe8j.json) | [读写](tests/linear64/evidence/io-fe8j.json) | [归档](tests/linear64/evidence/archive-fe8j.json) | [F5](tests/linear64/evidence/ram-fe8j.json) | [GDB](tests/linear64/evidence/debug-fe8j.json) | [写入与重开](tests/linear64/evidence/menus-fe8j.json) |
| FE8U | [重建及真实改版](tests/linear64/evidence/rebuild-fe8u.json) | [读写及真实头像](tests/linear64/evidence/io-fe8u.json) | [归档](tests/linear64/evidence/archive-fe8u.json) | [F5 和游戏事件](tests/linear64/evidence/ram-fe8u.json) | [GDB](tests/linear64/evidence/debug-fe8u.json) | [写入与重开](tests/linear64/evidence/menus-fe8u.json) |

五版均通过简易菜单的真实按钮打开人物、职业、道具、歌曲及章节设置，分别使用普通底版和将这五张表移入高区的 64 MiB 副本。50 次写入均点击窗体自己的写入按钮，另起进程打开已保存的 ROM，从同一编辑器读回记录数、所选字段并独立核对磁盘字节。FE6 人物编辑器按原版行为跳过编号零。

每个底版的重建样本放置 14 个高区对象，其中 13 个改变了地址。对照包括自定义章节地图、战斗地形、主头像、小头像、文本和两张表共用的调色板。七种冲突会保留原件和已有输出，包括未知引用、低区代码变化、部分重叠、LZ77 错误回溯、章节地图尺寸错误、战斗地形解压长度错误，以及主头像布局损坏。发布失败及截断清单另有独立检查。

实际 `FE8_FEB64_final.gba` 的首个重建冲突位于头像表第 1 项的调色板字段 `0x088ACBE8`。其目标已从原版的 `0x088AB524` 改为低区的 `0x08B6E6D4`，超出了当前重建器对变更表项的处理范围。与核对过的 FE8U 原版比较，前 16 MiB 中有 851,699 个不同字节，分布在 373 个 4 KiB 页。FEB 保留了原件和原有输出。mGBA 冷启动这份工程时，从另一表项 `0x088ACC34` 取到 `0x0A047F18`，逐字节核对了头像的 4100 字节。[实际项目重建与冷启动](tests/linear64/evidence/rebuild-fe8u.json)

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

F5 用各版原游戏的 GAMECTRL 和原生事件分派函数运行高区脚本，核对 FEB 的 Proc 树、事件地址、运行行和两类 RAM 的写回。事件从 `0x0A012000` 开始，各版报告记录采样时的实际执行行。关闭实例后，调试器报告断开；打开第二个工程并再次 F5，五版都读取到第二个工程专有的 `0x0A019000`。单位窗用受控的 RAM 选择指向高区的原版人物记录，逐像素核对头像并检查姓名，最后恢复选择。GDB 用带 ELF 的测试函数检查指令、状态位和返回地址。真实项目的链接符号、完整游戏流程，以及每个编辑入口的运行结果仍按规划独立验收。
