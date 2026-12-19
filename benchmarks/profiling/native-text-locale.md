# 复用换行区域设置并释放 Graphite 特性

[上一轮](native-text-lifetime.md)之后检查了换行路径。[linebreakstart](../../source/texk/web2c/xetexdir/XeTeX_ext.c) 原来每遇到一个长度大于一的待断行词都会调用 `gettexstring`。它在 [texmfmp.c](../../source/texk/web2c/lib/texmfmp.c) 中分配一个最多容纳三倍字符串长度加一字节的 UTF-8 缓冲区。原代码只在创建 ICU 迭代器时释放它，复用原迭代器或成功使用 Graphite 时都泄漏。

同一 TeX 字符串编号已用于判断能否复用 ICU 迭代器。现在一并保存是否曾请求 Graphite，复用 ICU 时不再转换字符串。对 `"G"` 仍每次检查当前字体能否使用 Graphite，避免沿用上一次字体的判断。新转换的字符串在两条返回路径都释放。按 [Graphite2 接口](../../source/libs/graphite2/graphite2-src/include/graphite2/Font.h) 的所有权约定，在读出默认特性或创建段后调用 `gr_featureval_destroy`。

## 测量

[压力样例](locale_reuse.tex)用 `en_US` 对 40,000 个十词段落断行，反复覆盖一个垂直盒子。使用普通段落模式是为了真正执行换行代码，受限水平模式的 `\hbox` 会绕过它。AMD EPYC 7763，GCC 13.3.0，`-O2`，同一私有 gzip 格式。每版预热一次，交替 AB、BA 各三次。两个输出组并行执行，[XDV](native-text-locale-xdv.json) 绑核 22，[PDF](native-text-locale-pdf.json) 绑核 24、25。下表为完整命令的墙钟中位数，每轮 XDV 或 PDF 和 aux 都与基线逐字节一致。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| locale-reuse | XDV | 1120.78 | 1089.49 | 2.79% | 6/6 |
| locale-reuse | PDF | 1334.19 | 1291.69 | 3.19% | 6/6 |
| cjk-paragraphs | XDV | 663.49 | 662.97 | 0.08% | 3/6 |
| cjk-paragraphs | PDF | 865.25 | 852.86 | 1.43% | 6/6 |
| graphite-shaping | XDV | 460.23 | 458.82 | 0.31% | 6/6 |

压力样例 XDV 的峰值 RSS 中位数从 227,984 降至 216,142 KiB，CPU 中位数从 1.120 降至 1.089 秒。PDF 分别从 227,938 降至 216,304 KiB，从 1.334 降至 1.292 秒。中文样例 XDV 中位数只差 0.52 ms，无法把 PDF 的全部差异归因于这项修改。Graphite 常规样例只指定塑形器，没有显式指定换行区域，主要用于验证兼容性。

## 回归与已知问题

Web2C 的 `make check` 通过 114 项，无跳过。GCC ASan 和 UBSan 对解释器、初始化、XeTeX_ext.c、XeTeXLayoutInterface.cpp 和 XeTeXFontMgr.cpp 插桩，关闭泄漏检查并遇错停止，对三个计时用例各做了两对 XDV 差分，全部匹配，无错误报告。

另外使用 `-ini -etex -no-pdf -halt-on-error`，设置 `ASAN_OPTIONS=detect_leaks=1:fast_unwind_on_malloc=0:halt_on_error=1` 和 `UBSAN_OPTIONS=halt_on_error=1` 检查了以下三项。每项均比较 XDV，改动前后字节一致。

* Latin Modern Roman 10 Regular，依次用 `en_US`、`G`、`zh` 各排两个十词段落。旧版泄漏 57 个字符串，共 513 字节。新版无报告。
* Padauk Regular，显式设 `language=en`，依次用 `G`、`en_US`、`G` 各排两个十词段落。旧版泄漏 139 次分配共 3,024 字节，含 Graphite 特性对象及其数组 2,560 字节。新版无泄漏报告。输出仍有下述旧问题。
* 同一 Padauk 字体，先用 `\XeTeXfeaturecode\font 0` 取特性，再以 `\XeTeXselectorcode` 取第一个选择项，最后查询 `\XeTeXisdefaultselector`。结果均为 1。旧版泄漏 64 字节，新版无报告。

**既有的 Graphite 换行错误**可用下列输入复现。将 `Padauk-Regular.ttf` 复制为工作目录中的 `graphite.ttf`，用上面的 INITEX 参数执行。前两组盒子高度都是 147.46078 pt，最后一组为 0 pt。原因是 `linebreaknext` 仍依据先前 ICU 迭代器是否存在选择换行器。另去掉 `:language=en` 后，首次调用 Graphite 换行时，UBSan 报告 `tag_from_lang` 对空指针调用 `strlen`。两项都与此次性能修补分开处理，本次未改动换行器选择或缺省语言。

```tex
\catcode123=1 \catcode125=2
\font\native="[graphite.ttf]/GR:language=en" at 10pt
\native
\hsize=220pt \parindent=0pt \rightskip=0pt plus 1fil
\def\sample{\setbox0=\vbox{\noindent one two three four five six seven eight nine ten\par}}
\def\check{\sample\sample\message{Height \the\ht0}\shipout\box0}
\XeTeXlinebreaklocale "G" \check
\XeTeXlinebreaklocale "en_US" \check
\XeTeXlinebreaklocale "G" \check
\end
```

## 复跑

在[上一轮](native-text-lifetime.md)的基线上保留 `$BEFORE` 和同目录驱动，按 [INSTALL](../../INSTALL) 准备私有格式与候选版，按本机 CPU 调整亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
pair=(python3 -B benchmarks/profiling/native_text.py --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt)
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-locale-xdv.json locale-reuse cjk-paragraphs graphite-shaping
taskset -c 24,25 "${pair[@]}" --mode pdf --output build/native-locale-pdf.json locale-reuse cjk-paragraphs
```
