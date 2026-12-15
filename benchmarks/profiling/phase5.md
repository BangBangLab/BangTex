# 第 5 阶段 · 默认设置与跨配置复测

**保持快速 ls-R 建表默认开启。** 在五份未用于第 2 至 4 阶段核心调优的上游文档中，
双核热缓存下每份都快了 3.27% 至 4.75%，各胜出六对。单核运行时 gzip 预读
在五份文档上全部未达门槛，继续显式启用。plain 与静态导言区缓存也保持可选。
[操作及回退方式](../../INSTALL)没有变化。本轮没有修改发布引擎。

[汇总](phase5-report.json)可追溯到[逐次计时及矩阵记录](phase5-data)。
[独立回归](phase5-checks.json)保存了测试名、格式故障、XDV 和导言区编辑结果。
[下一阶段](phase6.md)单独研究局部重编译。

## 普通 PDF

参考与候选使用同一个第四阶段二进制 `d0ff14a9`、私有 XeLaTeX 格式 `e2d9cfba`
和相同驱动。每次从空工作目录执行原定轮次和工具，计时中每轮出 PDF。
每组预热一次，再按原建表、默认、预读、plain 命中及其逆序交替六次。
各项对照共享同一轮的默认值。所有输入和输出在计时外对照本地完整基线。
ls-R 列是默认相对原建表的降幅，后两列均相对默认同步 gzip。plain 计入一次
实际 CLI 内容校验，首次构建另测。正数表示更快，括号中是六对中的胜出数。

| 项目 | 默认中位数（秒） | ls-R | 预读 | plain 命中 |
|---|---:|---:|---:|---:|
| class-design | 2.159 | 3.40% (6) | 11.51% (6) | 14.76% (6) |
| line-numbering | 1.714 | 3.93% (6) | 9.31% (6) | 9.87% (6) |
| calc-tables | 1.952 | 4.15% (6) | 7.09% (6) | 8.30% (6) |
| legal-contract | 3.716 | 3.27% (6) | 6.37% (6) | 6.30% (6) |
| log-plot | 0.964 | 4.75% (6) | 8.41% (6) | 4.62% (6) |
| startup-page | 0.585 | 5.66% (6) | 11.70% (6) | 7.44% (6) |
| macro-expansion | 2.084 | 1.52% (6) | 3.99% (6) | 2.25% (6) |
| thu-dissertation | 8.385 | 2.11% (6) | 2.06% (6) | 4.06% (6) |
| ieee-paper | 1.288 | 6.96% (6) | 12.28% (6) | 14.32% (6) |
| chess-lecture | 14.945 | 0.11% (3) | 1.19% (6) | 1.46% (6) |
| beamer-conference | 10.692 | 1.39% (6) | 1.73% (5) | 2.54% (6) |
| exam-table | 4.397 | 3.03% (6) | 4.23% (6) | 6.33% (6) |
| ams-guide | 2.904 | 4.04% (6) | 6.96% (6) | 10.05% (6) |
| indexed-handbook | 3.413 | 5.34% (6) | 8.59% (6) | 11.67% (6) |
| polyglot-math | 2.171 | 2.77% (6) | 7.00% (6) | 7.40% (6) |

上表四种配置的最高单步 RSS 分别为 295,052、292,376、292,460 和 292,580 KiB。
这是 wait4 所见单进程峰值。逐步时间、CPU 时间、标准差与核心编号见
[首组](phase5-data/main-1.json)、[象棋](phase5-data/main-2.json)、
[演示与试卷](phase5-data/main-3.json)、[五份上游文档](phase5-data/main-4.json)
及[其余项目](phase5-data/main-5.json)。三种优化的百分比不能相加。

## 外推边界

每项至少快 2% 且胜出至少五对才计为达标。以下为达标的新增上游文档数，
每列需至少两份。缩小的九项组同时检查启动、宏展开、清华论文、IEEE 论文。
所有常规对照都没有同时慢于参考 2% 和 15 ms 的项目。

| 环境 | 样本数 | 快速 ls-R | gzip 预读 | plain 命中 |
|---|---:|---:|---:|---:|
| GCC 13，双核，热 | 15 | 5/5 | 5/5 | 5/5 |
| [GCC 13，单核，热](phase5-data/cpu1.json) | 9 | 4/5 | 0/5 | 5/5 |
| [GCC 13，四核，热](phase5-data/cpu4.json) | 9 | 5/5 | 5/5 | 5/5 |
| [GCC 12，双核，热](phase5-data/gcc12.json) | 9 | 5/5 | 5/5 | 5/5 |
| GCC 13，双核，冷 | 9 | 5/5 | 5/5 | 4/5 |

- 单核预读让清华论文和 IEEE 论文分别慢 0.84% 和 1.10%。在新增五项上，
  降幅为 −0.45% 至 0.95%。双核预读下，自定义 XITS 与 Liberation Mono
  原生字体 gzip 格式的[热](phase5-data/native.json)和[冷](phase5-data/native-cold.json)
  降幅为 13.96% 和 13.14%。对应的未预编译正文用于校验输出。
- 冷组在每次首轮之前对私有格式副本执行 fsync、POSIX_FADV_DONTNEED 和 mincore。
  只有零驻留页才算冷。plain 命中同时清理源格式和缓存副本，计入重新校验的读取。
  热组先读源格式并核对全部驻留。后续轮次自然升温，未清理全机、存储设备或字体缓存。
  冷组分别测[预读](phase5-data/cold.json)、[建表 A](phase5-data/cold-index-a.json)、
  [建表 B](phase5-data/cold-index-b.json)、[plain A](phase5-data/cold-plain-a.json)
  和[plain B](phase5-data/cold-plain-b.json)。冷 plain 的启动页慢 0.94%，log-plot 慢 0.38%。
- 全部来自一台 Linux x86-64 AMD EPYC 7763，TeX Live 2023，GCC 13.3 和
  独立构建的 GCC 12.4（引擎 `d31b05a2`）。同一项目同一条件内串行配对，
  不同组使用不相交的 CPU 集合并发采集，存在共享内存带宽、存储和其他负载干扰。
  针对 CPU 亲和性的结果不能替代独立低核机器、其他架构或操作系统的验证。
  复跑时建议逐组串行，报告按机器、构建、参考、核心数和冷热条件分组。

## 重复编译与正确性

[工作流](phase5-data/workflow.json)从空项目缓存首次调用，再原目录命中。
在允许仅末轮生成 PDF 的项目中，静态导言区相对已校验的普通 plain 缓存，
多语言数学首次多花 408 ms，命中从 1.800 秒降至 1.089 秒，降幅 39.46%。
短导言区 BibTeX 项目首次多花 794 ms，命中仍慢 114 ms（9.78%）。
[换核心重测](phase5-data/workflow-recheck.json)两项首次分别多花 493、839 ms，
命中分别快 40.35%、慢 12.23%。预编译首次包含转储、试载和依赖验证，
短导言区省下的执行时间不足以抵消命中的检查成本。保留所有正文、外部工具及错误行为。
依赖中间 PDF、驱动副作用或动态导言的项目继续全量执行。

- [八种组合](phase5-data/matrix.json)交叉切换 ls-R、预读和 gzip/plain，
  每种均通过 quick 14、full 77（482 页）和 stress 4 项两遍，种子 20261213，
  包含收敛检查。默认组与第 0 阶段完整基线匹配。plain 开启预读开关仍同步。
  [单核](phase5-data/matrix-1core.json)、[四核](phase5-data/matrix-4core.json)
  和 [GCC 12](phase5-data/matrix-gcc12.json)另跑预读 quick 14 项。
- 10 项 25 轮 XDV、23 组格式故障与恢复、5 项 22 个静态导言区编辑状态通过。
  Python 在预读关闭与开启时各通过 104 项。日常 check-bangtex 7 项，
  日常与完整 Web2C check 分别 111、114 项，两份 Kpathsea 各 6 项，全通过。
  历史构建失败未复现。ASan、UBSan 诊断结果见[第 6 阶段](phase6.md)。

## 在另一台 Linux 机器复跑

从仓库根目录使用 Bash、Python 3.10+、[编译工具链](../../INSTALL)及
[锁定的输入与字体](../PHASE0.md)。本例用 CPU 0 至 3，按可用集合调整。
为每台机器指定不同的 host，保持同一机器的标签不变。先冻结本地引擎和匹配的
私有格式。这里按[第 4 阶段](phase4.md)的方式建立本地参考。已有相同二进制、
格式和环境的参考可直接复用。跨机不要共用计时基线。

~~~bash
set -eu
unset TEXMFCNF BANGTEX_FAST_LSR BANGTEX_FMT_PREFETCH BANGTEX_PLAIN_FMT \
  BANGTEX_PREAMBLE_RECORD XETEX_CACHE_FAILED_TFM BANGTEX_PROBE_INSTALLED_TFM_ONLY
./build.sh --parallel
./build.sh --full --parallel
web="$PWD/build/bangtex-obj/texk/web2c"
make -C "$web" check-bangtex
for build in bangtex-obj full-obj; do
  make -C "build/$build/texk/web2c" check
  make -C "build/$build/texk/kpathsea" check
done
src="$PWD/benchmarks/profiling"
out=$(mktemp -d "$PWD/build/phase5-repeat.XXXXXXXX")
host=lab-01
mkdir -p "$out/ref/formats" "$out/results" "$out/gcc12"
cp build/bangtex "$out/ref/"
ln -s "$PWD/build/xdvipdfmx" "$out/ref/xdvipdfmx"
cp -a source build.sh "$out/gcc12/"
(cd "$out/gcc12" && CC=gcc-12 CXX=g++-12 ./build.sh --parallel)
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
engine="$out/ref/bangtex"
fmt="$out/ref/formats/xelatex.fmt"
(cd "$out/ref/formats" && "$engine" -ini -etex -progname=xelatex -jobname=xelatex \
  -interaction=nonstopmode -halt-on-error xelatex.ini)
for group in quick full stress; do
  n=1
  if test "$group" = stress; then n=2; fi
  python3 -B benchmarks/bench.py run --engine "$engine" --format "$fmt" --profile "$group" \
    --seed 20261213 --check-convergence --warmups 0 --repeats "$n" --output "$out/ref/$group.json"
done
base="$out/ref/full.json"
python3 -B benchmarks/bench.py compare benchmarks/baselines/phase0-linux.json "$base"
common=(--format "$fmt" --baseline "$base" --host-id "$host")
main=(--engine "$engine" --config-log "$web/config.log" "${common[@]}")
alt=(--engine "$out/gcc12/build/bangtex" \
  --config-log "$out/gcc12/build/bangtex-obj/texk/web2c/config.log" "${common[@]}")
run_phase5() {
  local cpus=$1 op=$2 name=$3
  shift 3
  taskset -c "$cpus" python3 -B "$src/phase5.py" "$op" --output "$out/results/$name.json" "$@"
}
matrix=(--reference-dir "$out/ref")
run_phase5 0,1 matrix matrix "${main[@]}" "${matrix[@]}" --check-dir "$out/checks"
for n in 1 4; do
  cores="0-$((n-1))"
  run_phase5 "$cores" matrix "matrix-$n" "${main[@]}" "${matrix[@]}" --quick-only --check-dir "$out/checks-$n"
done
run_phase5 0,1 matrix matrix-gcc12 "${alt[@]}" "${matrix[@]}" --quick-only --check-dir "$out/checks-12"
run_phase5 0,1 timing main "${main[@]}"
run_phase5 0 timing cpu1 "${main[@]}" --limited
run_phase5 0-3 timing cpu4 "${main[@]}" --limited
run_phase5 0,1 timing gcc12 "${alt[@]}" --limited
for factor in index prefetch plain; do
  run_phase5 0,1 timing "cold-$factor" "${main[@]}" --limited --cold --factor "$factor"
done
run_phase5 0,1 timing native "${main[@]}" --factor native
run_phase5 0,1 timing native-cold "${main[@]}" --factor native --cold
run_phase5 0,1 timing workflow "${main[@]}" --factor workflow
run_phase5 2,3 timing workflow-recheck "${main[@]}" --factor workflow --recheck \
  --case polyglot-math --case bibtex-citations
python3 -B "$src/phase5.py" report "$out"/results/*.json --output "$out/report.json"
for action in xdv faults; do
  if test "$action" = xdv; then
    python3 -B "$src/phase3.py" xdv --before "$engine" --engine "$PWD/build/bangtex" \
      --baseline "$base" --format "$fmt" --output "$out/xdv.json"
  else
    python3 -B "$src/phase3_faults.py" --before "$engine" --engine "$PWD/build/bangtex" \
      --format "$fmt" --output "$out/faults.json"
  fi
done
python3 -B "$src/phase4_edits.py" --engine "$engine" --format "$fmt" \
  --baseline "$base" --output "$out/preamble.json"
~~~

复核超过双重退化线的项目时，换核心并使用 `timing --factor index --case ID --recheck`，也可将 index 换成 prefetch 或 plain，指定不同输出文件。多台机器的原始结果可一起传给
`report`。同组同项目重复、未完成报告或冷热条件不符会报错。对其他 TeX
环境应先逐项审核第 0 阶段的差异，不能覆盖历史基线。复算仓库随附的记录可以运行以下命令。

~~~bash
python3 -B benchmarks/profiling/phase5.py report benchmarks/profiling/phase5-data/*.json \
  --output "$out/recomputed.json"
cmp benchmarks/profiling/phase5-report.json "$out/recomputed.json"
~~~
