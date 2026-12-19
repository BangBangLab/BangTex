# 按索引查询 OpenType 标签

[临时节点检查](native-text-lifetime.md)中，12 个试验盒子暴露了 592 字节脚本和特性枚举泄漏。进一步用 Latin Modern Roman 10 Regular 枚举全部脚本、语言和特性，旧版 LSan 报告 459 次分配共 25,016 字节。改后此项无泄漏报告。常规论文中这些查询很少，主要收益是限制反复查询时的内存占用。

## 改动与兼容性

[布局接口](../../source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp)原来为一次计数或按索引读取一个标签而分配整张表。现在直接取数量，或在检查索引后要求 HarfBuzz 写出一个标签。查找用于枚举语言的脚本时，每次读至多 16 个标签到栈上，仍按文件顺序查找。

有三处需要保留历史行为。首先，旧代码第二个脚本数组按 GPOS 表容量分配，实际仍从 GSUB 填充。HarfBuzz 将写入数限制为两者的最小值，所以最终选中的始终是完整 GSUB 列表。其次，语言查询继续对 GSUB、GPOS 使用相同脚本索引和语言索引。最后，特性查询保留了从索引中扣除前表长度的逻辑。把这些规则改成按两表并集重新编号会改变 TeX 宏可观察到的结果。

首版改用 HarfBuzz 的二分查找定位脚本，在同一 61 种字体上结果相同，压力样例 XDV、PDF 分别快 9.70%、7.38%。但这个接口假定脚本表已排序。考虑旧代码按文件顺序处理，最终采用有界分批查找，保留未排序或重复记录的查找顺序。两个方案分别在不同时间测量，不据此比较它们的速度。抽查本机 2,983 个独立 OTF、TTF 文件中有 GSUB 的 2,537 个，未观察到未排序或重复脚本标签。

## 计时

基线为[区域设置复用版](native-text-locale.md)。AMD EPYC 7763，GCC 13.3.0，`-O2`，同一私有 gzip 格式。每版预热一次，交替 AB、BA 各三次。两个输出组可并行，[XDV](native-text-tags-xdv.json) 绑核 22，[PDF](native-text-tags-pdf.json) 绑核 24、25。下表为完整命令的墙钟中位数，每轮 XDV 或 PDF 和 aux 均逐字节相同。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| ot-tags | XDV | 506.98 | 450.78 | 11.08% | 6/6 |
| ot-tags | PDF | 706.68 | 650.62 | 7.93% | 6/6 |
| math-layout | XDV | 810.42 | 808.53 | 0.23% | 5/6 |
| math-layout | PDF | 986.43 | 978.39 | 0.81% | 3/6 |
| font-switches | XDV | 324.49 | 322.06 | 0.75% | 4/6 |

[压力样例](ot_tags.tex)执行 80,000 组六种标签查询。XDV 峰值 RSS 中位数从 241,660 降至 215,822 KiB，CPU 中位数从 506.43 降至 450.27 ms。PDF 峰值 RSS 中位数从 241,824 降至 215,670 KiB，CPU 中位数从 698.75 降至 648.63 ms。`font-switches` 没有触发被修改的查询，不能把其耗时变化归因于本次修改。首版测量时数学和字体切换的 XDV 还分别慢了 0.16%、0.21%。

## 真实项目还有多少布局开销

在另一份构建中用 GNU ld 的 `--wrap` 统计四类操作。以 `CLOCK_MONOTONIC` 对 `measure_native_node`、`store_justified_native_glyphs` 和 `hb_shape_plan_execute` 分别计时。前两者统计来自其他目标文件的调用，后者通常嵌套在前两者之内，不能把它们相加。标签列统计 `countScripts getIndScript countLanguages getIndLanguage getIndFeature` 的外部调用次数。探针本身有额外成本。以下为绑核 21、预热一次未插桩版后，三次插桩 XDV 任务各字段的中位数。每次任务参考项目实际轮次求和，XDV 与未插桩版一致。[逐次数据](native-text-tags-layout.json)中，所有用例的 `store_justified_native_glyphs` 调用数均为零。

| 输入 | 轮数 | 整轮 ms | 节点度量 ms | 其中 HarfBuzz 执行 ms | 标签查询次数 |
|---|---:|---:|---:|---:|---:|
| ams-guide | 3 | 1855.14 | 77.25 | 40.91 | 0 |
| ieee-paper | 2 | 675.79 | 3.35 | 1.14 | 0 |
| class-design | 3 | 1232.35 | 0.15 | 0.04 | 0 |
| math-layout | 1 | 791.76 | 2.90 | 0.68 | 28 |
| cjk-paragraphs | 1 | 663.58 | 12.14 | 3.83 | 3 |
| font-switches | 1 | 318.95 | 1.18 | 0.57 | 0 |
| long-paragraphs | 1 | 476.64 | 73.85 | 48.40 | 0 |

已开启短词缓存后，三个上游项目的节点度量约占 XDV 任务的 4.2%、0.5%、0.01%。进一步加大缓存或尝试异步塑形前，值得优先在更依赖原生文本的长段落项目上验证。仅凭此处的上游样例，给全部字体提高常驻内存预算的依据不足。

## 校验与复跑

Web2C 的 `make check` 通过 114 项，无跳过。GCC ASan 和 UBSan 对解释器、初始化、XeTeX_ext.c、XeTeXLayoutInterface.cpp 和 XeTeXFontMgr.cpp 插桩，关闭泄漏检查并遇错停止。另用 `--mode xdv --pairs 2` 对 `ot-tags feature-reentry math-layout font-switches` 差分，均匹配。以 12 个盒子重新检查 [native_scratch.tex](native_scratch.tex)，LSan 仍报告输入文件对象 512 字节共 16 次分配。重复运行且目录中保留上次生成的 aux 时，额外打开一个文件，报告变成 544 字节。此问题另行处理。

[标签遍历样例](native_tags_diff.tex)对 61 个字体文件分别枚举脚本、语言和特性，包含索引 -1、0 和尾后位置。前后共 30,799 行数值记录及对应的 XDV 全部相同。[各字体和输出摘要](native-text-tags-fonts.json)可定位测试文件。将待测字体复制为 `native.otf`，在新目录中把样例复制为 `tags.tex`。使用仓库的 Kpathsea 配置，设置 `TEXINPUTS=. TEXFORMATS=. OPENTYPEFONTS=. TTFONTS=. SOURCE_DATE_EPOCH=1672531200 FORCE_SOURCE_DATE=1`，分别执行 `-ini -etex -no-pdf -halt-on-error tags`，对比 `tags.txt` 和 `tags.xdv`。Latin Modern 的 LSan 测试使用 `ASAN_OPTIONS=detect_leaks=1:fast_unwind_on_malloc=0:halt_on_error=1`。

在[上一轮](native-text-locale.md)的基线上保留 `$BEFORE` 和同目录驱动，按 [INSTALL](../../INSTALL) 准备私有格式和候选版。按本机 CPU 调整亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
pair=(python3 -B benchmarks/profiling/native_text.py --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt)
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-tags-xdv.json ot-tags math-layout font-switches
taskset -c 24,25 "${pair[@]}" --mode pdf --output build/native-tags-pdf.json ot-tags math-layout
```
