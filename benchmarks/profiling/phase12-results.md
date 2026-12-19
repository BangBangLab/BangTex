# 第 12 阶段 · 组合结果与复跑方法

2026-12-19，Linux x86-64，AMD EPYC 7763。**同一台机器上，新发布版在 10 个项目的 60 对测量中全部更快，PDF 耗时降幅中位数为 18.94%。** 启动页每次少等 131 ms，清华论文一套多轮构建少等 1.10 s，棋谱讲义少等 1.24 s。各项目的峰值 RSS 减少约 128 MiB。

[分项记录](phase12.md)包含源码位置、诊断、失败原型及逐项复跑步骤。[连续编辑验证](phase12-edits.md)专门检查保留旧产物的风险。[安装说明](../../INSTALL)列出可用开关和平台条件。

## 直接使用

已有与引擎匹配的私有格式时，默认命令就包含哈希表按需清零、文件名索引、宏实参、原生字形与内存管理的改动。Linux 还会尝试以写时复制恢复重复的 Unicode 表项。使用捆绑 zlib-ng 的 Linux 构建在进程可用 CPU 至少为两个、常规 gzip 格式文件至少 2 MiB 等条件满足时自动预读。

~~~bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
./build/bangtex-pgo/bangtex -fmt="$PWD/build/formats/xelatex.fmt" \
  -no-shell-escape -halt-on-error paper.tex
~~~

- 日常构建将上面的可执行文件换成 `./build/bangtex`。格式和上游 WEB 源文件均未改动。新旧程序使用同一份私有格式。更新时应一起重建捆绑的 Kpathsea。
- 受容器 CPU 配额或其他任务影响时，可单独设 `BANGTEX_FMT_PREFETCH=0` 做同步对照。`BANGTEX_EQTB_COW=0` 关闭 Unicode 表共享，`BANGTEX_FAST_LSR=0` 选择旧的文件名索引构建路径。
- 仅对可信、多核 Linux 上的标准 TeX Live 工作流考虑下文的两个多轮选项。普通编译默认不启用。

## 新进程、完整 PDF 流程

[发布版配对数据](phase12-pgo.json)比较第 11 阶段的 `381c8a04` 和本次的 `124d1998`。[GCC 配对数据](phase12-gcc.json)比较起点 `15debc0e3` 对应的日常引擎 `8d2b38cc` 和新引擎 `3531e85f`。这些缩写中，起点是 Git 提交，其余均为可执行文件 SHA-256 前缀。两组都使用私有 `xelatex.fmt`（`d288cb3a`）、同一系统 xdvipdfmx 和相同字体。

| 项目 | 发布版，ms | 降幅 | 发布版 RSS，MiB | GCC，ms | 降幅 |
|---|---:|---:|---:|---:|---:|
| 启动页 | 526.5 → 395.3 | 24.92% | 208.1 → 79.4 | 549.6 → 408.5 | 25.68% |
| IEEE 论文 | 1124.6 → 838.1 | 25.48% | 210.6 → 82.4 | 1169.5 → 867.5 | 25.82% |
| 宏展开 | 1634.8 → 1511.2 | 7.56% | 208.1 → 79.4 | 2060.7 → 1862.2 | 9.63% |
| 多语数学 | 1870.3 → 1500.1 | 19.79% | 228.1 → 99.8 | 2008.8 → 1589.8 | 20.86% |
| AMS 手册 | 2510.5 → 2034.3 | 18.97% | 213.2 → 85.0 | 2637.1 → 2115.7 | 19.77% |
| 索引手册 | 2991.2 → 2425.8 | 18.90% | 211.7 → 83.1 | 3113.9 → 2470.4 | 20.66% |
| 试卷 | 3856.0 → 3053.1 | 20.82% | 209.7 → 81.2 | 4150.5 → 3102.5 | 25.25% |
| 清华论文 | 7444.9 → 6349.3 | 14.72% | 285.4 → 158.0 | 8021.9 → 6601.3 | 17.71% |
| Beamer 会议稿 | 9230.3 → 8299.0 | 10.09% | 210.9 → 82.9 | 10310.3 → 9126.3 | 11.48% |
| 棋谱讲义 | 13162.2 → 11921.1 | 9.43% | 210.6 → 82.4 | 14593.7 → 12949.1 | 11.27% |

每个项目、每组构建均为 6/6 更快。GCC 的项目降幅中位数为 20.22%。启动占比高的项目降幅较大。棋谱讲义花在宏展开和绘图上的时间较多，降幅只有 9.43%，节省的时间却是十项中最长的。两组测量分时进行，不能直接用它们的差值评判编译器。

### 统计口径

1. [phase3.py default](phase3.py) 清除性能开关，按两版各自默认值运行。每个项目固定两个逻辑 CPU，两版串行，各预热一次，随后 AB、BA 交替六对。不同项目分配不重叠的 CPU 并行跑。其他构建、测试及共享缓存会影响绝对用时。
2. 每个样本用新工作目录、固定时间与语言，执行项目定义的全部 TeX 和外部工具步骤，每轮 TeX 都输出 PDF。统计各步骤的墙钟耗时之和，不计准备目录和事后渲染比对。每次都核对输入摘要和完整的预期结果。没有删除系统文件页缓存。
3. 取各版 6 次总耗时的中位数。降幅为 `100 × (1 − 新版中位数 / 旧版中位数)`。汇总取十个降幅的中位数，每项权重相同。RSS 先取每次构建各步骤 `wait4` 高水位的最大值，再取六次的中位数。该指标无法表示同时存活进程的内存之和。
4. [单逻辑 CPU 复核](phase12-single.json)固定 CPU 32，仍用发布版默认值，新版在此条件下同步读格式。启动页 510.2 → 404.3 ms，IEEE 1103.2 → 880.2 ms，宏展开 1646.6 → 1543.3 ms。分别下降 20.76%、20.21%、6.27%，18/18 更快。单 CPU 亲和性只能说明本机禁用自动预读后的情况。

### 发布构建

[构建回执](phase12-release-build.json)保留编译器、训练输入、合并配置与各级二进制摘要，仓库根目录写为 `.`。Clang、LLD 和 BOLT 均为 18.1.3，`-O2`、ThinLTO、全引擎 IR PGO 和 BOLT 插桩，通用 x86-64。训练固定为宏展开、AMS 手册、混合双向文字和双栏浮动体，未使用留出的棋谱、试卷、启动页。BOLT 记录包含 `getnext`、`expand` 和 `macrocall`。

原发布目录的旧 `build.json` 仍指向第 9 阶段。核对文件摘要后找到了与旧二进制匹配的第 11 阶段回执。保留原程序、两份旧回执、校验器和驱动链接于本地 `build/phase12/release-before/`。验证通过后在 `build/bangtex-pgo/` 内分别原子替换引擎和回执，保留同版校验器及驱动，增加指向私有格式目录的测试用链接。切换后验证版本并实际编译一页含 fontspec、连字和行内公式的文档。固定日期后与备份程序的 PDF、aux 逐字节相同。构建产物未进入 Git，未改动系统 TeX Live。

## 两个可选开关联合使用

[完整 CLI 测量脚本](bibtex_index.py)默认只请求提前加载 BibTeX 索引。新增的 `--prestart-pdf` 让候选还请求提前启动 PDF 驱动。每组内使用同一引擎，对照关闭两项。每项预热一对后交替六对，以下各行两种构建均为 6/6 更快。

| 已收敛项目 | 发布版关 → 开，ms | 降幅 | GCC 关 → 开，ms | 降幅 |
|---|---:|---:|---:|---:|
| 引文 | 847.55 → 641.70 | 24.29% | 851.07 → 632.20 | 25.72% |
| 双栏论文 | 1252.57 → 1001.39 | 20.05% | 1248.65 → 1010.83 | 19.05% |
| 引文，审计与 Zygote | 417.74 → 393.37 | 5.83% | 416.72 → 390.08 | 6.39% |
| 双栏论文，审计与 Zygote | 535.14 → 455.83 | 14.82% | 540.86 → 454.56 | 15.96% |
| 清华论文，审计与 Zygote | 2139.23 → 1887.26 | 11.78% | 2212.67 → 1947.51 | 11.98% |

[发布版逐次数据](phase12-joint-pgo.json)固定 CPU 28–31，[GCC 逐次数据](phase12-joint.json)固定 CPU 2–5。每次计入启动 Python、所有固定 TeX 轮次、中间 XDV、末轮 PDF、真实 BibTeX 及驱动退出。审计组还计入每次主管查询与导言区校验，并要求命中。预热已建好缓存并启动主管，停止主管和输出核对在计时外。

同一项目反复编译未修改的源码，保留已有产物。每次结束都对照首次计时的普通调用，检查标准输出、标准错误和仍存在的 `.pdf`、`.xdv`、`.aux`、`.bbl`、`.blg`、`.log` 的原始字节摘要。此检查无法证明每个文件都重新生成，也没有保存全部中间轮次。两个选项都允许条件不满足时回退。数据只衡量请求同时开启两项的总体效果，未记录每次是否实际命中各分支，不能与前表相加或外推到真实编辑。

仅在驱动、搜索路径、字体映射和文件名数据库稳定时使用。要求同一套标准 TeX Live 的 xdvipdfmx、bibtex、kpsewhich，明确的样式和本地数据库。若 TeX 会生成驱动配置、需要在过程中实时查看驱动诊断，或有自定义查找规则，保留普通路径。详情见[驱动预启动](pdf-prestart.md)和[索引预加载](bibtex-index.md)。

~~~bash
tools/bangtex-multipass --engine ./build/bangtex-pgo/bangtex \
  --format build/formats/xelatex.fmt --passes 3 --bibtex-after 1 \
  --prestart-pdf --preload-bibtex-index paper.tex
~~~

## 正确性与失败记录

[验证摘要](phase12-validation.json)保存完整及压力集每项的输入、预期结果摘要和页数，以及逐组运行的二进制、格式、报告摘要。`pool` 对应 GCC 日常构建，`release` 对应 LLVM 发布构建，`san` 对应组合插桩构建。每项预期结果摘要按 [bench.json_digest](../bench.py) 对 `oracle` 对象排序序列化后计算。

| 检查 | 实际结果 |
|---|---|
| 两版分别执行完整集及收敛检查 | 各 77/77，共 482 页，与本机第 9 阶段完整基线匹配 |
| 两版分别执行压力集及收敛检查 | 各 4/4，共 262 页，与本轮起点的 GCC 引擎匹配 |
| 日常树原生测试 | Web2C 119/119，Kpathsea 6/6 |
| 完整构建树原生测试 | Web2C 122/122，Kpathsea 6/6 |
| Python 测试，含第 6、7、8 阶段离线探针 | 两版各 187/187，无跳过 |
| ASan 与 UBSan | quick 14 项、另选 8 项、stress 4 项均通过，共 350 页，与对应基线匹配 |
| [XDV 字节对照](phase12-xdv.json) | 启动页、IEEE、AMS、多语数学和试卷的每轮 XDV 在五条加载路径均一致，两组构建的项目记录也相同 |
| [格式边界](phase12-eqtb-faults.json) | 发布版复测 23 组，旧版同步与新版强制预读的状态、诊断和产物一致，结果 JSON 与第七节相同 |
| [实际编辑与撤销](phase12-edits.md) | GCC 新旧版分别使用持续目录和干净目录，3 个项目 22 个状态，88 次构建、260 次 TeX、84 次 makeindex |

完整集比较页面尺寸、方向、文本、像素、辅助文件及各项目规定的行为。它允许时间戳等元数据差异。真实编辑另比较最终 PDF 和辅助文件的原始字节摘要以及链接。19 个非初始状态中，持续目录和干净目录的中间 PDF 序列每次都有差异，最终结果全部相同。这批单次检查不用于计算加速幅度。

XDV 五条路径依次设置旧版同步 gzip、新版预读 gzip、新版同步 gzip、新版读取 plain、旧版读取 plain。组合插桩覆盖解释器、初始化、格式恢复、原生字体及修改过的 Kpathsea 路径。组合测试设 `ASAN_OPTIONS=detect_leaks=0` 和 `UBSAN_OPTIONS=halt_on_error=1`，针对性泄漏检查另见[字体生命周期](native-text-lifetime.md)、[换行](native-text-locale.md)和[输入](native-text-input.md)。

### 测量和验证期间遇到的问题

- 首轮 Python 有六项需要可选探针而跳过。第 11 阶段加入的审计调用导致第 7 阶段离线 change file 失配，第 7、8 阶段未生成可执行文件。直接设置路径重跑有三个找不到文件的错误。对齐[探针插入位置](phase7.md)并重建，全套通过。修正只影响离线探针。
- 发布版最初在单独的目录，两个依赖默认格式的测试读到了系统 XeLaTeX 格式，池校验不匹配。全局设置 `TEXFORMATS` 又使两个使用系统 XeLaTeX 的比较器测试读到 BangTex 格式。最终移除全局覆盖，将引擎旁的 `formats` 目录链接到私有格式，让[测试辅助函数](../test_support.py)只为对应调用设置路径。两套引擎的测试均实际执行。
- 汇总脚本起初要求每个项目记录完全相同的工具清单，遇到索引手册的 makeindex 即停止。现按项目记录使用的工具名，把版本或摘要合并到 `tool_versions`，并核对同名工具一致。处理时保留每个项目的 CPU 亲和性与全部样本。
- 复核[编辑脚本](phase12_edits.py)时修正了对“未设置预读开关”的描述。旧版同步，新版按 CPU 和文件条件自动选择。该修正不改变输入、样本或结果。

## 复跑

在仓库根目录运行。参照 [INSTALL](../../INSTALL) 完成构建和格式生成。在变更前保留相同工具链的引擎及同目录驱动，用本机的旧引擎、相同私有格式和 `--profile full --check-convergence` 建立完整基线。以下本地路径可替换，输出目录须为新目录。若系统 CPU 编号不同，先调整 `taskset`。

~~~bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
src=$PWD/benchmarks/profiling
fmt=$PWD/build/formats/xelatex.fmt
base=$PWD/build/phase9-work/local-baseline-full.json
old=$PWD/build/phase12/release-before/bangtex
new=$PWD/build/bangtex-pgo/bangtex
out=$(mktemp -d "$PWD/build/phase12-repeat.XXXXXXXX")

# 如果需要独立构建，设 REBUILD_LLVM=1 并准备好原生导言区校验器
if test "${REBUILD_LLVM:-0}" = 1; then
  python3 -B "$src/llvm_pgo_bolt.py" build --work "$out/llvm" \
    --fmt "$fmt" --baseline "$base" --jobs 22
  bin="$out/llvm/bins/clang-thinlto-pgo-bolt"
  cp build/bangtex-preamble-check "$bin/"
  ln -s "$PWD/build/formats" "$bin/formats"
  new="$bin/bangtex"
fi

# 取一个项目复现默认配对，省略 --case 会串行执行全部十项
common=(--before "$old" --engine "$new" --format "$fmt" --baseline "$base")
taskset -c 40,41 python3 -B "$src/phase3.py" default "${common[@]}" \
  --case startup-page --output "$out/startup-page.json"
taskset -c 54,55 python3 -B "$src/phase3.py" xdv "${common[@]}" \
  --case startup-page --case ieee-paper --case ams-guide \
  --case polyglot-math --case exam-table --output "$out/xdv.json"
python3 -B "$src/phase3_faults.py" --before "$old" --engine "$new" \
  --format "$fmt" --output "$out/faults.json"
python3 -B benchmarks/bench.py run --engine "$new" --format "$fmt" \
  --profile full --check-convergence --warmups 0 --repeats 1 --output "$out/full.json"
python3 -B benchmarks/bench.py compare "$base" "$out/full.json"

joint=(python3 -B "$src/bibtex_index.py" --engine "$new" --format "$fmt" --prestart-pdf)
taskset -c 28-31 "${joint[@]}" bibtex-citations two-column-paper > "$out/ordinary.jsonl"
taskset -c 28-31 "${joint[@]}" --audited bibtex-citations two-column-paper \
  thu-dissertation > "$out/audited.jsonl"
~~~

压力集将 `--profile full` 改为 `--profile stress`，依次测旧版、新版并互相比对。日常版指定 `build/phase12/before/bangtex` 和 `build/bangtex`，使用相同基线和格式。原生检查和探针可按下列步骤复跑。完整树需先依 [INSTALL](../../INSTALL) 配置。

~~~bash
./build.sh --make --parallel
./build.sh --full --make --parallel
for tree in bangtex-obj full-obj; do
  make -C "build/$tree/texk/web2c" check
  make -C "build/$tree/texk/kpathsea" check
done

web=$PWD/build/bangtex-obj/texk/web2c
for target in phase6-probe phase7-probe phase8-probe; do
  make -C "$web" -o Makefile -f Makefile -f "$src/phase6.mk" \
    "$target" OUT="$out/$target"
  ln -s "$(command -v xdvipdfmx)" "$out/$target/xdvipdfmx"
done
make -C "$web" -o Makefile -f Makefile -f "$src/phase4.mk" \
  OUT="$out/san" phase2-sanitize phase4-sanitize
ln -s "$(command -v xdvipdfmx)" "$out/san/xdvipdfmx"
(
  export ASAN_OPTIONS=detect_leaks=0 UBSAN_OPTIONS=halt_on_error=1
  san=(python3 -B benchmarks/bench.py run --engine "$out/san/checked"
       --format "$fmt" --warmups 0 --repeats 1 --check-convergence)
  "${san[@]}" --profile quick --output "$out/san/quick.json"
  "${san[@]}" --profile full --case ams-guide --case ieee-paper --case polyglot-math \
    --case exam-table --case bilingual-thesis --case two-column-paper \
    --case image-atlas --case overlay-plots --output "$out/san/more.json"
  "${san[@]}" --profile stress --output "$out/san/stress.json"
)

unset TEXFORMATS
export XETEX_TEST_FORMAT="$fmt"
export BANGTEX_TEST_TRACE_ENGINE="$out/phase6-probe/bangtex"
export BANGTEX_TEST_PREAMBLE_PROBE="$out/phase7-probe/bangtex"
export BANGTEX_TEST_CHECKPOINT="$out/phase8-probe/bangtex"
for exe in "$PWD/build/bangtex" "$new"; do
  export BANGTEX_TEST_ENGINE="$exe" XETEX_TEST_ENGINE="$exe" XETEX_TFM_TEST_ENGINE="$exe"
  python3 -B -m unittest discover -s benchmarks -v
done
~~~

## 本轮停止依据

目前可复现的收益主要来自减少内存写入、链表遍历、重复塑形，以及把互相独立的工作重叠。若后续有不同的机器、工具链或项目，可以按同一口径重新判断。

- [AVX2 格式转换](phase12.md)在普通 PDF 上只省 0.23% 和 0.41%。通用发布版保留 zlib-ng 的运行时 SIMD。透明大页实验反而显著变慢，[libdeflate](libdeflate.md)虽能提高纯解码速度，却增加了完整启动时间和内存占用。
- [更多宏读取快路](macro-screen.md)未通过对照。[通用塑形线程池](phase1.md)受到立即读取排版结果的约束，[正文快照](phase8.md)的净收益估计有限。没有实现整机 Rust 改写。WEB 已转换为 C 编译，本轮更适合直接优化数据结构和访问次数。没有将未做的语言改写算作实验结果。
- [BibTeX 输出缓存与提前结束多轮流程](bibtex-index.md)缺少可靠的失效判据。保留全部轮次。两个既有的 [Graphite 换行问题](native-text-locale.md)另行记录，未改变相关排版语义。
- 以上为单台 Linux 机器和指定工作负载上的结果。没有独立低核机器或其他操作系统的性能数据。对资源受限环境和自定义工具链应保留回退路径。
