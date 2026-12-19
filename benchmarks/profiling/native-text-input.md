# 回收 Unicode 输入流及其转换器

[前一轮](native-text-tags.md)使用 LSan 检查 12 个数学盒子，最后还剩 16 个 `UFILE` 对象，共 512 字节。它们的调用栈经过 `startinput`。最初怀疑只在打开失败时泄漏，检查关闭函数后发现，成功打开再关闭的普通文件也存在同一问题。

## 原因和处理

* [XeTeX_ext.c](../../source/texk/web2c/xetexdir/XeTeX_ext.c) 以前在查找文件之前分配 `UFILE`。普通文件现在先用局部 `FILE *` 接收打开结果，成功后才分配封装对象并按原逻辑检测编码。失败时将输出指针置空。无管道配置下的关闭函数也会清空已释放的指针。
* 当前 XeTeX 构建在编译时定义了 `ENABLE_PIPES`，即使运行时指定 `-no-shell-escape`，普通文件仍会经过 [texmfmp.c](../../source/texk/web2c/lib/texmfmp.c) 的 `u_close_file_or_pipe`。原函数只在输入来自管道时释放封装和 ICU 转换器，普通文件分支只关闭 `FILE *`。现在由已有的 `close_file_or_pipe` 选择正确的关闭操作，再统一回收转换器和封装，并清空指针。
* 管道输入以前也在尝试打开之前分配。现在共用 `open_in_or_pipe` 的权限检查、记录、管道跟踪和缓冲设置，打开成功后再创建 Unicode 封装。保留管道在自动模式下直接使用 UTF-8 的规则。没有改变允许执行的命令范围。

## 回归和泄漏检查

Web2C 的 `make check` 通过 115 项（97 + 16 + 2），无跳过。[新测试](../../source/texk/web2c/xetexdir/tests/input-lifetime.tex)对同一流编号交替打开不存在的文件和写入过数值的文件，由 `\ifeof`、`\read` 和数值比较检查结果，再以 `ISO-8859-1` 和自动检测模式重试。测试使用 `-no-shell-escape`。

GCC ASan 和 UBSan 对解释器、初始化、xetexextra.c（含 texmfmp.c）、XeTeX_ext.c、XeTeXLayoutInterface.cpp 和 XeTeXFontMgr.cpp 插桩。以 `ASAN_OPTIONS=detect_leaks=1:fast_unwind_on_malloc=0:halt_on_error=1` 和 `UBSAN_OPTIONS=halt_on_error=1` 运行以下检查。

* 新增 INITEX 测试在基线上直接泄漏 11 个输入对象共 352 字节，两个 ICU 转换器另有 576 字节间接泄漏。候选版无报告。
* [数学样例](native_scratch.tex)将循环次数改为 12，在无旧 aux 的新目录中运行。基线剩余的 512 字节泄漏已消除，候选版无报告。
* 在受限命令模式下三次尝试打开没有列入允许列表的管道，均按预期被拒绝并使流处于 EOF。基线报告两个对象共 64 字节，候选版无报告。另在本地独立用例中两次打开 `|printf 712`，成功读取数值并关闭，候选版无报告。这些管道检查未加入常规回归。
* 分别以带 BOM 的 UTF-16LE、UTF-16BE、UTF-8、UTF-16LE 重开同一流，读取 `712` 和 CRLF 后继续读至 EOF。未插桩的两版以及插桩候选版均通过。当前测试环境为 Linux，未运行 Windows 的管道路径。
* 关闭 LSan，开启遇错停止，对 `input-streams math-layout ieee-paper` 各做两对 XDV 差分，全部匹配，无 ASan 或 UBSan 报告。

## 计时

[压力样例](input_streams.tex)在 `ISO-8859-1` 模式下执行 20,000 次打开失败和 20,000 次打开成功、读取并关闭。AMD EPYC 7763，GCC 13.3.0，`-O2`，同一私有 gzip 格式。每版预热一次，交替 AB、BA 共六对。[XDV](native-text-input-xdv.json) 绑核 22，[PDF](native-text-input-pdf.json) 绑核 24、25，两组并行。下表为完整任务墙钟中位数，IEEE 论文每次执行两轮。所有 XDV 或 PDF 及 aux 的摘要逐轮一致。

| 输入 | 输出 | 基线 ms | 改后 ms | 节省 | 改后胜出 |
|---|---|---:|---:|---:|---:|
| input-streams | XDV | 1258.09 | 1249.12 | 0.71% | 6/6 |
| input-streams | PDF | 1468.85 | 1458.22 | 0.72% | 4/6 |
| math-layout | XDV | 789.02 | 789.31 | -0.04% | 2/6 |
| paragraph-breaks | XDV | 375.18 | 371.59 | 0.96% | 4/6 |
| ieee-paper | PDF | 1116.50 | 1121.08 | -0.41% | 2/6 |

压力样例的 XDV 峰值 RSS 中位数从 223,310 降至 215,574 KiB，CPU 中位数从 1.257 降至 1.249 秒。PDF 峰值 RSS 中位数从 223,348 降至 215,690 KiB，CPU 中位数从 1.469 降至 1.458 秒。IEEE 两轮慢约 4.6 ms。主要收益是消除内存随文件操作次数增长的问题，未观察到一般文档稳定提速。

## 复跑

保留[前一轮](native-text-tags.md)的 `$BEFORE` 及其同目录驱动，按 [INSTALL](../../INSTALL) 准备私有格式与候选版，按本机 CPU 调整亲和性。

```sh
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
pair=(python3 -B benchmarks/profiling/native_text.py --before "$BEFORE" --after build/bangtex --fmt build/formats/xelatex.fmt)
taskset -c 22 "${pair[@]}" --mode xdv --output build/native-input-xdv.json input-streams math-layout paragraph-breaks
taskset -c 24,25 "${pair[@]}" --mode pdf --output build/native-input-pdf.json input-streams ieee-paper
```
