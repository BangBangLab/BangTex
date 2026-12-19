# 原生文字合并前的段落链表扫描

在 58 页的长段落压力用例中，先检查尾节点是否有合并资格，单轮生成 XDV 的中位时间减少 65.4 ms，直接生成 PDF 减少 66.6 ms。普通段落没有稳定收益。

## 代码与边界条件

基线为 `15debc0e3`。在 [xetex.web](../../source/texk/web2c/xetexdir/xetex.web) 第 24302–24322 行和 24377–24393 行，解释器每收集一段原生字体文字，都从当前水平链表的表头寻找尾节点的前驱，然后才检查是否要用合并后的新节点替换旧尾节点。用空格分隔的单词大多跟在 glue 后面，无法合并。在一个含 n 个这样的词的长段落中，这两步的先后次序会决定是否产生累计 O(n²) 的多余链表访问。

[xetex.ch](../../source/texk/web2c/xetexdir/xetex.ch) 将两处前驱查找收拢为同一段 WEB 宏。仅在尾节点为原生文字且字体号相同时遍历。保留原来的 `disc_node`、`replace_count` 跳过规则和最终合并条件。生成的解释器 C 与基线相比只多两处条件，未改上游 WEB、生成文件、节点结构或格式。后续仍然立即塑形并计算宽高深。

同字体片段频繁相邻时仍会查找前驱。开启 `\XeTeXinterwordspaceshaping` 后另有一次查找前一个单词的遍历，本次没有改动。未缓存节点指针，因此无需在回退、显式断词、嵌套盒子、删除节点或地址复用时维护缓存。

## 验证与测量

AMD EPYC 7763，GCC 13.3.0，默认 `-O2`，同一份私有 gzip 格式和 TeX Live 环境。两个版本均由独立工作树的常规构建生成。XDV 绑核 22，PDF 绑核 22、23。每个版本预热一次，随后交替执行 AB、BA 共六对，每轮重新复制输入。表中为启动进程至退出的墙钟中位数，节省率按两个中位数计算。输出校验在计时外执行。测量期间其他核在构建或执行回归测试，细小差异需结合波动和胜出次数看待。没有测 Clang PGO/BOLT 发布版。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| paragraph-breaks | XDV | 418.20 | 418.47 | −0.06% | 2/6 |
| long-paragraphs | XDV | 603.28 | 537.92 | 10.83% | 6/6 |
| 128 段 × 64 词 | XDV | 344.46 | 343.94 | 0.15% | 3/6 |
| 16 段 × 512 词 | XDV | 351.33 | 341.93 | 2.67% | 6/6 |
| 2 段 × 4096 词 | XDV | 415.42 | 348.18 | 16.19% | 6/6 |
| paragraph-breaks | PDF | 655.89 | 648.86 | 1.07% | 3/6 |
| long-paragraphs | PDF | 846.04 | 779.49 | 7.87% | 6/6 |
| 2 段 × 4096 词 | PDF | 657.15 | 586.24 | 10.79% | 6/6 |

[原始 XDV 数据](native-text-tail-xdv.json)与[原始 PDF 数据](native-text-tail-pdf.json)保留各轮墙钟、CPU、峰值 RSS、输入和输出摘要。`long-paragraphs` 使用 [stress.py](../stress.py) 中种子 20261213 的 32 段 × 800 词输入，包含断词。另三份固定 8192 词的输入只改变每段词数。短段组没有可重复的整轮提升，长段组的节省随每段词数增大。这些数据不代表普通论文的平均提速。

每个用例的 XDV 或 PDF 及 aux 均与对应基线逐字节相同。Web2C 的 `make check` 通过 113 项（95 + 16 + 2），无跳过。[新增测试](../../source/texk/web2c/xetexdir/tests/native-tail.tex)检查同字体连字、字距节点、换字号、显式断词、受限水平模式和三种上下文空格塑形状态。编写测试时发现，原引擎在装盒且不换行时会将断词替代文本与相邻文字重新塑形，不能用强制 kern 隔开的宽度作对照。因此测试分别核对无断行时的 `ffi` 宽度和强制断行时的 `\prevgraf`。为排除零行罚值造成的并列最优解，测试显式设置 `\linepenalty=10`。

## 复跑

按 [INSTALL](../../INSTALL) 在基线工作树构建引擎并生成私有格式，将原版引擎和同目录的 `xdvipdfmx` 保留在独立目录。切换到改动版后重建。下列命令从仓库根目录执行，按实际可用 CPU 调整亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
./build.sh --make --parallel
make -C build/bangtex-obj/texk/web2c check
taskset -c 22 python3 -B benchmarks/profiling/native_text.py \
  --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt \
  --mode xdv --output build/native-tail-xdv.json \
  paragraph-breaks long-paragraphs words-64 words-512 words-4096
taskset -c 22,23 python3 -B benchmarks/profiling/native_text.py \
  --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt \
  --mode pdf --output build/native-tail-pdf.json \
  paragraph-breaks long-paragraphs words-4096
```
