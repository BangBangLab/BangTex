# 单向原生文字直接写入节点

基线为上一轮[长段落查找优化](native-text-tail.md)后的代码。选取不含混合方向的文字节点，在额外字距为零时，将 HarfBuzz 已经算出的字形和位置直接写入节点。重复短词、字体度量和长段落三个用例直接输出 PDF 的中位数分别减少 22.4、15.1 和 12.5 ms。中文段落没有稳定提速，混合方向用例稍慢。

## 做了什么

[XeTeX_ext.c](../../source/texk/web2c/xetexdir/XeTeX_ext.c) 原先对每个非空单向节点执行五次显式分配。先存放字形 ID、浮点坐标和浮点步进，再生成节点最终需要的坐标与 ID 数组，以及额外字距计算需要的定点步进数组。没有额外字距时，两份步进数组无需从 HarfBuzz 单独取出。单向节点也不用为等待下一段塑形而暂存坐标。改后该路径只分配节点最终保留的一块内存。

[XeTeXLayoutInterface.cpp](../../source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp) 中两条路径共用坐标计算，仍按原顺序累加浮点步进，执行伸展与倾斜变换，再对位置和宽度使用原来的 `D2Fix` 舍入。多方向节点仍保留每个方向段，用双精度累积各段的起始坐标。带额外字距的节点保留零宽字形调整。空节点、真实字形高度和深度、ActualText 和 Mac AAT 原有路径均保持不变。

## 尝试与失败记录

* 仓库里[较早的试验](spacing-stress.json)只跳过无额外字距时的步进数组。32,000 次混合文字盒子的中位数从 1.138 秒到 1.133 秒，差值小于波动。该试验与当前版本不同，未把这笔差值计入本轮。此次同时消除单向节点的字形和坐标暂存。
* 在独立目录单独编译两个布局源文件时，C 端通过 Web2C 头文件间接读到了旧声明，首次链接失败。随后一次临时构建的 C 端仍有隐式声明警告，AV 字距测试立即报错。丢弃这两次构建，改为从同一份工作树的头文件常规重建，检查无隐式声明，再运行所有配对测试。
* 初筛四对的 XDV 中位节省率中，字体度量为 1.50%，长段落为 2.24%，混合方向和中文段落分别为 −0.12% 和 −0.31%。下表是另做的六对复测。混合方向仍慢约 1.1 ms，直接写入没有覆盖多方向节点。未在混排路径再加分支或更换分配器。

## 验证

AMD EPYC 7763，GCC 13.3.0，`-O2`，相同的私有 gzip 格式和系统字体。每个版本预热一次，交替 AB、BA 各三次，按两组墙钟中位数算节省率。包含启动、读取格式和编译，校验在计时区间之外。XDV 绑核 22，正常 PDF 管道绑核 22、23。其他核有回归测试。下表不能直接外推到 PGO/BOLT 或其它文档。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| short-words | XDV | 1054.82 | 1033.87 | 1.99% | 6/6 |
| font-metrics | XDV | 863.26 | 845.60 | 2.05% | 6/6 |
| long-paragraphs | XDV | 516.22 | 504.93 | 2.19% | 6/6 |
| paragraph-breaks | XDV | 400.91 | 395.67 | 1.31% | 6/6 |
| mixed-bidi | XDV | 479.64 | 480.72 | -0.23% | 0/6 |
| cjk-paragraphs | XDV | 675.71 | 673.09 | 0.39% | 4/6 |
| short-words | PDF | 1267.39 | 1244.98 | 1.77% | 6/6 |
| font-metrics | PDF | 1073.04 | 1057.91 | 1.41% | 6/6 |
| long-paragraphs | PDF | 722.64 | 710.18 | 1.72% | 5/6 |

[原始 XDV 数据](native-text-pack-xdv.json)和[原始 PDF 数据](native-text-pack-pdf.json)包含逐次墙钟时间、CPU 时间、峰值 RSS 及输出摘要。所有 XDV 或 PDF 和 aux 逐字节一致。`short-words` 使用[已有短词样例](shaper_memory.tex)，固定重复 40,000 次。新增[坐标对照样例](native_positions.tex)检查竖排、伸展、倾斜、零宽字符、组合附标、双向文字、额外字距、ActualText、切换度量模式及盒子复制。

另以 `--mode xdv --pairs 2` 差分测试 `glyph-transforms shaping-isolation graphite-shaping font-scale rtl-reentry feature-reentry glyph-depth font-switches`，输出全部匹配。GCC ASan/UBSan 只给本次改动的 C 与 C++ 两个编译单元插桩，关闭泄漏检查并遇错停止。`glyph-transforms rtl-reentry feature-reentry font-switches` 与基线一致，无报告。Web2C 的 `make check` 通过 113 项，无跳过。

## 复跑

按[前一轮的说明](native-text-tail.md)准备原版和候选版。此处的原版已包含前一轮的改动。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
taskset -c 22 python3 -B benchmarks/profiling/native_text.py \
  --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt \
  --mode xdv --output build/native-pack-xdv.json \
  short-words font-metrics long-paragraphs paragraph-breaks mixed-bidi cjk-paragraphs
taskset -c 22,23 python3 -B benchmarks/profiling/native_text.py \
  --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt \
  --mode pdf --output build/native-pack-pdf.json short-words font-metrics long-paragraphs
```
