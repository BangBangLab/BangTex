# BangTex

**简体中文** · [English](README.en.md)

BangTex 是基于 [XeTeX 0.999992](https://github.com/TeX-Live/xetex/commit/bc89c789954895be24c4ca0a042a5d5a184db566) 的独立排版引擎，目标是缩短从修改 `.tex` 到看到 PDF 的等待时间。它沿用 XeTeX 的 Unicode、OpenType、Graphite 和宏接口，可以与系统 XeLaTeX 并存。已有文档可以先用 `bangtex` 直接编译，无需拆分导言区。

[构建与安装](INSTALL) · [性能与回归测试](benchmarks/README.md) · [优化记录](benchmarks/profiling/phase13.md) · [项目来源与许可](NOTICE.md)

## 在 XeTeX 基础上改进了什么

| 环节 | BangTex 的改动 | 对文档编译的影响 |
|---|---|---|
| 进程启动 | 控制序列哈希表按需分配物理页。Linux 上，Unicode 表内重复的内容可共享内存页，写入时再复制。 | 加载格式时少写入大块内存，降低峰值内存占用。 |
| 格式加载 | 内置 zlib-ng，按 CPU 能力选择 SIMD 实现。多核 Linux 上显式指定绝对 `-fmt` 路径时，可在首次查找文件时就开始后台解压。 | 解压可与建立文件索引、恢复 TeX 内部表重叠。宏展开和排版仍按原有顺序执行。 |
| 文件查找 | Kpathsea 分块读取 `ls-R`。支持 AVX2 的 x86-64 处理器可一次检查 32 字节的换行位置。 | 减少重复扫描，保留同名文件的查找顺序。 |
| 宏展开 | 批量复制普通 token，为[宏实参](benchmarks/profiling/macro-args.md)和较长的宏定义记录链尾和长度。 | 最后一个引用释放时，命中的链表可以整条回收。 |
| 字体和文字 | 直接指定字体文件可省去 Fontconfig 枚举。按字体实例缓存字形前进宽度和[短词塑形结果](benchmarks/profiling/native-text-cache.md)。 | 减少启动开销和重复排版时的字体查询。 |

## 与原版 XeTeX 的实测对比

在下面 6 个项目中，**编译耗时下降 18.69% 至 48.89%，峰值内存占用减少约 141 MiB**。例如，清华学位论文完成四轮编译所需的时间从 8.62 秒降至 5.94 秒。

测试在 Linux x86-64、AMD EPYC 7763 上进行。[原版 XeTeX](benchmarks/BUILD-ORIGINAL.md) 和常规版 BangTex 均用 GCC `-O2` 构建，分别加载匹配的私有 gzip 格式，使用相同的宏包、字体和 `xdvipdfmx`。每轮均输出 PDF，未启用导言区缓存、常驻进程或可选字体策略。

| 项目 | TeX 轮次 | XeTeX | BangTex | 耗时下降 |
|---|---:|---:|---:|---:|
| 单页启动 | 1 | 616.4 ms | 315.0 ms | 48.89% |
| 宏展开压力测试 | 1 | 2116.9 ms | 1721.2 ms | 18.69% |
| IEEE 论文 | 2 | 1354.3 ms | 717.1 ms | 47.05% |
| 多语数学文档 | 2 | 2231.1 ms | 1287.6 ms | 42.29% |
| AMS 手册 | 3 | 3111.6 ms | 1918.7 ms | 38.34% |
| 清华学位论文 | 4 | 8621.2 ms | 5939.5 ms | 31.11% |

每个项目固定两个逻辑 CPU，预热后交替运行 6 对，逐次核对输入和输出。表中为完整编译流程的耗时中位数，不计格式生成。内存取每次构建各步骤中最高的 RSS，先在各项目内比较中位数，再取 6 个项目差值的中位数。不同项目并行测试，实际收益取决于文档、硬件与系统负载。详见[逐次数据](benchmarks/profiling/phase13-data.json)和[测试方法](benchmarks/README.md)。

另有[与上一版 BangTex 的配对测试](benchmarks/profiling/phase13.md)。10 个项目的编译耗时降幅中位数为 LLVM 发布版 10.32%、GCC 日常版 8.71%。

## 在 Linux 上编译第一份 PDF

准备 C/C++ 编译器、GNU Make、pkg-config、Autoconf、Automake、Libtool、Flex、Bison、Texinfo 和 Fontconfig 开发头文件。TeX Live 提供 `xelatex.ini`、宏包、字体和 `xdvipdfmx`。以下命令适用于 Debian 或 Ubuntu 的系统 TeX Live，从仓库根目录执行。

```bash
./build.sh --parallel
./build/bangtex --version

export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/bangtex"
mkdir -p build/formats build/demo
(cd build/formats && "$engine" -ini -etex -progname=xelatex \
  -jobname=xelatex -interaction=nonstopmode -halt-on-error xelatex.ini)

"$engine" -fmt="$PWD/build/formats/xelatex.fmt" -no-shell-escape \
  -halt-on-error -output-directory=build/demo benchmarks/synthetic/startup-page/main.tex
```

打开 `build/demo/main.pdf`，应能看到一页写有 “Startup control.” 的文档。编译自己的项目时，把最后一条命令的输入换成主文件，并按需调整输出目录。格式文件与引擎版本相关，请单独生成，保留系统的 `xelatex.fmt`。其他 TeX Live 安装可用 `kpsewhich -all texmf.cnf` 确认配置目录。

## 加速反复编译

[多轮编译工具](tools/bangtex-multipass)支持固定轮次和指定轮次后的 BibTeX 调用。默认中间轮只写 XDV，最后一轮生成 PDF。需要读取中间 PDF 的项目可加 `--pdf-every-pass`。

下面的[中英文示例](benchmarks/profiling/preamble-example)用到了 Python 3、Latin Modern Math 和 Fandol 宋体。在同一终端中运行，首次构建静态导言区缓存，第二次应看到 `preamble cache hit`。两次都会重新排版正文并更新交叉引用，结果保存在 `$job/main.pdf`。

```bash
job=$(mktemp -d)
cache=$(mktemp -d)
cp benchmarks/profiling/preamble-example/* "$job/"
for run in 1 2; do
  tools/bangtex-multipass --engine ./build/bangtex \
    --format build/formats/xelatex.fmt --passes 2 \
    --preamble-config "$job/bangtex.json" \
    --preamble-cache "$cache" "$job/main.tex"
done
```

| 使用场景 | 可选功能 |
|---|---|
| 宏包和字体配置很少变化 | [导言区缓存](benchmarks/profiling/phase11.md)支持运行时审计，复用前检查文件、字体和搜索路径。仅对可信的静态导言区使用私有缓存。 |
| 在编辑器中频繁预览 | Linux 上的 [`--zygote DIR`](benchmarks/profiling/phase10.md) 保留已加载格式和字体配置的父进程，每次编译使用独立子进程。 |
| 固定轮次的论文项目 | 多核 Linux 上可用 [`--prestart-pdf`](benchmarks/profiling/pdf-prestart.md) 提前启动驱动，用 [`--preload-bibtex-index`](benchmarks/profiling/bibtex-index.md) 提前加载 BibTeX 使用的文件名索引。要求标准 TeX Live 和稳定配置，仍执行全部指定轮次。 |
| 反复探测缺失的字体度量文件 | `XETEX_CACHE_FAILED_TFM=1` 避免同一进程反复尝试生成同名缺失文件。`BANGTEX_PROBE_INSTALLED_TFM_ONLY=1` 让[静默探测](benchmarks/profiling/installed-tfm.md)只查已安装文件。依赖重试或自动生成的项目请保持默认。 |

## 验证与开发

- [完整回归](benchmarks/profiling/phase13.md)覆盖 77 个项目、482 页，检查页面尺寸、文字、渲染像素和辅助文件。[连续编辑与撤销](benchmarks/profiling/phase12-edits.md)另对比了 22 个状态下的最终 PDF、链接和辅助文件。覆盖范围及[已知的 Graphite 换行问题](benchmarks/profiling/native-text-locale.md)见各项记录。
- 修改源码后用 `./build.sh --make --parallel` 增量构建，用 `make -C build/bangtex-obj/texk/web2c check` 运行原生测试。[INSTALL](INSTALL) 还介绍了可选的 Clang、ThinLTO、PGO 和 BOLT 构建。
- 上游 [`xetex.web`](source/texk/web2c/xetexdir/xetex.web) 保持原样。引擎行为的修改通过 [`.ch` 变更文件和 C/C++ 源码](source/texk/web2c/xetexdir/) 实现。更多实验和未采用的方案见[开发记录](TODO.md)。

BangTex 0.1.0 由本项目独立维护，未经 XeTeX 或 TeX Live 官方发布或背书。[COPYING](source/texk/web2c/xetexdir/COPYING) 保留 XeTeX 原许可声明。各组件适用各自的许可条款，来源、署名和再分发要求见 [NOTICE.md](NOTICE.md)。
