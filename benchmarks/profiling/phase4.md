# 第 4 阶段 · 文件查找和重复编译

在本机的普通 PDF 流程中，加速 ls-R 建表让清华论文、试卷和 IEEE 论文的
总耗时中位数分别降低 **3.48%、2.99% 和 7.35%**。三个项目均胜出六对。
BangTex 默认采用新建表方式。设 `BANGTEX_FAST_LSR=0` 可切回原路径。
其他 Web2C 工具和全进程查找失败缓存的默认值保持不变。

项目导言区缓存需要显式启用。它适合导言区耗时较长、反复修改正文的可信项目。
首次准备需要额外的格式转储、试载和校验，短导言区即使命中也可能更慢。
[使用说明](../../INSTALL)和[两轮示例](preamble-example)给出了完整命令。
gzip 预读仍默认关闭。这里的缓存每轮都从正文开头执行，未实现局部重排。

## 启动成本

[测量脚本](phase4_survey.py)对 17 个项目各执行首次编译和原目录重编译，
每种格式共 74 轮 TeX。每个项目按自己的配方运行外部程序。
[探针](phase4-lookup.c)记录墙钟时间，分组固定核心采集。
[原始记录](phase4-survey.json)中，plain、gzip 与无探针 plain 对照的各轮
XDV、最终 PDF 指纹和适用的诊断、辅助文件检查一致。

| 旧版 plain 路径 | 每轮中位数 | 说明 |
| --- | ---: | --- |
| Kpathsea 初始化数据库 | 133.20 ms | 每轮一次 |
| 读入并构造 ls-R | 132.54 ms | 每轮三个数据库 |
| 其中的哈希插入 | 85.40 ms | 每轮 231,852 次 |
| 其中的逐行读取 | 18.58 ms | 每轮 259,577 次 |
| 目录缓存查询 | 0.59 ms | 每轮 51 至 7,189 次 |
| FcInit | 28.93 ms | 每轮一次 |
| FcFontList | 12.82 ms | 每轮一次 |

上表含嵌套调用和探针开销，不能相加或直接当成可节省时间。
[独立 CPU 采样](phase4-cpu.json)覆盖 15 个项目，plain 格式、首轮 XDV、
每项三次、500 Hz。启动页的 487 个独占样本中有 262 个归入查找，
198 个归入格式恢复。因而先处理每轮重复的哈希插入。

[建表代码](../../source/texk/kpathsea/db.c)为新数据库临时申请 64,007 个
桶尾指针，64 位机器上约 500 KiB。所有 ls-R 共用这张表，按原顺序尾插，
避免每次遍历冲突链。[节点和文件名](../../source/texk/kpathsea/hash.c)
一次分配，目录字符串仍可共享。建表完成即释放桶尾表，分配失败则全程使用
原算法。别名、生成文件的动态插入和查找沿用原路径。没有跨进程索引。

## 普通 PDF 验收

[串行计时](phase4-index.json)比较冻结的优化前构建和包含 XDV 修复的最终构建。
Linux x86-64，AMD EPYC 7763，CPU 12、13，使用同一 gzip 格式和驱动，
关掉预读，每轮生成 PDF。每项预热一对，然后交替 AB/BA 六对。
各次从空目录开始，校验输入和第 0 阶段输出，校验耗时排除在外。
表中为工作流墙钟时间的中位数和样本标准差，单位为秒。降幅为正表示更快。

| 项目 | 冻结版 | 最终版 | 降幅 | 胜出 |
| --- | ---: | ---: | ---: | ---: |
| startup-page | 0.707 ± 0.033 | 0.662 ± 0.025 | 6.42% | 6/6 |
| macro-expansion | 2.219 ± 0.188 | 2.238 ± 0.054 | −0.84% | 3/6 |
| thu-dissertation | 8.853 ± 0.255 | 8.545 ± 0.225 | 3.48% | 6/6 |
| beamer-conference | 11.208 ± 0.152 | 11.048 ± 0.083 | 1.42% | 4/6 |
| chess-lecture | 15.500 ± 0.116 | 15.338 ± 0.254 | 1.05% | 5/6 |
| exam-table | 4.538 ± 0.121 | 4.403 ± 0.071 | 2.99% | 6/6 |
| ams-guide | 2.994 ± 0.026 | 2.934 ± 0.065 | 2.01% | 4/6 |
| indexed-handbook | 3.807 ± 0.111 | 3.677 ± 0.176 | 3.40% | 5/6 |
| polyglot-math | 2.389 ± 0.036 | 2.276 ± 0.064 | 4.71% | 6/6 |
| ieee-paper | 1.454 ± 0.090 | 1.347 ± 0.041 | 7.35% | 6/6 |

沿用[第 3 阶段门槛](phase3.py)，至少两个上游项目各快 2% 且至少胜出五对。
AMS 指南只胜出四对，本地项目也不计入门槛。宏展开中位数慢 18.6 ms，
未同时超过 2% 和 15 ms 的退化线。原始记录含各步 CPU 时间和峰值 RSS。
十个项目的最高单步 RSS 从 294,584 降至 292,424 KiB。以上只代表这台机器、
这份 TeX 文件树和热文件缓存条件。

## 多轮工作流

[工作流计时](phase4-workflow.json)使用同一最终引擎，保留固定 TeX 轮数和
BibTeX 顺序。每轮测量先在新目录、空项目缓存中调用，再在原目录原样调用。
一次预热和六次正反交替，表中为首次 / 原样重编译的中位数，单位为秒。
这里的“首次”包含建立项目缓存的时间，操作系统文件缓存未清空。
每轮 PDF 加 plain 的组合使用 [fmt_cache.py](fmt_cache.py) 每次调用校验一次。
仅末轮 PDF 的各列走实际 [bangtex-multipass](../../tools/bangtex-multipass)
命令，计入 Python 启动、校验、转储、试载与文献工具时间，PDF 指纹在计时后核对。
原始数据还列出各次 CPU、RSS、缓存字节数和耗时波动。

| 工作流 | 多语言数学，2 轮 | BibTeX，3 轮 | IEEE，2 轮 |
| --- | ---: | ---: | ---: |
| 每轮 PDF，gzip | 2.166 / 2.152 | 1.902 / 1.902 | 1.297 / 1.294 |
| 每轮 PDF，plain 缓存 | 2.112 / 1.965 | 1.747 / 1.611 | 1.259 / 1.134 |
| 仅末轮 PDF，gzip | 1.974 / 1.968 | 1.494 / 1.494 | 1.105 / 1.091 |
| 仅末轮 PDF，plain 缓存 | 1.915 / 1.783 | 1.305 / 1.167 | 1.042 / 0.908 |
| 每轮 PDF，单独开启 gzip 预读 | 2.004 / 1.992 | 1.681 / 1.662 | 1.138 / 1.141 |
| 仅末轮 PDF，预编译导言区 | 2.309 / 1.062 | 2.102 / 1.292 | 未启用 |

- 原样编译时，仅省去中间 PDF 驱动节省 8.57% 至 21.43%，单独复用
  plain 节省 8.68% 至 15.29%。组合节省 17.16%、38.65%、29.79%。
  仅开 gzip 预读分别节省 7.42%、12.60%、11.79%。不将几种收益相加。
  需要回读中间 PDF 或依赖驱动副作用的项目必须保留每轮 PDF。
- 对比同样仅末轮 PDF 的 plain 缓存，多语言数学在首次调用多花 394 ms，
  命中后节省 721 ms（40.45%），再命中一次就能抵消首次成本。BibTeX
  样例的导言区只有一行文档类声明，首次多花 797 ms，命中仍慢 125 ms
  （10.73%），应选普通 plain 缓存。以上按两组中位数之差估算。
- IEEE 保留原文。另两个项目仅在临时目录按[已核对的行号](phase4_workflow.py)
  分离导言区，各组用同一份分离后的源码，并核对原项目的输入哈希和最终指纹。
  预编译组逐次断言首次建成、第二次命中，回退也视为该组测量失败。

## 静态导言区的使用边界

[工具](../../tools/bangtex_preamble.py)要求显式的可信基础格式、项目配置、
私有缓存和独立导言区。主文件第一条命令为 `\input{preamble.tex}`，
导言区首行是 `\ifdefined\BangTexPreambleLoaded\expandafter\endinput\fi`。
正常编译照常读取导言区。预编译在相同工作目录和作业名下，从基础格式
加载允许的声明，设置标记后转储私有 plain 格式。正式编译始终传入原主文件。
只有预编译成功时守卫才跳过重复声明，原文行号、正文和每轮 shipout 保留。

- 命中前校验引擎、基础格式、项目路径、环境、声明的输入和已有格式的内容。
  记录器在预编译时额外记录 ls-R、别名、原生字体和映射文件。追踪实际读取的
  配置与宏包，核对展开后的搜索目录文件名、Fontconfig 清单和配置，检查同名
  文件遮蔽和同路径内容替换。环境只以摘要参与键计算。
- 发布前在临时目录试载格式，核对恢复标记，重新校验输入。
  先原子发布按内容命名的格式，再替换索引。损坏、失效或并发构建时保留旧代，
  已运行的任务可以继续读取。无任务使用时可删除缓存释放空间。
- 只接受[安装说明](../../INSTALL)列出的单行静态声明。未审核的声明、
  辅助文件读取、异常输出、导言区警告或准备失败会触发完整编译。
  同时请求 `--format-cache` 时可退回普通 plain 缓存。任何正文或 BibTeX
  错误均直接结束，避免重复执行写入。测试中含 Fandol 脚本警告的
  `cjk-paragraphs` 按预期回退。
- 适用条件是可信、经审核且编译期间稳定的类、宏包、字体和输入。
  声明检查和记录器不能证明任意 TeX 代码没有副作用。不得把时间、随机值、
  动态输入或中间文件状态冻结进导言区。导言区的普通加载日志也不会在命中时重放。
  探针测得清华论文和 Beamer 原样重编译的导言区累计约为 4.61、1.57 秒，
  这些项目未纳入自动预编译范围。测量中的正文位置标记只用于归因。

## 连续编辑和回归

[连续编辑脚本](phase4_edits.py)对同一份源码分别保留普通编译和预编译的
历史目录，逐轮比较退出状态、关键诊断、辅助文件、XDV 和收敛轮次。每个状态
再从只含源文件的干净目录重编，核对最终 PDF 指纹及辅助文件。另调用两种
实际多轮命令核对输出并计时。[5 个项目的 22 个状态](phase4-edits.json)
全部匹配，共 38 轮，含 5 次首次准备、15 次命中和 2 次失效重建。

| 操作 | 导言区准备耗时 | plain 总耗时 | 预编译总耗时 | 缓存总字节 |
| --- | ---: | ---: | ---: | ---: |
| 多语言数学，首次 | 1.489 s | 1.939 s | 2.397 s | 40,246,543 |
| 修改正文 | 0.200 s | 1.793 s | 1.112 s | 40,246,543 |
| 新增并使用导言区命令 | 1.488 s | 1.814 s | 2.382 s | 80,493,130 |
| 仅改导言区命令的值 | 1.482 s | 1.835 s | 2.464 s | 120,739,717 |
| 撤销并复用第一版 | 0.209 s | 1.806 s | 1.135 s | 120,739,717 |
| 修改首章 | 0.190 s | 0.861 s | 0.979 s | 39,780,386 |
| 正文同路径替换字体 | 0.181 s | 0.576 s | 0.701 s | 39,780,386 |
| 正文同路径替换图片 | 0.183 s | 0.592 s | 0.721 s | 39,802,445 |

准备耗时由单独的依赖校验或重建调用测得，实际命令总耗时已经包含自身的准备。
每次编辑只计一次，适合定位成本。性能判断使用上节六轮结果。
正文加载的字体、图片和章节在每次编译时重读。导言区加载的字体同路径替换
则必须重建，[单独的原生字体测试](../test_phase4.py)验证了这一点。
该组还覆盖哈希冲突、跨库顺序、申请桶尾表失败、搜索路径改变、本地类遮蔽、
并发发布、试载失败、损坏恢复、保留时间戳的依赖替换和首错不重试。

[验收记录](phase4-checks.json)含构建、基线和报告哈希、测试名称及格式故障详情。

- 冻结版与第 0 阶段 full 一致。最终版用新建表的 gzip 和 plain、旧建表的
  gzip 各跑 quick 14 项、full 77 项共 482 页、stress 4 项两遍，种子
  20261213，均开启收敛检查，全部匹配。以上回归用于核对正确性。
- [10 项共 25 轮 XDV](phase4-xdv.json)在冻结版 gzip、plain 及最终版
  gzip 预读开关、plain 上逐字节一致。23 个格式成功、故障和恢复场景的
  退出状态、诊断和产物与冻结版一致。
- 日常 `check-bangtex` 7 项，日常和完整 Web2C `check` 分别为 111 和
  114 项，两份 Kpathsea 各 6 项。预读关闭与开启分别通过 91 个 Python
  测试，无跳过。随附示例首次建缓存及再次命中时的 96 DPI 渲染均匹配。
- 扩展 UBSan 覆盖后发现 XDV 原生字体定义的 32 位字段可能未对齐。
  [修复](../../source/texk/web2c/xetexdir/XeTeX_ext.c)在转换字节序后用
  `memcpy` 写入。[Web2C 最小用例](../../source/texk/web2c/xetexdir/xetex-xdv-font.test)
  检查日志和两次字体定义中的索引、颜色、伸展、倾斜、加粗字节。
  修复后 ASan、UBSan 引擎通过 quick 14 项、原生格式 6 项和本阶段 9 项测试。
  LSan 单独检查两个最小真实引擎任务。插桩覆盖解释器、格式流、相关字体和
  查找代码，未覆盖所有第三方静态库。

## 复跑步骤

从仓库根目录运行 Bash，按 [INSTALL](../../INSTALL) 和[第 0 阶段说明](../PHASE0.md)
准备工具链、离线文档、字体和匹配的私有格式。设置 `BEFORE` 为事先冻结的
优化前 BangTex 绝对路径，保留其相邻的 `xdvipdfmx`。本次计时使用的旧引擎
和最终引擎 SHA-256 前八位分别为 `a2852b76`、`d0ff14a9`。
各项性能测试依次运行，按机器调整 CPU 编号。

~~~bash
set -e
unset TEXMFCNF BANGTEX_FAST_LSR BANGTEX_FMT_PREFETCH BANGTEX_PREAMBLE_RECORD
./build.sh --parallel
./build.sh --full --parallel
web="$PWD/build/bangtex-obj/texk/web2c"
make -C "$web" check-bangtex
make -C "$web" check
make -C build/full-obj/texk/web2c check
make -C build/bangtex-obj/texk/kpathsea check
make -C build/full-obj/texk/kpathsea check
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/bangtex"
fmt="$PWD/build/formats/xelatex.fmt"
src="$PWD/benchmarks/profiling"
out=$(mktemp -d "$PWD/build/phase4-repeat.XXXXXXXX")
export BANGTEX_TEST_ENGINE="$engine" XETEX_TEST_ENGINE="$engine"
export XETEX_TFM_TEST_ENGINE="$engine" XETEX_TEST_FORMAT="$fmt"
BANGTEX_FMT_PREFETCH=0 python3 -B -m unittest discover -s benchmarks
BANGTEX_FMT_PREFETCH=1 python3 -B -m unittest discover -s benchmarks
plain=$(python3 -B "$src/fmt_cache.py" "$fmt" --cache-dir "$out/cache")
~~~

下列回归命令也可以在没有旧二进制时用 `BEFORE="$engine"` 执行，
此时参考组通过环境变量选择旧建表方式。后面的跨版本计时和故障对照需要
真正冻结的旧构建。格式、字体或项目哈希变化时先审核环境差异。

~~~bash
for variant in reference gzip plain disabled; do
  bin="$engine"
  selected="$fmt"
  export BANGTEX_FAST_LSR=1
  case "$variant" in
    reference) bin="$BEFORE"; export BANGTEX_FAST_LSR=0 ;;
    disabled) export BANGTEX_FAST_LSR=0 ;;
    plain) selected="$plain" ;;
  esac
  for group in quick full stress; do
    n=1
    if test "$group" = stress; then n=2; fi
    result="$out/$variant-$group.json"
    python3 -B benchmarks/bench.py run --engine "$bin" --format "$selected" \
      --profile "$group" --seed 20261213 --check-convergence --warmups 0 \
      --repeats "$n" --output "$result"
    if test "$variant" != reference; then
      python3 -B benchmarks/bench.py compare "$out/reference-$group.json" "$result"
    fi
  done
done
unset BANGTEX_FAST_LSR
base="$out/reference-full.json"
python3 -B benchmarks/bench.py compare benchmarks/baselines/phase0-linux.json "$base"
args=(--engine "$engine" --format "$fmt" --baseline "$base")
taskset -c 12,13 python3 -B "$src/phase4_workflow.py" "${args[@]}" --output "$out/workflow.json"
taskset -c 12,13 python3 -B "$src/phase4_edits.py" "${args[@]}" --output "$out/edits.json"
if test "$BEFORE" != "$engine"; then
  taskset -c 12,13 python3 -B "$src/phase4_index.py" "${args[@]}" \
    --before "$BEFORE" --output "$out/index.json"
  python3 -B "$src/phase3.py" xdv "${args[@]}" --before "$BEFORE" --output "$out/xdv.json"
  python3 -B "$src/phase3_faults.py" --engine "$engine" --format "$fmt" \
    --before "$BEFORE" --output "$out/faults.json"
fi
~~~

诊断构建使用 GNU ld、GCC、Go 和 [gperftools](README.md)。
先将 `LIBPROFILER` 设为本机 libprofiler.so.0 的路径。
当前源码用 `BANGTEX_FAST_LSR=0` 可重测旧算法，去掉该设置可测新算法。

~~~bash
diagnostic=(make -s -C "$web" -o Makefile -f Makefile -f "$src/phase4.mk")
for target in phase4-lookup phase4-control; do
  "${diagnostic[@]}" "$target" OUT="$out/$target"
  ln -s "$PWD/build/xdvipdfmx" "$out/$target/xdvipdfmx"
done
BANGTEX_FAST_LSR=0 python3 -B "$src/phase4_survey.py" --engine "$engine" \
  --format "$fmt" --probe "$out/phase4-lookup/bangtex" --output "$out/survey.json"
cases=()
for c in startup-page macro-expansion thu-dissertation beamer-conference chess-lecture \
         exam-table ams-guide indexed-handbook polyglot-math ieee-paper cjk-paragraphs \
         many-inputs edit-chapters edit-font edit-image; do
  cases+=(--case "$c")
done
BANGTEX_FAST_LSR=0 python3 -B "$src/cpu.py" --engine "$out/phase4-control/bangtex" \
  --format "$plain" --libprofiler "$LIBPROFILER" --hz 500 --repeats 3 \
  "${cases[@]}" --output "$out/cpu.json"
"${diagnostic[@]}" phase2-sanitize OUT="$out/san"
"${diagnostic[@]}" phase4-sanitize OUT="$out/san"
ln -s "$PWD/build/xdvipdfmx" "$out/san/xdvipdfmx"
(
  export BANGTEX_TEST_ENGINE="$out/san/checked" TEXFORMATS="$PWD/build/formats:"
  export ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
  python3 -B benchmarks/bench.py run --engine "$BANGTEX_TEST_ENGINE" --format "$fmt" \
    --profile quick --check-convergence --warmups 0 --repeats 1 --output "$out/san-quick.json"
  python3 -B benchmarks/bench.py compare "$out/reference-quick.json" "$out/san-quick.json"
  for suite in test_native_fmt.py test_phase4.py test_format_leaks.py; do
    python3 -B -m unittest discover -s benchmarks -p "$suite"
  done
)
~~~
