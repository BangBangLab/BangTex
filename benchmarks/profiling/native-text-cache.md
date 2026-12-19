# 在同一字体实例内复用短词塑形结果

基线包含[单向节点直接写入](native-text-pack.md)。在本机普通 PDF 管道里，40,000 组重复短词少用 288 ms，字体度量压力用例少用 77 ms，长段落少用 36 ms。真实文档中，AMS 手册三轮合计少用 34 ms，IEEE 论文示例两轮合计多用 4 ms。重复文本比例和塑形在总开销中所占的份额都会影响收益。

## 何时可以复用

* [XeTeX_ext.c](../../source/texk/web2c/xetexdir/XeTeX_ext.c) 仍先按现有规则确定方向。仅单向、无额外字距、完整节点文本进入候选路径。混合方向段所需的上下文可能超过当前段，继续按原方式处理。
* [XeTeXLayoutInterface.cpp](../../source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp) 将缓存挂在具体布局引擎上，字号、字体文件与面索引、语言、脚本、特性、伸展和倾斜已由该实例固定。只允许水平排版、唯一请求的塑形器为 OpenType 且实际也使用 OpenType 的节点。Graphite、多候选塑形器和竖排绕过缓存。
* UTF-16 长度和字形数都限制为 1 到 12。散列只选槽位，必须逐字节比较全文、长度和本次方向。HarfBuzz 缓冲区上一次的脚本会影响下一次 `getDefaultDirection`，所以只有当前脚本和该结果产生后的脚本相同才允许命中。命中不会改变可见的脚本或塑形器状态。较长、空白结果或任何不符合条件的节点走正常塑形。
* 每个活跃布局实例在第 32 个符合输入条件的请求时尝试分配 128 个直接映射槽位。当前 x86-64 ABI 下每槽 156 字节，合计约 19.5 KiB。分配失败自动走原路径。实例销毁时释放，不持久化到磁盘。选择这些阈值是为了限制单实例开销，尚未对它们做全局寻优。
* 缓存只保存未调整的宽度和打包后的字形与坐标。命中时为节点单独分配并复制数据，后续两端对齐、复制或释放不会修改缓存。高度和深度继续按当前度量模式计算。中途改动 `\XeTeXuseglyphmetrics` 无需清缓存。

## 对照结果

AMD EPYC 7763，GCC 13.3.0，`-O2`，同一份私有 gzip 格式。XDV 绑核 22，普通 PDF 绑核 22、23，上游示例绑核 24、25。不同组在独立 CPU 上有重叠执行。每版预热一次，随后交替 AB、BA 共六对。时间为完整命令墙钟中位数，含启动和加载。上游示例每轮生成 PDF，AMS、IEEE 和 LaTeX 类设计文档分别执行三、二、三轮，表中为每次任务各轮用时之和的中位数。每轮 XDV 或 PDF 及 aux 都与基线逐字节相同。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| short-words | XDV | 1028.34 | 744.14 | 27.64% | 6/6 |
| font-metrics | XDV | 849.55 | 768.78 | 9.51% | 6/6 |
| long-paragraphs | XDV | 509.44 | 468.45 | 8.04% | 6/6 |
| paragraph-breaks | XDV | 403.91 | 382.21 | 5.37% | 6/6 |
| mixed-bidi | XDV | 489.13 | 485.76 | 0.69% | 5/6 |
| cjk-paragraphs | XDV | 668.69 | 664.67 | 0.60% | 5/6 |
| short-words | PDF | 1258.49 | 970.26 | 22.90% | 6/6 |
| font-metrics | PDF | 1066.22 | 989.06 | 7.24% | 6/6 |
| long-paragraphs | PDF | 724.06 | 688.35 | 4.93% | 5/6 |
| paragraph-breaks | PDF | 654.01 | 626.61 | 4.19% | 5/6 |
| ams-guide | PDF | 2653.65 | 2619.44 | 1.29% | 5/6 |
| ieee-paper | PDF | 1131.27 | 1135.09 | -0.34% | 2/6 |
| class-design | PDF | 1844.98 | 1835.17 | 0.53% | 5/6 |

分别保留了 [XDV](native-text-cache-xdv.json)、[单轮 PDF](native-text-cache-pdf.json) 和[上游多轮 PDF](native-text-cache-docs.json) 的逐轮样本、CPU、RSS、输入输出和引擎摘要。数字适用于当前 GCC 版，不能视为 PGO/BOLT 发布版的结论。

### 归因和退化排查

在独立构建中以 GNU ld 的 `--wrap=hb_shape_plan_execute` 统计调用次数，另编译一份把 `layoutPackedRun` 中的槽位选择固定为 NULL 的布局对象作对照。按每个项目的实际轮次各运行一次 XDV，两侧字节一致。探针没有参与上表计时。[调用次数](native-text-cache-calls.json)显示，重复短词从 200,010 次降到 45 次，字体度量从 144,017 降到 36,893 次，长段落从 101,955 降到 63,063 次。中文段落从 17,664 降到 10,339 次，整轮只省 0.60%。这里记录的是调用数，不能用作墙钟提速率。

[初版试验](native-text-cache-preliminary.json)里 `class-design` 慢 2.16%，六对均慢。检查发现该项目三轮只有三次塑形，缓存门槛都没有达到，改后样本标准差约 50 ms，超过了 39 ms 的中位数差。整理空结果返回值和预热判断后重新测量，改后快 0.53%。这不能证明优化了该项目。另一次布局正确性检查中，`glyph-depth` 和 `rtl-reentry` 分别慢 4.20% 和 2.82%，当时每个用例仅测两对。单独[复测六对](native-text-cache-repeat.json)后仍分别慢 4.62、2.18 ms，幅度缩小为 1.41% 和 0.67%，未能证明这些短文档会受益。

## 正确性与已知问题

* Web2C 的 `make check` 通过 114 项（96 + 16 + 2），无跳过。[新测试](../../source/texk/web2c/xetexdir/tests/native-runs.tex)使用同槽位的 `Aa` 和 `BB`，检查冲突替换、不同字号、开关连字、切换度量模式、盒子复制。把[坐标测试](native_positions.tex)重复 48 轮以越过缓存预热门槛。
* 除计时用例，另以 `--mode xdv --pairs 2` 检查 `glyph-transforms shaping-isolation graphite-shaping font-scale rtl-reentry feature-reentry glyph-depth font-switches japanese-korean math-layout paragraph-feedback box-feedback`。全部匹配。
* GCC ASan 和 UBSan 针对改动的两个布局编译单元插桩，关闭泄漏检查并设置遇错停止，在 `glyph-transforms rtl-reentry feature-reentry font-switches paragraph-breaks` 上无报告。打开 LSan 并用 `fast_unwind_on_malloc=0` 检查 `native-runs` 时，基线和本版都报告了 126 字节直接泄漏。96 字节来自 `XeTeXFontMgr::getOpSize`，30 字节来自加载三份字体时临时测量空格所用的字形信息。未发现新增缓存对象的泄漏。该问题单独跟进。

## 复跑

在[上一轮](native-text-pack.md)的基线上保留 `$BEFORE` 及其同目录驱动，按 [INSTALL](../../INSTALL) 准备私有格式，并用当前源码构建 `build/bangtex`。下列命令使用 Bash，可按本机可用 CPU 修改亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
pair=(python3 -B benchmarks/profiling/native_text.py --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt)
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-cache-xdv.json \
  short-words font-metrics long-paragraphs paragraph-breaks mixed-bidi cjk-paragraphs
taskset -c 22,23 "${pair[@]}" --mode pdf --output build/native-cache-pdf.json \
  short-words font-metrics long-paragraphs paragraph-breaks
taskset -c 24,25 "${pair[@]}" --mode pdf --output build/native-cache-docs.json \
  ams-guide ieee-paper class-design
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-cache-repeat.json \
  glyph-depth rtl-reentry feature-reentry
```
