# 第 3 阶段 · 同步修复和 gzip 格式预读

**结论**　需要直接读取 gzip 格式时，可以在支持的 Linux 构建上设
`BANGTEX_FMT_PREFETCH=1`。一个后台线程按顺序解压格式，主线程仍独占
TeX 表、宏展开、排版、文件查找和诊断。默认不创建预读线程。已有可复用的
plain 格式时，六项直接对照均以 plain 更快。

[安装与使用](../../INSTALL) · [源码清单](../../source/WEB2C-SOURCES.md) ·
[检查和诊断](phase3-checks.json) · [宏对照](phase3-macro.json) ·
[布局实验](phase3-layout.json) · [回放](phase3-replay.json) ·
[读取轨迹](phase3-replay.trace.gz) · [逐轮计时及队列统计](phase3-prefetch.json)

## 先修复同步版本

1. **完整工具链**。补齐 TeX Live r39133 的 Web2C 程序、测试、手册及依赖。
   直接检查 C 头文件，适配 ptexenc 1.3.4dev。最初完整检查有两个日文
   MetaPost 测试跳过。先解析外部 eptex 和 euptex 的格式，再切换测试配置，
   每次删除旧 MPX。由此发现首次生成 MPX 后目录缓存不可见，在
   [mpost.w](../../source/texk/web2c/mplibdir/mpost.w) 中于成功生成后失效缓存。
   保留上游 `xetex.web` 和 Web2C 生成流程。
2. **所有权**。同一最小格式任务，旧版 LSan 报告 126 个分配共 3,522 字节，
   其中 24 次配置续行占 1,800 字节。按栈修复续行及 EOF、未被哈希引用的
   ls-R 目录、路径展开、列表去重及临时数组、变量字符串、主输入名和格式扩展名。
   缺文件早退又暴露了 16 字节的目录链接查询数组。哈希共享的目录字符串仍由库保留。
   [旧栈](phase3-checks.json)中的行号对应修复前版本。
   [最小真实任务](../test_format_leaks.py)的写入、读取、错误头、缺文件、
   嵌套搜索和重复目录均未再报告泄漏。
3. **宏退化**。复制 `macro-expansion` 到空目录，用 `\elapsedtime` 标记首行、
   导言结束和循环结束。CPU 12 上，第 0、2 阶段到首行的中位数约
   248、249 ms，展开循环分别为 1.521、1.577 s。计时器启动前和最后一个
   标记以后的时间共同计入 `rest_s`，不能单独当作退出耗时。
   两个版本共用解释器主体对象，替换启动、初始化对象及对应库后，循环为
   1.500、1.569 s。只重排同一批修复版对象也能得到 1.483 和 1.583 s。
   glibc 分配探针对前两组分别记录 805,291 和 805,292 次 malloc，
   两组 calloc 和 realloc 次数相同。分配量差异很小。主机拒绝 perf
   硬件事件，无法从本次实验断言具体缓存失效率。

[链接顺序](../../source/texk/web2c/xetexdir/am/xetex.am)改为解释器主体在前。
保留符号的同步构建对宏用例采样三次，每秒 500 次。2,921 个样本中，
1,707 个独占样本归入展开，getnext 自身有 701 个样本。未合入第 2 阶段的
取词捷径。相对第 0 阶段修复版，冻结的同步参考在 CPU 12、17 上分别快
2.33%、2.08%，均胜出六对。AMS 指南首测慢 3.46%（111 ms），换核复测快
0.08%。清华论文和多语言数学用例的慢样本及复测也全部保留。
[宏对照](phase3-macro.json)中 `phase0_vs_sync` 复用第二阶段工具，
`before` 和 `macro` 分别指第 0 阶段和本阶段同步参考。

接入线程库后，关闭预读的中间构建在两核上又慢了 4.32%、4.22%。
相同解释器目标文件的 getnext 地址从 `0xb43d0` 移到 `0xb4440`。
只把代码段对齐到 64 字节，循环中位数从 1.580、1.615 s 回到
1.479、1.480 s。正式源码在 [xetex.h](../../source/texk/web2c/xetexdir/xetex.h)
给 Linux x86-64 上支持 GNU 属性的编译器声明 64 字节对齐的 expand，
无须修改生成 C。最终关闭预读的复测分别慢 0.31%、快 1.15%。
此结果依赖工具链和处理器，换平台需重测。

## 从读取间隔估算上限

同步验收完成后才测预读。[探针](format-trace.c)在内存中记录每次读取的
未压缩偏移、长度、距上次返回的间隔和本次耗时，进程退出时写出。
[原始轨迹](phase3-replay.trace.gz)按轮拼接这四列，时间单位为 ns。
一次预热后测五轮，每轮均为 31,483 次、39,764,916 字节，XDV 与同步对照一致。
[块测量](format-chunks.c)使用相同捆绑 zlib、1 MiB 输入缓冲，逐轮轮换块长，
记录每块偏移、长度、解码和首次写入目标缓冲的复制时间。各轮 CRC32 均为
`bbf531f1`，另用 Python 解压核对。

[回放器](phase3_replay.py)令生产和消费从第一次读取同时开始。生产者等上一块
完成且对应槽释放后开始解码。消费者按请求只加一次恢复间隔，等待所需块，
按字节比例分摊复制成本，用完一块才释放槽。下表为相对实测同步读取区间
节省时间的中位数，单位 ms。模型省略创建和锁开销，块测量和正式解码路径
也有差异，数据仅用于选择原型。

| 块长 | 2 槽 | 4 槽 | 8 槽 |
| --- | ---: | ---: | ---: |
| 64 KiB | 0.17 | 2.34 | 7.16 |
| 256 KiB | 2.82 | 10.32 | 29.14 |
| 512 KiB | 7.74 | 26.33 | 46.70 |
| 1 MiB | 21.24 | 45.31 | 80.76 |

最优配置超过每轮 15 ms 的进入门槛。先用 GNU ld 隔离桥接原型验证
（该桥接已并入 [bangtex-format.c](../../source/texk/web2c/xetexdir/bangtex-format.c) 并移除冗余副本）。
修订原型有五个上游项目达标，再接入正式构建并独立复测。
原始计时中的 `initial_prototype` 保留了修正截断边界之前的样本。

## 预读边界和失败顺序

- [构建检测](../../source/texk/web2c/configure.ac)限定 Linux、捆绑 zlib
  和可链接的 pthread、pread。只有开关值恰好为 `1`、普通文件、偏移为零、
  gzip 魔数吻合才尝试启动。主线程用 pread 判断，不消耗输入。分配、初始化
  或创建线程失败时继续使用原同步句柄。写格式、plain 和不支持的平台走同步路径。
- [字节流](../../source/texk/web2c/xetexdir/bangtex-format.c)独占描述符。
  [生产者](../../source/texk/web2c/xetexdir/format-prefetch.c)只读文件、调用
  inflate、发布有序的字节及该段末尾的状态。8 个 1 MiB 输出槽以外还有
  1 MiB 压缩输入缓冲、zlib 状态和线程栈。互斥量和条件变量保护槽的发布和归还。
  工作线程不读取 TeX 全局变量，不发诊断。资源释放时先通知停止并唤醒，
  再 join，销毁解码器并关闭描述符。取消是协作式的，进行中的文件读取仍须返回。
- 主线程模拟捆绑 zlib 1.2.8 的可见范围。新 gzip 成员和小请求填充
  2 MiB 缓冲，大请求可能直接解码。状态随字节前缀保存，只有对应的同步请求
  会看到该错误。大请求超过环容量时分段消费。提前拒绝头部时保留原诊断，
  未使用成员的错误不会覆盖它。差分测试发现，直接读取恰好填满目标时，
  同步 zlib 可能尚未检查缺失的尾部。已对齐这个行为。已经消费的输入绝不重放。
- 单独开启统计的启动页 XDV 实验，五轮中位数为启动 0.108 ms、消费等待
  45.40 ms、复制 33.11 ms、生产者等待空槽 45.15 ms，峰值 8 槽。
  这些区间可以重叠。全进程峰值 RSS 中位数为同步 217,752 KiB、预读
  218,952 KiB。峰值出现的时间可能晚于释放队列的时间。再次测量时还核对了
  最小 `-ini` 任务，开启开关写出的 gzip、plain 各自与同步参考逐字节一致，
  见 `repeat_stats.write_sha256`。

## 正常 PDF 工作流

Linux x86-64、AMD EPYC 7763、GCC 13、TeX Live 2023、私有 XeLaTeX 格式。
[原始数据](phase3-prefetch.json)记录二进制、格式、字体和基线指纹，逐步
墙钟、CPU、峰值内存及 CPU 亲和性。每组固定同一对核心，项目分组同时运行，
另有回归及构建负载。同项目的变体串行运行，每次使用空目录，保持原 PDF
管道和外部工具顺序。各一次预热后六对交替 AB/BA。每次都校验输入与
[第 0 阶段](../baselines/phase0-linux.json)的逐轮断言和输出，比较在计时区间外完成。

下表为冻结同步 gzip 和正式开启预读的总耗时中位数。
收益按两列中位数之比计算。末列是单独六对实验中，正式默认路径相对同步参考的收益。

| 项目 | 同步 s | 预读 s | 收益 | 胜出 | 关闭时收益 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 启动页 | 0.643 | 0.569 | 11.44% | 6/6 | −0.57% |
| 宏展开 | 2.130 | 2.062 | 3.16% | 6/6 | −0.76% |
| 清华论文 | 8.758 | 8.481 | 3.16% | 6/6 | +0.25% |
| Beamer 会议稿 | 10.964 | 10.753 | 1.92% | 6/6 | −0.72% |
| 国际象棋讲义 | 15.031 | 14.890 | 0.94% | 5/6 | −0.13% |
| 考试表格 | 4.949 | 4.695 | 5.13% | 6/6 | −0.50% |
| AMS 指南 | 3.279 | 3.088 | 5.84% | 6/6 | +0.42% |
| 索引手册 | 4.013 | 3.761 | 6.27% | 6/6 | +0.22% |
| 多语言数学 | 2.418 | 2.247 | 7.04% | 6/6 | −0.73% |
| IEEE 论文 | 1.470 | 1.324 | 9.97% | 6/6 | +0.38% |

正式门槛只计六个上游项目。清华论文、考试表格、AMS 指南和 IEEE 论文
各快至少 2% 且至少胜出五对，超过至少两个项目的要求。十项均无同时慢于
对照 2% 和 15 ms 的退化。启动页、宏展开和两个本地复杂用例均未用于达标计数。
各项预读总耗时的样本标准差为 0.024 至 0.108 s。清华论文的进程树 CPU
中位数从 9.29 变为 9.30 s，IEEE 论文从 1.47 变为 1.48 s。节省的主要是
等待结果的墙钟时间。
六项已有 plain 文件的对照中，gzip 预读耗时高 5.86% 至 12.39%，
每项六对均以 plain 更快。该对照排除了创建和校验缓存的成本。
首次建缓存的开销见[第二阶段](phase2.md)。本次结果只覆盖一台机器和热文件缓存。

## 验收记录

- [检查清单](phase3-checks.json)列出完整构建的程序、逐项原生测试名、
  回归指纹和时间。完整 Web2C 94 + 16 + 2 项、Kpathsea 6 项全过。
  日常 `check-bangtex` 5 项，日常目录的通用 `check` 91 + 16 + 2 项全过。
  无跳过。干净副本强制 `bangtex_cv_fmt_prefetch=no` 时，指定开关仍通过
  5 项，二进制无 pthread_create 引用。另建完整目录并分别增量重建，
  日常产物哈希不变。源码在仓库内，验证依赖本机已安装的 TeX 工具和字体。
- 引入线程前的 gzip 和 plain、修订原型 gzip、正式版默认 gzip、启用预读
  的 gzip 和带开关的 plain 各通过 quick 14 项、full 77 项 482 页及
  stress 4 项两遍，种子 20261213。十个项目的 25 轮 XDV 逐字节一致。
  正式版关闭、开启预读各通过 80 项 Python 测试。
- [23 组真实格式差分](phase3_faults.py)比较退出状态、标准输出、标准错误、
  日志和残余产物，仅归一化诊断中的可执行文件路径。涵盖 CRC、截断、
  2 MiB 边界两侧、坏头、多个成员、未使用的坏成员及同路径恢复。
  [独立测试](prefetch-test.c)另覆盖大于环容量的请求、零长度、IO 错误、
  分配和创建失败、重复关闭、32 次立即退出或满队列取消。
- 队列和实际流接口通过 ASan、UBSan、LSan、TSan。TSan 在此主机有偶发
  启动失败，提示 `unexpected memory mapping`。首次验收独立测试时两次在进入
  main 前失败，第三次完整通过。加强满队列通知检查后，独立测试复跑一次通过。
  真实引擎的 TSan 构建只插桩预读、流和桥接，
  启动页一次通过。未禁用 ASLR 或修改内核参数。解释器、适配层、预读及
  七个 Kpathsea 文件的 ASan/UBSan 构建通过 quick。quick 禁用泄漏报告，
  最小真实任务与独立流测试单独启用 LSan。第三方静态库没有全部重新插桩。

## 复跑步骤

从仓库根目录使用 Bash。按 [INSTALL](../../INSTALL) 和
[第 0 阶段说明](../PHASE0.md) 准备私有格式、依赖、字体和离线项目。
仅核对回放时无需构建引擎。以下命令使用新目录，GNU ld 和 GCC。
`taskset` 的核心编号按实际机器调整。为减少干扰，可在空闲机器上依次运行。

~~~bash
set -e
src="$PWD/benchmarks/profiling"
python3 -B "$src/phase3_replay.py" --verify --output "$src/phase3-replay.json"
unset BANGTEX_FMT_PREFETCH TEXMFCNF
./build.sh --parallel
./build.sh --full --parallel
web="$PWD/build/bangtex-obj/texk/web2c"
make -C "$web" check-bangtex
make -C "$web" check
make -C build/full-obj/texk/web2c check
make -C build/full-obj/texk/kpathsea check
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/bangtex"
fmt="$PWD/build/formats/xelatex.fmt"
export BANGTEX_TEST_ENGINE="$engine" XETEX_TEST_ENGINE="$engine"
export XETEX_TFM_TEST_ENGINE="$engine" XETEX_TEST_FORMAT="$fmt"
BANGTEX_FMT_PREFETCH=0 python3 -B -m unittest discover -s benchmarks
BANGTEX_FMT_PREFETCH=1 python3 -B -m unittest discover -s benchmarks
out=$(mktemp -d "$PWD/build/phase3-repeat.XXXXXXXX")
diagnostic=(make -s -C "$web" -o Makefile -f Makefile -f "$src/phase3.mk")
for target in phase3-sync format-trace prefetch reader-stats reader-tsan; do
  "${diagnostic[@]}" "$target" OUT="$out/$target"
  ln -s "$PWD/build/xdvipdfmx" "$out/$target/xdvipdfmx"
done
strip "$out/phase3-sync/bangtex" "$out/prefetch/bangtex"
sync="$out/phase3-sync/bangtex"
taskset -c 12 python3 -B "$src/phase3_replay.py" --engine "$sync" --format "$fmt" \
  --probe "$out/format-trace" --output "$out/replay.json"
args=(--before "$sync" --format "$fmt")
taskset -c 12,13 python3 -B "$src/phase3_stats.py" "${args[@]}" \
  --engine "$out/reader-stats/bangtex" --output "$out/stats.json"
python3 -B "$src/phase3_faults.py" "${args[@]}" --engine "$engine" --output "$out/faults.json"
~~~

`phase3-sync` 从当前源码单独编译不含预读的字节流，用于同机复核。
本报告的历史参考则是在接入前冻结的完整构建，SHA-256 为
`de6b678074a8914053f8e1ab1085f3c7d92544745a42ab7f8ff0603995819ca9`。
正式二进制为 `8cc63a084e2b180458680ac620152f6c5ae72c3acb9c70108eb8ad4884031667`。
重建后不能假定地址、哈希或耗时与历史相同。若要隔离开关本身，
可令下列命令的 `--before` 和 `--engine` 同指正式版。

~~~bash
base=benchmarks/baselines/phase0-linux.json
for action in timing off xdv; do
  taskset -c 12,13 python3 -B "$src/phase3.py" "$action" "${args[@]}" \
    --engine "$engine" --baseline "$base" --output "$out/$action.json"
done
taskset -c 12,13 python3 -B "$src/phase3.py" plain "${args[@]}" --engine "$engine" \
  --baseline "$base" --case startup-page --case macro-expansion --case ams-guide \
  --case indexed-handbook --case polyglot-math --case ieee-paper --output "$out/plain.json"
taskset -c 12,13 python3 -B "$src/phase3.py" timing "${args[@]}" \
  --engine "$out/prefetch/bangtex" --baseline "$base" --output "$out/prototype.json"
~~~

`timing` 要跑完整十项才给出通过结论。若字体或格式摘要不同，先在同机
用同步版本生成成功的 full 报告并传给 `--baseline`。回归命令如下。

~~~bash
plain=$(python3 -B "$src/fmt_cache.py" "$fmt" --cache-dir "$out/cache")
for variant in sync off on plain; do
  bin="$engine"
  selected="$fmt"
  unset BANGTEX_FMT_PREFETCH
  case "$variant" in
    sync) bin="$sync" ;;
    on) export BANGTEX_FMT_PREFETCH=1 ;;
    plain) export BANGTEX_FMT_PREFETCH=1; selected="$plain" ;;
  esac
  for group in quick full stress; do
    repeats=1
    if test "$group" = stress; then repeats=2; fi
    result="$out/$variant-$group.json"
    python3 -B benchmarks/bench.py run --engine "$bin" --format "$selected" \
      --profile "$group" --seed 20261213 --check-convergence --warmups 0 \
      --repeats "$repeats" --output "$result"
    if test "$variant" != sync; then
      python3 -B benchmarks/bench.py compare "$out/sync-$group.json" "$result"
    fi
  done
done
~~~

以下独立测试用捆绑 zlib 比较 gzread 的返回值、字节内容和关闭状态。
线程检查与地址检查分开构建。任何竞争报告、超时或进入 main 后的异常
都属于失败。若 TSan 在 main 前因地址映射启动失败，保留日志并单独重跑。

~~~bash
xe="$PWD/source/texk/web2c/xetexdir"
z="$PWD/build/bangtex-obj/libs/zlib"
for san in address,undefined thread; do
  gcc -no-pie -g -O1 -fno-omit-frame-pointer -fsanitize="$san" -pthread \
    -DBANGTEX_HAVE_PREFETCH=1 -I"$xe" -I"$z/include" "$xe/bangtex-format.c" \
    "$xe/format-prefetch.c" "$src/prefetch-test.c" \
    -Wl,--wrap={pthread_create,pthread_cond_wait,read,calloc} "$z/libz.a" -o "$out/test-$san"
  (cd "$out" && ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
    TSAN_OPTIONS=halt_on_error=1 timeout 90 "./test-$san")
done
"${diagnostic[@]}" phase2-sanitize OUT="$out/san"
"${diagnostic[@]}" sanitize-lookup OUT="$out/san"
ln -s "$PWD/build/xdvipdfmx" "$out/san/xdvipdfmx"
export BANGTEX_FMT_PREFETCH=1
ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  python3 -B benchmarks/bench.py run --engine "$out/san/lookup" --format "$fmt" \
  --profile quick --seed 20261213 --check-convergence --warmups 0 --repeats 1 \
  --output "$out/san-quick.json"
python3 -B benchmarks/bench.py compare "$out/sync-quick.json" "$out/san-quick.json"
BANGTEX_TEST_ENGINE="$out/san/lookup" UBSAN_OPTIONS=halt_on_error=1 \
  python3 -B -m unittest discover -s benchmarks -p test_format_leaks.py
cp benchmarks/synthetic/startup-page/main.tex "$out/"
(cd "$out" && TSAN_OPTIONS=halt_on_error=1 timeout 60 reader-tsan/bangtex \
  -no-pdf -progname=xelatex -fmt="$fmt" -halt-on-error main.tex)
~~~

宏诊断的对照方法见[第二阶段](phase2.md)中保留第 0 阶段构建的步骤。
历史重链实验使用同一 `xetex-xetex0.o`，按版本替换 `xetexextra.o`、
`xetexini.o`、`libxetex.a` 并固定 Kpathsea，然后只改变对象顺序。
`first` 把主体移到最前，`early` 把主体放在启动和 SyncTeX 对象之后，
`ini` 将初始化对象和主体都移到前面。`pc64` 等用 GNU objcopy 的
`--set-section-alignment .text=64` 等参数处理主体的临时副本。
`noplt` 仅对预读对象使用 `-fno-plt`，`fast64` 仅对齐 getnext。
对照工具允许重复传入位于不同目录的 `--variant`。需要分配次数时
单独启用 glibc 探针，其结果不进入性能验收。

~~~bash
unset BANGTEX_FMT_PREFETCH
cc -O2 -shared -fPIC "$src/format-alloc.c" -o "$out/count.so"
taskset -c 12 python3 -B "$src/phase3_layout.py" --variant "$sync" --variant "$engine" \
  --format "$fmt" --output "$out/layout.json"
taskset -c 12 python3 -B "$src/phase3_layout.py" --variant "$sync" --variant "$engine" \
  --format "$fmt" --allocator "$out/count.so" --output "$out/alloc.json"
~~~
