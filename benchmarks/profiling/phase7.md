# 第 7 阶段 · 复用长导言区的类初始化

在本机的固定轮次工作流中，[清华硕士论文](phase7-examples/thu-master-fandol)
和 [KOMA-Script 试卷](phase7-examples/scrartcl)通过了独立验收。每轮都生成 PDF 时，
与已校验的 plain 格式缓存相比，原样重编分别省时 **21.91%** 和 **35.17%**，
修改正文后分别省时 **21.97%** 和 **34.07%**。这两种配置需要显式选择。
正式引擎、格式协议、默认加载策略和正文处理保持原样。

[原始测量](phase7-data) · [归因和计时汇总](phase7-report.json) ·
[回归记录](phase7-checks.json) · [跟踪和旧版工具](phase7-traces.zip) · [安装及使用](../../INSTALL)

## 怎么用

从仓库根目录按 [INSTALL](../../INSTALL) 生成与引擎匹配的私有 XeLaTeX 格式。
使用可信项目和私有缓存。下例运行两次，每次三轮，换成 `scrartcl` 可跑试卷示例。

~~~bash
job=$(mktemp -d)
cp benchmarks/profiling/phase7-examples/thu-master-fandol/* "$job/"
for run in 1 2; do
  tools/bangtex-multipass --engine ./build/bangtex --format build/formats/xelatex.fmt \
    --passes 3 --pdf-every-pass --preamble-config "$job/pre.json" \
    --preamble-cache "$PWD/build/preambles" "$job/main.tex"
done
~~~

检查标准错误中的 `preamble cache built` 和 `preamble cache hit`。主文件以
`\input{pre.tex}` 开头，受审文件以单独一行
`\ifdefined\BangTexPreambleLoaded\expandafter\endinput\fi` 开头。保留原文件中的
类选项、行序和钩子。`pre.json` 声明 `static`、`preamble` 和 `profile`。
未指定 `profile` 时沿用[第 4 阶段](phase4.md)的语法。去掉 `--preamble-config` 和
`--preamble-cache` 即可完整编译。缓存未命中时会尝试重建，声明或依赖未经审核、转储有警告、
试载失败等情况会在首轮开始前警告并完整编译。若另传 `--format-cache`，
回退时仍可使用 plain 副本。实际文档或 BibTeX 出错会立即停止。

[多轮工具](../../tools/bangtex-multipass)默认仅在末轮生成 PDF。需要中间 PDF
或依赖每轮驱动副作用时加 `--pdf-every-pass`。可多次提供 `--bibtex-after N[:STEM]`，
省略文件名时使用主文件名。轮号从 1 开始，必须小于总轮数。同轮任务按给定顺序
执行，启动前检查重复任务和非法路径。工具不自动判断收敛。

以下命令在空目录里准备受清单哈希保护的完整清华样本。需要[上游文档包](../upstream/README.md)。
基准脚本只对固定版本的两份样本按审查过的行号拆分，在主文件补注释保留后续行号。
用户项目始终手动拆分。

~~~bash
job=$(mktemp -d)
PYTHONPATH=benchmarks/profiling python3 -B - "$job" <<'PY'
from phase7 import bench, split_header
from pathlib import Path
import sys
case = bench.catalog("full")["thu-dissertation"]
job = Path(sys.argv[1])
bench.prepare(case, job)
split_header(case, job)
PY
tools/bangtex-multipass --engine ./build/bangtex --format build/formats/xelatex.fmt \
  --passes 4 --pdf-every-pass --bibtex-after 1 \
  --bibtex-after 1:thuthesis-example-appendix-a --format-cache build/format-cache \
  --preamble-cache build/preambles --preamble-config "$job/pre.json" \
  "$job/thuthesis-example.tex"
~~~

## 复用边界

[独立诊断构建](phase6.mk)叠加 [WEB 变更](phase7.ch)和[计时探针](phase7.c)，
不改上游 WEB 或正式引擎。原始工程各运行首次和原样两次，共 46 轮。
下表以毫秒计，按每个工程的所有轮次合计。首次、原样两列从进入主文件到请求读取
`\begin{document}` 下一行为止。其余列取原样编译。文件时长含嵌套加载，字体和
查找按栈顶独占时间记录，格式加载在主文件之前。各列不能直接相加。

| 项目 | 轮次 | 首次 | 原样 | 类或宏包等主要开销 | 原生字体 | 文件查找 | 格式加载 |
|---|---:|---:|---:|---|---:|---:|---:|
| 清华论文 | 4 | 4757 | 4738 | thuthesis.cls 2126，thusetup.tex 2014 | 167 | 29 | 1026 |
| ExSheets 试卷 | 3 | 2513 | 2456 | scrartcl.cls 1693，exsheets.sty 664 | 109 | 10 | 763 |
| 分章文献 | 3 | 2177 | 2425 | biblatex.sty 1747 | 108 | 10 | 735 |
| Beamer 会议稿 | 3 | 1784 | 1790 | beamer.cls 1271 | 112 | 18 | 780 |
| 双语论文 | 3 | 1460 | 1365 | ctexbook.cls 1050 | 112 | 9 | 761 |
| 国际象棋讲义 | 2 | 1274 | 1268 | beamer.cls 836 | 74 | 15 | 503 |
| 多语言数学 | 2 | 1038 | 1006 | unicode-math.sty 325，fontspec.sty 218 | 81 | 10 | 518 |
| BibTeX 短文 | 3 | 156 | 191 | article.cls 158 | 147 | 1 | 784 |

探针记录实际执行的日期、计时、随机数、文件时间、读写、特殊指令及错误。
`begin_document_ns` 是主文件两次读行之间的区间，可能含预读误差。
字体和查找只覆盖所包装的调用点。逐轮检查探针与原引擎输出。
16 次分离运行的 TeX 时间相差 −2.75% 至 +10.33%，含测量扰动和机器波动。
以下选择还依据传递依赖、警告及真实编辑结果，未把跟踪时间作为加速成绩。

- **`thu-master-fandol`** 只接收示例中的 Fandol 选项、注册 HaranoAji 后备字体
  的文档开始钩子和硕士类声明。直接转储会丢掉 `xcolor.sty:1462` 产生的首条
  `color push gray 0`，该节点位于转储时舍弃的列表。受审版本每轮在类内正好
  执行一次这条特殊指令。[恢复代码](../../tools/bangtex_preamble.py)用 `\everyjob`
  先恢复并执行原启动记号，再调用一次类已定义的 `\set@color`。`thusetup.tex`、
  文档开始钩子、辅助文件和两次 BibTeX 仍按原时序执行。
- **`scrartcl`** 只接收 `\documentclass{scrartcl}`。`exsheets` 留在主文件。
  其依赖 PGF 根据 `\time` 和 `\year` 设置随机种子。更换日期后实测种子随之改变。
- **保留完整执行的组合**包括两份加载 PGF 的 Beamer 文档、直接转储会丢失
  FandolSong 字体警告的 `ctexbook` 组合，以及涉及 Biber 的分章文献流程。
  多语言数学和 BibTeX 短文沿用原先的显式声明。

[缓存实现](../../tools/bangtex_preamble.py)逐行匹配非注释声明。建缓存时由引擎记录器
提供传递输入，分别核对输入文件名及内容的集合摘要和 Kpathsea 查找未命中集合摘要。
清华记录 93 个输入、21 种未命中查询，试卷记录 20 个输入、3 种未命中查询。
配置和 ls-R 等站点文件按路径和内容单独检查。每次调用还校验引擎、私有格式、
项目、环境、显式依赖、Fontconfig、搜索目录、已记录文件及快照，并确认先前缺失
的绝对路径仍然缺失。先试载再原子发布。宏包、字体或查找集合不同的系统可能回退。

输入需在单次调用期间保持稳定。调用者仍需审查项目和依赖，禁止把动态计算或写入
移到静态文件。命中时不重播普通宏包加载消息。需要完整加载日志的任务应关闭项目缓存。

## 完整命令的收益和代价

Linux x86-64，AMD EPYC 7763，GCC 13.3，TeX Live 2023/Debian。
同一主机、正式引擎、私有压缩格式、驱动及字体清单，默认快速 ls-R，关闭预读。
[计时脚本](phase7.py)每组使用两个逻辑 CPU。组内串行预热一对，再交替 AB/BA
测六对。不同组曾在不相交的 CPU 集合上同时运行，可能受共享内存带宽等干扰。
这是单机数据，未验证其他主机。

两边都从相同的拆分源码开始，使用相同的 PDF 策略和工具顺序。每个样本从空目录
和空缓存开始，依次运行首次、原样、改正文、再给静态前缀加一行注释触发重建。
对照每次校验 plain 副本。实验组每次准备或验证项目格式，所有轮次共用一次准备结果。
总墙钟含 Python 启动、依赖校验、转储、试载、TeX、驱动和 BibTeX，输出验证在计时外。
下表为六次完整命令中位数，单位为秒，左侧为 plain，右侧为项目缓存。

| PDF 策略 | 项目 | 首次 | 原样 | 原样省时 | 改正文 | 改正文省时 | 改前缀重建 |
|---|---|---:|---:|---:|---:|---:|---:|
| 每轮 | 清华 | 8.201 → 7.737 | 8.316 → 6.494 | 21.91% | 8.384 → 6.542 | 21.97% | 8.525 → 7.860 |
| 每轮 | 试卷 | 4.385 → 4.174 | 4.240 → 2.749 | 35.17% | 4.217 → 2.780 | 34.07% | 4.246 → 4.280 |
| 末轮 | 清华 | 7.928 → 7.387 | 7.855 → 6.010 | 23.49% | 7.794 → 5.969 | 23.42% | 7.769 → 7.445 |
| 末轮 | 试卷 | 3.893 → 3.778 | 3.780 → 2.334 | 38.26% | 3.797 → 2.334 | 38.53% | 3.758 → 3.737 |

每个配置分别验收。两种 PDF 策略下，原样和改正文均需胜出至少 5 对，省时
至少 10%，并且绝对值超过 100 ms 和对照组两倍样本标准差。四组的两种命中
场景都胜出 6 对。首次完整命令的中位数已抵消建缓存开销。每轮 PDF 的试卷
重建慢 0.82%，仅胜出 3 对，常改类声明的项目可能没有收益。原样编译的样本
标准差分别为 69 → 164 ms、90 → 46 ms。两项目所有每轮 PDF 样本中，
最高 RSS 分别为 292444 → 292268 KiB、216792 → 218476 KiB。
[汇总](phase7-report.json)另列各状态的 CPU 时间、峰值 RSS、标准差和胜出次数。

[编辑历史](phase7_edits.py)单独计时准备函数。第一次建缓存分别耗时 1.615 和
1.554 秒，含试载 249 和 238 ms。下表为后续命中时各项中位数，单位为毫秒。
各列独立取中位数，分项相加可能与总计略有出入。

| 项目 | 总计 | Fontconfig | 引擎和基础格式 | 快照 | 其余输入 | 搜索目录 | 其他 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 清华 | 201.6 | 103.1 | 28.3 | 29.7 | 23.4 | 10.8 | 3.2 |
| 试卷 | 185.0 | 105.5 | 27.4 | 30.1 | 5.6 | 13.6 | 1.5 |

- 另跟踪恢复后的首次编译共 7 轮。两项目从主文件到正文累计为 2.602 和
  0.770 秒，前置格式加载分别为 656 和 499 ms，其中原生字体重建为 156 和 112 ms。
- 单份快照为 40,774,942 和 39,975,834 字节。首次计入元数据后为 40,790,794
  和 39,980,832 字节。重建后保留旧代，这次测试的磁盘用量约翻倍。
  确认没有并发任务使用目录时可以删除缓存。
- [旧版对照](phase7_controls.py)比较 IEEE、BibTeX 和多语言数学的末轮 PDF 加
  plain 缓存，后两项还比较原静态缓存。多语言数学静态命中首次测得慢 3.06%
  和 34.0 ms，在另一对核心复测慢 0.32% 和 3.65 ms。没有同时超过 2% 和
  15 ms 且能复现的退化。未对独立机器作结论。

## 正确性

- [清华论文](phase7-data/thu-dissertation-edits.json)按首次、原样、首章、
  末章、插页、引用、修改 `thusetup.tex`、撤销运行 8 个状态，32 轮，
  页数 34 → 35 → 34。[试卷](phase7-data/exam-table-edits.json)按首次、
  原样、修改题目分值、撤销运行 4 个状态，12 轮。
- 每一状态对照未拆分、已拆分完整编译和已拆分缓存编译的连续历史。逐轮核对退出码、
  关键诊断、辅助文件、XDV 内容摘要、工具顺序及工具后的文件状态，检查收敛轮次。
  再与空目录直接编译的最终结果比对，涵盖页数、几何、文本、96 DPI 像素、链接及
  辅助文件。首次、原样和撤销还要匹配冻结参考。旧静态缓存的 5 个项目共 22 个
  状态全部匹配。两个小示例各跑两次三轮，建缓存后命中，与完整编译结果相同。
- [专项测试](../test_phase7.py)覆盖声明及依赖变化、绝对路径出现、文件遮蔽、
  缓存损坏、动态钩子、跨日期强制加载同一快照、报错及回退。另测
  [多轮命令](../test_multipass.py)的参数、执行次序和失败中止。
- [验收记录](phase7-checks.json)包括日常 Web2C 111 项、预读关和开各 118 项
  Python 测试，均无跳过或失败。与本机冻结参考比较，quick 14、full 77 共 482 页、
  stress 4 项两遍均匹配，种子 20261213。重建第 6 阶段探针后其 7 项专测通过。
  ASan 和 UBSan 覆盖隔离解释器和探针，quick 14 以及两项目首次和原样共 14 轮
  通过。第 7 阶段专测 11 项通过，诊断探针用消毒构建，其余引擎检查使用正式版本。
  未对所有第三方库插桩。

## 复算和复跑

第 11 阶段给时钟、计时器和随机种子的读取加了审计分支。第 7、8 阶段共用的
[离线探针](phase7.ch)现在只在这些分支入口插入事件，保留原有审计和取值逻辑。
第 7 阶段用 `BT_PREAMBLE_TRACE`，第 8 阶段用 `BT_EDIT_EVENTS`，均可与
`BANGTEX_PREAMBLE_AUDIT` 同时使用。为每份记录指定不同的输出文件。
两个探针各自测试了跟踪和审计的四种开关组合。依次读取 `\time`、`\day`、
`\month`、`\year`、`\elapsedtime`、`\randomseed` 时，每个启用的记录器各收到
六次读取。仅在未展开的宏体中出现这些命令时，不产生读取事件。

离线复算需要 Python 3.10+。从仓库根目录运行。每个 gzip 保存到主文件正文
标记为止的 JSON 数组，字段依次为单调时钟纳秒、事件、参数、输入深度、行号、路径。
[复算脚本](phase7_report.py)校验 53 个跟踪的摘要、嵌套区间、编辑状态和配对结果。
实际 XDV 和 PDF 校验需重新执行编译。

~~~bash
set -eu
src="$PWD/benchmarks/profiling"
check=$(mktemp -d)
python3 -B "$src/phase7_report.py" "$src"/phase7-data/*.json \
  --traces "$src/phase7-traces.zip" --output "$check/report.json"
cmp "$src/phase7-report.json" "$check/report.json"
unzip -q "$src/phase7-traces.zip" 'reference/*' -d "$check"
chmod +x "$check/reference/bangtex-multipass"
~~~

实时复跑沿用上述 Bash 变量，需要日常构建、GNU ld、私有格式、
[第 0 阶段依赖](../PHASE0.md)和匹配的 TeX 环境。每次选择新目录，所有操作
共用同一份本机参考。以下核心编号按本机可用集合调整。各组顺序执行即可。
若受审依赖不同，先调查回退原因，保持内容和查找检查。

~~~bash
unset BANGTEX_FAST_LSR BANGTEX_FMT_PREFETCH BANGTEX_PLAIN_FMT BANGTEX_PREAMBLE_RECORD \
  XETEX_CACHE_FAILED_TFM BANGTEX_PROBE_INSTALLED_TFM_ONLY TEXFORMATS
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$PWD/build/bangtex"
fmt="$PWD/build/formats/xelatex.fmt"
web="$PWD/build/bangtex-obj/texk/web2c"
out=$(mktemp -d "$PWD/build/phase7-repeat.XXXXXXXX")
mkdir "$out/results"
base="$out/full.json"
for group in quick full stress; do
  n=1
  if test "$group" = stress; then n=2; fi
  python3 -B benchmarks/bench.py run --engine "$engine" --format "$fmt" --profile "$group" \
    --seed 20261213 --check-convergence --warmups 0 --repeats "$n" --output "$out/$group.json"
done
python3 -B benchmarks/bench.py compare benchmarks/baselines/phase0-linux.json "$base"
for target in probe sanitize; do
  make -s -C "$web" -o Makefile -f Makefile -f "$src/phase6.mk" \
    "phase7-$target" OUT="$out/$target"
  ln -s "$PWD/build/xdvipdfmx" "$out/$target/xdvipdfmx"
done
common=(--engine "$engine" --format "$fmt" --config-log "$web/config.log" \
  --host-id lab-01 --baseline "$base")
for op in survey edits; do
  taskset -c 0,1 python3 -B "$src/phase7.py" "$op" "${common[@]}" \
    --probe "$out/probe/bangtex" --output "$out/results/$op.json"
done
taskset -c 0,1 python3 -B "$src/phase7.py" timing "${common[@]}" \
  --output "$out/results/every.json"
taskset -c 0,1 python3 -B "$src/phase7.py" timing "${common[@]}" \
  --final-only --output "$out/results/last.json"
before="$check/reference/bangtex-multipass"
taskset -c 0,1 python3 -B "$src/phase7_controls.py" "${common[@]}" \
  --before "$before" --output "$out/results/controls.json"
taskset -c 2,3 python3 -B "$src/phase7_controls.py" "${common[@]}" \
  --before "$before" --case polyglot-math --output "$out/results/polyglot-math-recheck.json"
python3 -B "$src/phase7_report.py" "$out"/results/*.json \
  --traces "$out/results/traces" --output "$out/report.json"
python3 -B "$src/phase4_edits.py" --engine "$engine" --format "$fmt" \
  --baseline "$base" --output "$out/legacy.json"
~~~

单独调查可加 `--case ID`。同一组内每项目只记录一次，复测文件以
`-recheck.json` 结尾，选择与首次测量不相交的 CPU 集合。若其他对照也超过
退化线，在汇总前按同样方式复测该项目。`qualified` 逐一列出达标配置，
`regressions` 列出仍需处理的对照组退化。独立主机分别汇总。

~~~bash
(unset TEXMFCNF && make -C "$web" check)
make -s -C "$web" -o Makefile -f Makefile -f "$src/phase6.mk" phase6-probe OUT="$out/phase6"
ln -s "$PWD/build/xdvipdfmx" "$out/phase6/xdvipdfmx"
export BANGTEX_TEST_ENGINE="$engine" XETEX_TEST_ENGINE="$engine"
export XETEX_TFM_TEST_ENGINE="$engine" XETEX_TEST_FORMAT="$fmt"
export BANGTEX_TEST_TRACE_ENGINE="$out/phase6/bangtex"
export BANGTEX_TEST_PREAMBLE_PROBE="$out/probe/bangtex"
for enabled in 0 1; do
  BANGTEX_FMT_PREFETCH="$enabled" python3 -B -m unittest discover -v -s benchmarks
done
(
  export ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
  export BANGTEX_TEST_PREAMBLE_PROBE="$out/sanitize/bangtex"
  BT_PREAMBLE_TRACE="$out/san.jsonl" python3 -B benchmarks/bench.py run \
    --engine "$BANGTEX_TEST_PREAMBLE_PROBE" --format "$fmt" --profile quick \
    --check-convergence --warmups 0 --repeats 1 --output "$out/san-quick.json"
  python3 -B benchmarks/bench.py compare "$out/quick.json" "$out/san-quick.json"
  mkdir "$out/san-verify"
  python3 -B "$src/phase7.py" survey "${common[@]}" --probe "$BANGTEX_TEST_PREAMBLE_PROBE" \
    --case thu-dissertation --case exam-table --output "$out/san-verify/survey.json"
  python3 -B -m unittest discover -v -s benchmarks -p test_phase7.py
)
~~~

下一步可先评估 Fontconfig 校验。需保留内容校验、新文件可见性和同路径替换检查，
并在独立主机测量端到端收益。[正文复用的前置条件](phase6.md)保持不变。
