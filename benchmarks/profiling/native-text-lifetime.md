# 回收临时数学节点和原生字形数据

[短词缓存](native-text-cache.md)验证中发现，载入三份字体会泄漏 126 字节。继续核对相同类型的分配后，发现数学重音、上下标和上下文空格还有随文档长度增长的泄漏。反复装盒 16,000 次的压力样例从 19.35 秒降到 2.99 秒，普通 100 组公式的样例耗时几乎不变。

## 内存归属与性能

* [XeTeXFontMgr.cpp](../../source/texk/web2c/xetexdir/XeTeXFontMgr.cpp) 用调用方的栈对象取回光学尺寸信息。未提供尺寸的字体保留原有默认值，无须为每次查询分配和转交记录。
* [xetex.ch](../../source/texk/web2c/xetexdir/xetex.ch) 在读取数学重音位置和上下标字形后，用已有的 `flush_node_list` 回收三个位置创建的独立字符节点。这些节点由 `get_node` 初始化为空链接，未挂入待输出的列表。
* 原来只调用 `free_node` 的四处临时节点，分别用于字体空格宽度、数学重音、数学核和上下文空格。现在先释放 C 堆上的字形信息，再将节点还给 TeX 的分配器。断词拆分节点时，也在重新塑形前释放被覆盖的旧数组。没有改动原始 WEB 或生成的 C 文件。

[压力样例](native_scratch.tex)用同一寄存器反复覆盖装有十个单词、数学重音和上下标的盒子，最后只输出一次复制和一次原盒。为了区分 TeX 节点回收与 C 堆回收的影响，另在候选版上仅撤回三处新增的 `flush_node_list`，分别构建计数版。在 `get_node` 入口统计调用次数，在其 `repeat` 内统计尝试的空闲块数。每百万次进位，避免有符号整数溢出。两版计数运行都使用 XDV，输出摘要均为 `f5118d77e9415e849efde615a99914f6e12c41c75c94ece883f282d75967ecb1`。计数版不参与计时。

| 装盒次数 | 两版分配次数 | 未回收时检查的空闲块 | 回收后检查的空闲块 | 基线内存字 | 改后内存字 |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 347,280 | 4,323,584 | 361,667 | 2,168,395 | 2,088,395 |
| 4,000 | 746,280 | 64,364,574 | 804,262 | 2,409,395 | 2,088,395 |
| 8,000 | 1,278,280 | 258,301,512 | 1,393,882 | 2,730,395 | 2,088,395 |
| 16,000 | 2,342,280 | 1,002,709,876 | 2,572,942 | 3,372,395 | 2,088,395 |

末两列来自对未插桩的基线和完整改动版另行运行，在 `\begin{document}` 后设置 `\tracingstats=1`，记录日志末尾的 `words of memory`。此处是 TeX 内存区扩展后的规模，包含可复用空间，不能当作当前存活对象大小。两组测试均替换了样例中的重复次数，绑核 19，设置 `SOURCE_DATE_EPOCH=1672531200 FORCE_SOURCE_DATE=1`。16,000 次时，两边请求的节点数量完全相同，未释放的临时节点阻碍相邻空闲块合并，分配器平均每次搜索 428 个空闲块，修复后约 1.1 个。

## 耗时和正确性

基线包含短词缓存。AMD EPYC 7763，GCC 13.3.0，`-O2`，同一份私有 gzip 格式。XDV 绑核 22，普通 PDF 绑核 22、23。两版各预热一次，交替 AB、BA 共六对。表中为完整命令的墙钟中位数，含启动和格式载入。全部 XDV 或 PDF 和 aux 逐字节一致。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| native-scratch | XDV | 18997.01 | 2779.43 | 85.37% | 6/6 |
| native-scratch | PDF | 19352.02 | 2994.96 | 84.52% | 6/6 |
| math-layout | XDV | 796.45 | 794.48 | 0.25% | 5/6 |
| math-layout | PDF | 982.50 | 983.98 | -0.15% | 3/6 |
| paragraph-breaks | XDV | 376.21 | 377.53 | -0.35% | 1/6 |
| font-switches | XDV | 318.66 | 319.78 | -0.35% | 2/6 |

压力样例的 [XDV](native-text-lifetime-xdv.json) 进程峰值 RSS 中位数从 257,604 降到 221,534 KiB，CPU 中位数从 18.994 降到 2.778 秒。[PDF](native-text-lifetime-pdf.json) 对应值从 257,620 降到 221,288 KiB，从 19.350 降到 2.995 秒。其余三个用例耗时差均小于 2 ms。普通短文档、不同分配模式或 PGO/BOLT 构建的收益需要单独测量。

Web2C 的 `make check` 通过 114 项，无跳过。GCC ASan 和 UBSan 对解释器、初始化、XeTeX_ext.c、XeTeXLayoutInterface.cpp 和 XeTeXFontMgr.cpp 插桩，关闭泄漏检查，遇错停止。对 `glyph-transforms math-layout paragraph-breaks` 各跑两对，输出均与未插桩版匹配，无越界或未定义行为报告。用 `ASAN_OPTIONS=detect_leaks=1:fast_unwind_on_malloc=0:halt_on_error=1` 单独检查 `native-runs` 和 `native-tail` 均无泄漏报告，之前的 126 字节泄漏已消除。

另将压力样例缩至 12 次并开启 LSan，仍报告 54 次分配共 1,104 字节。调用栈分别来自输入文件对象 512 字节、字体特性枚举 432 字节和脚本枚举 160 字节，没有指向本次回收的节点。这项检查未完全通过，不能据此声称整个引擎无泄漏。

## 复跑

在[前一轮](native-text-cache.md)的基线上保留 `$BEFORE` 和同目录驱动，按 [INSTALL](../../INSTALL) 准备私有格式与候选版。按本机 CPU 调整亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
pair=(python3 -B benchmarks/profiling/native_text.py --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt)
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-lifetime-xdv.json \
  native-scratch math-layout paragraph-breaks font-switches
taskset -c 22,23 "${pair[@]}" --mode pdf --output build/native-lifetime-pdf.json \
  native-scratch math-layout
```
