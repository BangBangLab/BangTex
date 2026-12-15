# 第二阶段 · 单线程格式流、缓存和宏取词实验

正式引擎使用新的同步格式流。多轮工具增加可选的私有缓存。宏候选未达到提速门槛，留在独立实验构建。没有启用工作线程。接口、可变状态与退出顺序见[所有权说明](phase2-ownership.md)，后续计划见 [TODO](../../TODO.md)。

## 多轮工具的实际收益

给 [bangtex-multipass](../../tools/bangtex-multipass) 同时指定 `--format` 和 `--format-cache DIR`。只使用来自匹配引擎的可信 gzip 格式和私有目录。一次调用只准备或校验一次，所有轮次共享该快照。准备失败会在启动 TeX 前警告并使用原路径。TeX 或 BibTeX 失败直接停止。没有开启缓存时保留原行为。中间轮次仍然写 XDV，最后一轮生成 PDF。

~~~bash
tools/bangtex-multipass --engine ./build/bangtex \
  --format build/formats/xelatex.fmt --format-cache build/format-cache \
  --passes 3 --bibtex-after 1 /path/to/paper.tex
~~~

[命令行原始记录](phase2-cli.json)包含 Python 启动、格式校验、解压、发布、所有子进程及最终驱动的时间。每种条件一次预热，轮换次序测三次，取墙钟中位数。每次未命中都有独立空缓存。三个项目的最终 PDF 指纹与辅助文件均匹配第 0 阶段。

| 项目 | 不启用，秒 | 首次建缓存，秒 | 已命中，秒 | 命中节省 |
| --- | ---: | ---: | ---: | ---: |
| 单页，1 轮 | 0.672 | 0.741 | 0.605 | 9.95% |
| AMS 指南，3 轮 | 2.602 | 2.381 | 2.261 | 13.12% |
| BibTeX 引用，3 轮 | 1.615 | 1.429 | 1.270 | 21.38% |

**首次编译单页多花了约 69 ms**。多轮任务可在同一次调用中分摊准备开销。源文件为 11,187,415 字节，每个版本额外保存 39,764,916 字节。另测 12 次空目录准备，中位数 184 ms，命中时完整校验中位数 39 ms。未清空系统页缓存。旧版本不会自动淘汰，清理方法和信任边界见[格式缓存说明](fmt.md)。

## 分离格式重构和缓存的影响

[格式对照](phase2-format.json)按每个项目原有的完整 PDF 工作流测量，包含逐轮驱动、文献与索引工具。每次使用新工作目录，三种条件分别预热一次，再循环轮换顺序测三次。命中列包含每次工作流开始时的快照与校验。提速以同一新版引擎的 gzip 为分母。CPU 列为各步骤用户及系统时间之和的中位数，命中含校验 CPU。RSS 为各步骤进程峰值的最大值再取中位数。两列内均按新版 gzip、缓存命中的顺序排列。

| 项目 | 原版 gzip，秒 | 新版 gzip，秒 | 命中，秒 | 命中节省 | CPU，秒 | RSS，MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| startup-page | 0.613 | 0.609 | 0.525 | +13.77% | 0.609 / 0.524 | 213.0 / 213.1 |
| macro-expansion | 2.102 | 2.222 | 2.115 | +4.85% | 2.221 / 2.111 | 213.2 / 213.0 |
| thu-dissertation | 8.997 | 9.008 | 8.534 | +5.25% | 9.005 / 8.531 | 288.5 / 288.5 |
| beamer-conference | 11.839 | 11.675 | 11.158 | +4.43% | 11.669 / 11.151 | 215.3 / 215.5 |
| chess-lecture | 15.354 | 15.362 | 15.167 | +1.27% | 15.358 / 15.164 | 215.2 / 215.2 |
| exam-table | 4.424 | 4.426 | 4.093 | +7.50% | 4.424 / 4.092 | 214.6 / 214.4 |
| ams-guide | 3.158 | 3.157 | 2.868 | +9.15% | 3.154 / 2.866 | 218.2 / 218.1 |
| indexed-handbook | 3.678 | 3.625 | 3.196 | +11.82% | 3.621 / 3.193 | 216.6 / 216.4 |
| polyglot-math | 2.248 | 2.269 | 2.049 | +9.68% | 2.268 / 2.048 | 232.0 / 232.5 |
| ieee-paper | 1.329 | 1.340 | 1.130 | +15.61% | 1.338 / 1.129 | 215.8 / 216.0 |

**已确认一项退化**。合成 `macro-expansion` 在默认 gzip 路径上比原版慢 120 ms，约 5.71%。[换核心复测](phase2-recheck.json)慢 97 ms，约 4.67%。两组三次均慢。真实项目的默认路径未见同时超过 2% 和 15 ms 的退化。解释器主对象 `xetex-xetex0.o` 的 `.text` 字节相同，最终链接布局和运行时分配仍可能不同。尚未定位根因。下一步分开测正文与加载，并做对象级对照。缓存收益不能抵消这一问题。

[格式及取词跟踪](phase2-xdv.json)覆盖 10 个项目共 25 轮，每轮 31,483 次字节请求，合计 39,764,916 字节。以 `load_fmt_file` 调用为区间，用 GNU ld 包装 `gzread` 计时。各列分别取中位数。

| 输入 | 总加载，ms | 读字节，ms | 同轮总加载扣除读取，ms |
| --- | ---: | ---: | ---: |
| gzip | 252.25 | 157.72 | 95.37 |
| plain | 128.60 | 32.96 | 95.83 |

最后一列包括分配、交换字节序、检查和恢复表等工作，也包含探针开销。只有读取期间存在依赖允许的空隙才能重叠。下一阶段先重放请求顺序，估算有限缓冲的复制和等待成本。

## 宏取词实验与取舍

[分支探针](token-probe.ch)和[计时实现](token-probe.c)仅进入独立构建。两种格式的每轮分支计数一致。以下取 gzip 组，`get_next` 调用 2,473,254,049 次，计入内部重启共 2,787,645,175 次扫描尝试。每次尝试只归入一个分支，对齐触发重启单列。固定种子伪随机抽取约 1/1024 的区间，以单调时钟计墙钟。均值含探针和时钟成本，罕见分支的样本尤其少。

| 扫描分支 | 次数 | 计时样本 | 样本均值，ns |
| --- | ---: | ---: | ---: |
| 文件、终端与伪文件 | 10,598,195 | 10,164 | 97.6 |
| 列表控制序列 | 868,972,010 | 845,979 | 35.5 |
| 列表空格、字母和普通字符 | 1,225,232,167 | 1,196,266 | 32.7 |
| 宏参数插入 | 101,815,825 | 99,967 | 43.7 |
| 其他字符类，包括花括号 | 361,257,495 | 353,281 | 36.7 |
| 列表结束 | 212,567,017 | 206,933 | 46.7 |
| 外部命令检查、抑制展开等 | 7,196,131 | 6,866 | 36.8 |
| 对齐模板切换 | 6,335 | 11 | 58.9 |

`get_x_token` 调用 382,005,190 次，包含 515,112,081 次取词尝试。371,707 个完整调用的样本均值为 155.3 ns，含嵌套工作。另计 `macro_call` 83,070,596 次、`expand` 137,271,400 次、`back_input` 94,853,276 次、抑制展开 7,174,505 次、字符转换后重新判别类别码 2,210 次、`scantokens` 214 次。

另用带调试符号的正式引擎做[首轮 CPU 采样](phase2-cpu.json)。去符号后与正式二进制相同。六项各跑三次，500 Hz，共 23,604 个样本。栈内出现 `get_next`、`macro_call`、`expand`、`back_input` 的样本分别为 8,706、5,749、7,896、552，可重叠。`get_x_token` 没有独立命名样本，采用上述直接计时。CPU 采样和插桩计时都未用于决定提速是否达标。

[实验变更文件](token-fast.ch)只在 `get_x_token` 中消费无需展开的部分控制序列和常规字符。其他分支不移动 `loc`，交回原扫描器。对照和候选使用重构前相同的格式实现，排除格式改动的影响。每方先预热一次，按 AB、BA 交替跑六对，逐对比较完整工作流，用两边中位数计算节省比例。详见[原始配对](phase2-macro.json)。

| 项目 | 对照，秒 | 宏候选，秒 | 候选节省 | 胜出 |
| --- | ---: | ---: | ---: | ---: |
| startup-page | 0.623 | 0.609 | +2.22% | 3/6 |
| macro-expansion | 2.094 | 1.969 | +5.97% | 6/6 |
| thu-dissertation | 9.021 | 8.952 | +0.76% | 6/6 |
| beamer-conference | 11.445 | 11.314 | +1.15% | 6/6 |
| chess-lecture | 15.356 | 15.191 | +1.08% | 5/6 |
| exam-table | 4.444 | 4.423 | +0.47% | 5/6 |
| ams-guide | 3.131 | 3.131 | +0.01% | 3/6 |
| indexed-handbook | 3.596 | 3.576 | +0.57% | 5/6 |
| polyglot-math | 2.239 | 2.244 | -0.22% | 3/6 |
| ieee-paper | 1.314 | 1.307 | +0.58% | 3/6 |

门槛为至少两个真实宏密集项目各提升至少 2%，各胜出至少五对，其他代表项目无同时超过 2% 和 15 ms 的可复现退化。清华论文、Beamer 会议稿和国际象棋讲义的提升均不足 2%。合成用例不计入真实项目数。**未合入宏候选**。本阶段保留的组合是同步格式流加可选缓存。

## 正确性与错误路径

- 正式 gzip、同一引擎读取缓存 plain、独立宏候选各通过 quick 14 项 19 页、full 77 项 482 页及 stress 4 项 262 页。压力用例种子 20261213，各重复两遍。full 对照[第 0 阶段](../baselines/phase0-linux.json)，quick 和 stress 对照本次保留的旧二进制。检查输入摘要、逐轮预期、收敛、PDF 页面、辅助文件及负例，未改基线。分离驱动时，原版、宏候选、新版两种输入及两种探针的 25 轮 XDV 摘要逐轮相同。
- Python 73 项通过。专用 `check-bangtex` 生成 Web2C 手册，5 项原生测试通过。[新用例](../../source/texk/web2c/xetexdir/tests/format-tokens.tex)在两种格式下验证嵌套参数、对齐、保护命令及抑制展开。[格式测试](../test_native_fmt.py)覆盖坏头、短读、CRC、尾部截断、版本不符、缺字体、同路径替换、首条错误及记录器。固定时间的最小 `-ini` 输入在新旧引擎中写出的 gzip 和 plain 分别逐字节相同。
- 旧引擎和基于它的宏候选在新增的 gzip 尾部截断负例上返回成功。新版检测关闭结果，在进入正文前失败。若 WEB 已拒绝文件头，则丢弃句柄并保留原格式错误。其余读写失败也会清理，禁止在半恢复状态上重试。
- [独立故障注入](../format-stream-test.c)用系统 zlib 和 GNU ld 验证句柄转交、构造失败、正短读写、零进展、错误、超长、重复关闭及描述符回收。ASan、UBSan 和泄漏检查通过。解释器、Web2C 桥接与格式流的 ASan/UBSan 构建通过 quick 14 项，未重新插桩所有捆绑依赖。单独在相同最小加载任务上预载 libasan，新旧版均报告 126 项共 3,522 字节的既有泄漏，栈包含 Kpathsea 分配函数。全引擎未达到零泄漏。
- 通用 `make check` 现已通过文档步骤，随后因裁剪的 TeX Live 树缺少 `man/ctie.man` 停止。保留通用目标，不补装无关程序。手册依赖来自 [TeX Live 修订 4cfa9942](https://github.com/TeX-Live/texlive-source/tree/4cfa9942d234e95b90667742bac30647ce00ad7b/texk/web2c/doc)，主文件与本地逐字节一致。

| 文件 | SHA-256 |
| --- | --- |
| web2c.texi | `ba34ec240002a2359cd6cc6802ff494080b2dc80d82e8f545eb99dc5530798a9` |
| install.texi | `9cf1211698a3384e3901ae9d5ef9447bfa8dcc52244273c59d0bbbcdc091fed5` |
| ref.txi | `a44a47e56c791aa49804e7c152a5bf4dcb87333d8bf476e2fa5562ee2c0624ff` |

## 复跑

环境为 Linux x86-64、AMD EPYC 7763、GCC、GNU ld、TeX Live 2023 和相同私有格式。按照 [INSTALL](../../INSTALL) 和[第 0 阶段运行说明](../PHASE0.md)准备工具、字体与源码。测试系统 zlib 需要开发头文件。CPU 采样另用 Go 和 gperftools。每个项目的各轮与对照均串行执行。格式和 XDV 实测分四组绑定不同核心，同时有其他验证任务运行，分组见 JSON 的 `cpu_affinity`。宏对照绑定 CPU 12。不同实验的绝对耗时有波动，按同组比较。以下示例顺序执行各项目，在仓库根目录使用 Bash 和全新输出目录。

对照是改动前保留的第 0 阶段修复版。若没有当时的构建目录，用 `8aa6d53e` 加上第 0 阶段的 `getfiledump` 修复单独构建。对照和宏候选共用这个旧目录的对象。新版探针使用正式构建目录。两种实验都会比对字符串池。

~~~bash
set -e
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
out="$PWD/build/phase2-new"
web="$PWD/build/bangtex-obj/texk/web2c"
src="$PWD/benchmarks/profiling"
engine="$PWD/build/bangtex"
fmt="$PWD/build/formats/xelatex.fmt"
mkdir -p "$out/reference"
git archive 8aa6d53e | tar -x -C "$out/reference"
git diff -U3 8aa6d53e -- source/texk/web2c/lib/texmfmp.c |
  awk 'BEGIN{keep=1} /^@@/{keep= /getfiledump/} keep' |
  patch -d "$out/reference" -p1
(cd "$out/reference" && ac_cv_header_stdc=yes CFLAGS='-O2 -g -fcommon' \
  CXXFLAGS='-O2 -g -std=gnu++11' ./build.sh --parallel)
before="$out/reference/build/bangtex"
oldweb="$out/reference/build/bangtex-obj/texk/web2c"
make -s -C "$oldweb" -o Makefile -f Makefile -f "$src/phase2.mk" token-fast OUT="$out/macro"
strip "$out/macro/bangtex"
ln -s "$PWD/build/xdvipdfmx" "$out/macro/xdvipdfmx"
make -s -C "$web" -o Makefile -f Makefile -f "$src/phase2.mk" token-probe OUT="$out/probe"
args=(--before "$before" --format "$fmt" --baseline benchmarks/baselines/phase0-linux.json)
python3 -B "$src/phase2.py" macro "${args[@]}" --macro "$out/macro/bangtex" --output "$out/macro.json"
python3 -B "$src/phase2.py" format "${args[@]}" --engine "$engine" --output "$out/format.json"
python3 -B "$src/phase2.py" xdv "${args[@]}" --engine "$engine" --macro "$out/macro/bangtex" \
  --probe "$out/probe/bangtex" --output "$out/xdv.json"
python3 -B "$src/phase2_cli.py" --engine "$engine" --format "$fmt" --output "$out/cli.json"
~~~

若本机格式或字体哈希不同，先用同机对照生成成功的 full 报告，将上述命令的 `--baseline` 换成本地报告。格式与宏对照可用重复的 `--case` 选择项目。正式判定要覆盖全部十项。以下列出验证命令。对照、新版和宏候选分别用原格式执行，另让新版使用准备好的 plain 文件。

~~~bash
export BANGTEX_TEST_ENGINE="$engine" XETEX_TEST_ENGINE="$engine"
export XETEX_TEST_FORMAT="$fmt" XETEX_TFM_TEST_ENGINE="$engine"
python3 -B -m unittest discover -s benchmarks
make -C "$web" check-bangtex
plain=$(python3 -B "$src/fmt_cache.py" "$fmt" --cache-dir "$out/cache")
for version in before engine macro plain; do
  binary="$engine"
  selected="$fmt"
  case "$version" in
    before) binary="$before" ;;
    macro) binary="$out/macro/bangtex" ;;
    plain) selected="$plain" ;;
  esac
  for profile in quick full stress; do
    repeats=1
    if test "$profile" = stress; then repeats=2; fi
    report="$out/$version-$profile.json"
    python3 -B benchmarks/bench.py run --engine "$binary" --format "$selected" \
      --profile "$profile" --seed 20261213 --check-convergence --warmups 0 \
      --repeats "$repeats" --output "$report"
    if test "$version" != before; then
      python3 -B benchmarks/bench.py compare "$out/before-$profile.json" "$report"
    fi
  done
done
# 单独记录裁剪源码树上的上游检查结果。
make -C "$web" check
~~~

独立故障检查在临时目录创建测试文件。下列命令在新的 Bash 会话中执行时需保留上面的路径变量，并把 `LIBPROFILER` 设置为本机 `libprofiler.so.0` 的绝对路径。

~~~bash
xe=source/texk/web2c/xetexdir
cc -O1 -g -no-pie -fsanitize=address,undefined -fno-omit-frame-pointer \
  -I"$xe" "$xe/bangtex-format.c" benchmarks/format-stream-test.c \
  -Wl,--wrap={dup,fclose,malloc,gzdopen,gzbuffer,gzsetparams,gzclose,gzread,gzwrite} \
  -lz -o "$out/test-stream"
(cd "$out" && ASAN_OPTIONS=detect_leaks=1 UBSAN_OPTIONS=halt_on_error=1 ./test-stream)
make -s -C "$web" -o Makefile -f Makefile -f "$src/phase2.mk" phase2-sanitize OUT="$out/san"
ln -s "$PWD/build/xdvipdfmx" "$out/san/xdvipdfmx"
ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  python3 -B benchmarks/bench.py run --engine "$out/san/bangtex" --format "$fmt" \
  --profile quick --warmups 0 --repeats 1 --output "$out/san-quick.json"
make -s -C "$web" -o Makefile -f Makefile -f "$src/pgo.mk" PGO_OUT="$out" pgo-check-link
strip -o "$out/stripped" "$out/control"
cmp "$out/stripped" "$engine"
python3 -B "$src/cpu.py" --engine "$out/control" --format "$fmt" --libprofiler "$LIBPROFILER" \
  --case startup-page --case macro-expansion --case thu-dissertation --case beamer-conference \
  --case chess-lecture --case exam-table --hz 500 --repeats 3 --output "$out/cpu.json"
~~~
