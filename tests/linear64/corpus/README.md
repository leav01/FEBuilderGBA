# 两个本地收藏的 64 MiB 验证

2026-11-25，使用 Windows x86 版 FEBuilderGBA（产品源码 `cf53cf15`）和 mGBA `rom64-netlink9`，验证 `F:\BaiduNetdiskDownload\M919\火焰纹章` 与 `G:\FE8` 下的 GBA ROM。所有编辑和启动都在临时副本进行。目录清单、两个可玩示例和截图位于本机 `F:\game_main\FE8Patch\test-results\feb64-corpus-qa`。Git 中收录校验值、测试程序和观测结果。

## 样本与结果

两个目录分别有 232 和 305 个散装 GBA 文件。检查 140 个压缩包，一级目录共有 82 个 GBA 文件名，其中 64 项进入候选；有 1 个容器无法读取。散装文件与归档候选按内容合并后，共 480 个不同映像。

**423 个改版通过正常打开与 64 MiB 保存重开；423 个通过 mGBA 启动帧和末四字节读回对照。** 422 个在采样时匹配到游戏自身的活动 Proc 及其高区脚本指令，284 个的两个普查采样中出现了多于两种颜色。额外有 20 个改版验证了两个高区位置和六个启动采样帧。

| 跳过原因 | 去重数量 |
|---|---:|
| 保护标记或伴存保护码 | 5 |
| 底版或容量不适用 | 8 |
| 普通打开或两项编辑数据无法核实 | 44 |

有 165 个样本在高区重读了带标记的未压缩文本，258 个重读了 Huffman 文本。

[逐 ROM 清单](projects.csv) 按 SHA-256 去重。一个改版的不同修订分别计数，同一 ROM 在不同目录或压缩包中出现时合并。独立检查读取过的压缩包内第一层目录。受保护或需密码的内容、标明加密的文件、与保护码伴存的副本，以及常规打开或必要资源读取失败的文件均跳过。跳过原因不能用于断定某个 ROM 加密。[汇总](summary.json) · [逐帧与编辑器记录（GZip JSON）](receipts.json.gz)

| 底版 | 编辑器通过 | 观测到活动 Proc 的高区指令 |
|---|---:|---:|
| FE6 日版 | 22 | 22 |
| FE7 日版 | 22 | 22 |
| FE7 美版 | 36 | 36 |
| FE8 日版 | 200 | 199 |
| FE8 美版 | 143 | 143 |

《苍炎7角色定制版_FEBuilder兼容测试》另延长至第 1800 帧，原容量与 64 MiB 版本的 30 个采样画面均一致，末四字节均可正确区分高、低窗口。两个版本在这些帧均未定位到活动 GAMECTRL，因此该样本只计入编辑、启动画面及末地址验证。

## 编辑器如何验证

1. 将一份副本交给普通打开入口 `MainFormUtil.Open`，不传强制底版。通过人物和道具编辑器的 API 读取记录与名称，渲染实际物品图标。这些调用也用于对照打开后的数据。
2. 用原容量保存，检查保存长度和逐字节内容。另生成至少 40 MiB 的副本，再次打开并比较同一组编辑结果。对可以跟踪的文本指针，将它引用的最多 4 KiB 数据复制到新分配的测试区域；通常使用总线 `0x0A450000`，保留压缩类型标记。
3. 用 FEB 另存，检查 67,108,864 个输出字节，含新尾部的 `FF`。重新用 FEB 打开这份恰好 64 MiB 的输出，再核对文本、资源和高区指针。源文件及隔离输入的 SHA-256 与入场记录一致。

## 游戏如何验证

用 mGBA 分别启动原文件的隔离副本和同一工程经 FEB 保存的 64 MiB 副本。普查在第 60、120 帧对照屏幕像素。识别到原生 GAMECTRL 脚本位置时，把脚本移到总线 `0x0BFFE000`，并更新可识别的起始与查询指针。在每个采样帧从游戏 RAM 找到活动 Proc，同时比较脚本地址、当前指令相对偏移以及截图。这里观察的是 FE 的游戏脚本解释器。文件最后四字节位于 `0x0BFFFFFC`，额外读取同一低 25 位对应的 `0x09FFFFFC`，核对两个窗口可区分。

深入对照保留原始容量，并把 GAMECTRL 分别放在 `0x0A140000` 和 `0x0BFFE000`。第 60、120、180、240、300、360 帧各采样一次。这些结果覆盖启动阶段。两个已安装中文字体补丁的工程另从正常新游戏推进到序章，验证实际可见的编辑效果。

| 实际 ROM / 隔离副本 | 操作和结果 |
| --- | --- |
| FE7U《马修的噩梦》 | 原文件 33,554,808 字节。64 MiB 副本第 360 帧读到游戏脚本当前指令 `0x0BFFE128`，六个采样帧均与原版一致。 |
| FE8J《绯红之章上部完结版》 | 原文件 33,555,056 字节。64 MiB 副本第 360 帧读到 `0x0BFFE168`，六个采样帧均与原版一致。 |
| FE8U《神圣三重奏·最终之战（全汉化）》 | 搜索序章文本 `0x08DB` 中的“玛”，把对白字形移至 `0x0B160100`，用实际字体窗口将字宽从 12 改为 15。第 1320 帧有 895 个像素变化，结果与普通容量下相同修改逐帧一致。 |
| FE8U《大师任务汉化版 v1.0》 | 同样核对原容量、64 MiB 低区及两处高区；高区改字后，第 900 帧实测 145 个像素变化。 |

## 本版修复

《圣魔之光石（美）现代版－固定成长》的 40 MiB 副本未安装 Anti-Huffman。旧程序在 `--translate` 自动补丁安装失败后仍写入并返回 0。修复版在同一副本上返回 1；文件长度、完整摘要和已有指针都保留，工程目录未产生新文件。`--translate --importfont` 同样验证了失败出口。已有解码补丁的《火纹最终幻想汉化版》副本正常完成离线翻译，将字段 `0x0A124320` 指向 `0x0A800000` 的新字符串，保存结果为恰好 64 MiB。[修复前后四组结果](translate.json)

两份可玩示例还分别从 FEB 详细菜单打开 Ctrl+F5。GDB 于原游戏入口 `0x080000C0` 命中硬件断点并单步，读取 `0x0BFFE000` 的 1000 和 1064 字节脚本、所有已更新的引用槽及 `0x0BFFFFFC` 的末四字节，均与对应 64 MiB 文件一致。

本轮另验证了修复版便携包在空目录下的编辑写入、重开、F5 内存和 Ctrl+F5 高区 ARM/Thumb 断点。此前 139 份完整五底版报告对应 `203b6740` 版；本页报告对应 `b8093f8c` 版。[本版便携包验收](portable.json)

## 复现

在仓库根目录运行下列 PowerShell 命令。索引与临时样本需要一个可写的独立目录。批量程序在首次运行时构建 x86 测试宿主。单个样本可以在逐 ROM 清单中按 SHA-256 查找。

```powershell
$qa = 'F:/game_main/FE8Patch/test-results/feb64-corpus-repeat'
$feb = 'FEBuilderGBA/bin/Debug/FEBuilderGBA.exe'
$mgba = 'D:/Program Files/mGBA/rom64-netlink9/mGBA.exe'
python tests/linear64/corpus_index.py --root 'F:/BaiduNetdiskDownload/M919/火焰纹章' --root 'G:/FE8' --sevenzip 'D:/Program Files/7-Zip/7z.exe' --output $qa
python tests/linear64/corpus_checks.py --index "$qa/index.json" --archives "$qa/archives.json" --exe $feb --runner "$qa/CorpusProbe.exe" --reports "$qa/final"
python tests/linear64/corpus_native_checks.py --index "$qa/index.json" --archives "$qa/archives.json" --admitted "$qa/final" --exe $feb --runner "$qa/CorpusProbe.exe" --mgba $mgba --reports "$qa/native-all" --all --frames 120
```
