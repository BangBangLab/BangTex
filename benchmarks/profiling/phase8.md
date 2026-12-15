# 第 8 阶段 · 缓存校验与轻量正文快照

**已将并行校验用于显式启用的静态导言区缓存。** 本机双核条件下，单独执行
Fontconfig 检查的中位数从 102 ms 降至 69 ms，四个项目的缓存命中准备时间
下降 42.73% 至 47.44%。已有快照、缓存键、校验内容和命令行保持兼容。

**正文仍逐轮完整编译。** 在五个固定项目上用写时复制保留解释器，验证恢复后的
文件、日志和排版。五项均未达到进入通用原型的成本门槛。正式引擎没有链接实验代码。

[原始样本](phase8-data) · [汇总](phase8-report.json) · [验收记录](phase8-checks.json) ·
[第 7 阶段工具](phase8-reference.zip) · [使用说明](../../INSTALL)

## 导言区缓存

[校验实现](../../tools/bangtex_preamble.py)在 Linux 允许使用多个逻辑 CPU 时，
为一次调用最多启动一个辅助线程。先运行 `fc-list`，同时由调用线程计算基础格式
及引擎的 SHA-256、执行 `fc-conflist` 并读取每份生效的配置。得到完整缓存键后，
快照哈希与搜索目录、缺失查询及已记录输入的检查同时进行。即使已确定失效，
也等待读取结束再试载、发布或启动 TeX。

单核、无法取得 CPU 亲和性或线程无法启动时串行校验。两种方式都在每次调用时
重新查询字体和配置。子进程超时、查询失败或无法验证时，仍由原多轮工具在首次
文档处理前回退。正文和外部工具出错后不重试。这里没有持久化 Fontconfig 的
上一次结果，也没有用大小或修改时间代替内容检查。静态输入在调用期间需要保持稳定。

### 测量

同一台 Linux x86-64 AMD EPYC 7763，GCC 13.3，TeX Live 2023/Debian，
Fontconfig 2.15。沿用[第 7 阶段](phase7.md)的正式引擎、私有格式、输入和驱动。
[配对脚本](phase8_font.py)用第 7 阶段工具建立缓存，旧版和新版必须命中同一条目。
每次运行前还原同一初始目录，正文编辑沿用相同脚本。每组先预热一对，再交替
AB/BA 测六对。计时包括完整命令的启动、校验、TeX、PDF 驱动及 BibTeX，核对
输出的操作放在计时外。不同组的部分复测与回归在分开的 CPU 集合上同时执行，
可能存在共享资源干扰。所有结果均限本机，跨机器验收暂缓。

[单独执行字体检查](phase8-data/queries.json)时，清单原始字节摘要和 93 个
配置文件的路径、内容摘要均一致。双核中位数降幅 32.38%，六对全部胜出。
[单核](phase8-data/queries-single.json)为 106.84 → 106.82 ms。
下表中准备时间只测 `materialize`，已包含字体、格式和依赖检查。完整命令
已经计入准备时间，两列不可累加。括号中为胜出对数。

| 项目 | PDF 策略 | 命中准备 ms | 原样完整命令 ms | 原样省时 | 改正文完整命令 ms | 改正文省时 |
|---|---|---:|---:|---:|---:|---:|
| 清华硕士论文 | 每轮 | 200.0 → 106.2 | 6467.5 → 6437.7 | 0.46%（4/6） | 6368.6 → 6294.7 | 1.16%（6/6） |
| ExSheets 试卷 | 每轮 | 182.5 → 104.5 | 2667.2 → 2593.8 | 2.75%（5/6） | 2629.7 → 2568.2 | 2.34%（6/6） |
| 多语言数学 | 末轮 | 193.2 → 101.6 | 1062.7 → 985.1 | 7.30%（6/6） | — | — |
| BibTeX 短文 | 末轮 | 176.8 → 101.3 | 1279.2 → 1211.2 | 5.32%（6/6） | — | — |

- [首次测量](phase8-data/font.json)中，清华原样重编的降幅小于样本波动。
  [换核复测](phase8-data/font-thu-recheck.json)原样和改正文分别省 102.1 和
  43.8 ms（1.60%、0.69%），各胜六对。两组独立报告。
- [单核对照](phase8-data/font-single.json)试卷原样和改正文分别慢 1.1 和 5.7 ms，
  BibTeX 短文原样慢 10.3 ms。未见同时超过 2% 和 15 ms 的退化。
  并行校验缩短等待，部分任务 CPU 总时间略增。标准差、CPU 时间及最高单进程
  RSS 见[汇总](phase8-report.json)。本轮只量化命中路径，首次建缓存的成本另见
  [第 7 阶段](phase7.md)。
- 第 7 阶段的分项计时器已适配后台读取。它只分摊调用线程的墙钟时间，
  `font_state` 可能只含查询尾段，后台快照的等待归入其余耗时。
  单独评价字体检查应使用 `--queries-only`。

## 正文复用的隔离实验

[第 6 阶段](phase6.md)的整表复制成本过高。本次验证同一轮、同一解释器内，
从修改首章切换到修改末章时，能否保留足够完整的状态并恢复此前的副作用。
只接收与同机完整编译历史一致的五份固定样本。每个项目先运行首次、原样、
首章和末章四个状态，逐项验证完整历史摘要。

1. [控制器](phase8_body.py)对照相同轮次开始前的辅助文件，并检查已冻结的
   XDV 前缀和外部依赖。清华和分章文献的首轮以及两页章节的两轮都有变化，
   这四轮直接完整编译。
2. 其余 12 轮由[隔离解释器](phase8.c)停在目标文件的目标读行前。控制器确认
   只有一个线程，检查已消费的字节和编码探测前缀，记录实际输入、打开的文件位置、
   输出和事件。关闭 shell escape，只允许私有工作目录中的普通文件作为输出。
3. 通过 `fork` 让旧版后缀在子进程中完成，父进程原地保留 TeX 表、解释器栈、
   分页状态、字体对象和未提交的写入。先核对子进程结果和旧版完整编译。
   [文件恢复代码](phase8_checkpoint.py)重新检查外部输入，移除后缀新建的已知输出，
   原地还原已记录的文件前缀，核对整个项目的文件名和内容，再写入受审的修改。
   父进程复位共享文件描述符的偏移，重新打开目标输入并定位到逻辑字节位置，
   避免 stdio 缓冲读到旧后缀。试验中遇到未知输出、依赖变化或位置不符会终止。
4. 与独立的、未经暂停的同一诊断解释器比对完整日志、终端、记录器和事件序列，
   只归一化私有目录路径。再与普通引擎核对退出状态、关键诊断、XDV、辅助文件、
   收敛、最终 PDF 几何、文本、像素和链接。驱动、文献和索引工具仍按既定顺序执行。
   12 轮恢复和 4 轮完整执行全部匹配。

**这组实验只还原私有文件的可见内容。** 比对事件顺序可以发现重复写入或遗漏，
没有向外部观察者逐条重发历史事件。实验依赖固定时间、预先核对过的编辑历史、
稳定的依赖树和独立 XDV 驱动。通用场景仍需覆盖实时日期与随机值、先前失败的查找、
任意外部读写和并行驱动。活进程也会保留原有内存和文件，不能跨机器或重启恢复。
最大私有脏页来自旧后缀进程退出时的 `/proc/self/smaps_rollup`，只描述该时刻的
私有脏页，不能当作整个快照的大小或峰值。

### 复评门槛

下表单位为毫秒。正文上限沿用同一份[第 6 阶段测量](phase6-data)，只计通过
分支检查的轮次，排除格式和导言区。开销实测一次捕获和恢复，计入刷新、文件
记录、局部校验、两次外部哈希、派生进程、重放和定位。使用第 6 阶段六次普通
PDF 完整工作流的中位数作分母。控制实验、进程间等待、驻留内存代价和未验证的
副作用未计入。下表仅估算该机制的可行性，未测得正式引擎的正文加速。

| 项目 | 恢复/总轮 | 正文上限 | 开销 | 估算净省 | 净省比例 | 假设外部哈希免费 | 最大私有脏页 KiB |
|---|---:|---:|---:|---:|---:|---:|---:|
| 清华论文 | 3/4 | 935.9 | 511.5 | 424.4 | 4.75% | 8.01% | 9808 |
| 索引手册 | 4/4 | 378.5 | 254.7 | 123.9 | 3.52% | 7.44% | 3744 |
| 双语论文 | 3/3 | 50.9 | 268.8 | −217.8 | −7.07% | −0.98% | 3444 |
| 两页章节 | 0/2 | 0 | 0 | 0 | 0% | 0% | — |
| 分章文献 | 2/3 | 142.8 | 138.8 | 4.0 | 0.08% | 1.61% | 4708 |

通用原型仍需至少两个项目且包含真实上游文档，各安全净省至少 10%、超过
100 ms 且超过两倍样本标准差。即使将外部哈希成本全部扣除，本次也无一达标。
后续只有在真实正文耗时占比提高，或能同时降低捕获和重放成本并解决上述
外部可见性问题时，才值得再评估。

## 验证和复跑

[验收记录](phase8-checks.json)含日常 Web2C 111 项、预读开关各 128 项 Python
测试。quick 14、full 77（482 页）、stress 4 项两遍与冻结参考一致，种子 20261213。
旧静态缓存 22 个编辑状态和两种类配置的 12 个状态与上次结果匹配。
[专项测试](../test_phase8.py)覆盖真实字体出现、保留时间戳的配置及依赖替换、
查询失败、快照损坏、跨页写入、错误后的输出和反例。使用 ASan、UBSan 隔离解释器
重跑专测及清华和手册共 8 轮，检查 7 次恢复和 1 次完整执行。原引擎和第三方库
未全量插桩。

从仓库根目录使用 Python 3.10+ 和 Bash 复算。随附的原始记录含摘要和计时，
重新核对实际输出需要执行编译。

~~~bash
set -eu
src="$PWD/benchmarks/profiling"
check=$(mktemp -d)
python3 -B "$src/phase8_report.py" "$src"/phase8-data/*.json --output "$check/report.json"
cmp "$src/phase8-report.json" "$check/report.json"
unzip -q "$src/phase8-reference.zip" -d "$check"
chmod +x "$check/reference/bangtex-multipass"
~~~

实时复跑需要 Linux、可读的 `/proc`、GNU ld 和[第 7 阶段](phase7.md)的依赖。
先按 [INSTALL](../../INSTALL) 构建日常引擎和私有格式。沿用上面的 Bash 变量。
以下从空目录生成本机参考，参考和测量必须使用同一主机、引擎、格式和输入。
按实际 CPU 集合调整核心编号，换核测量需使用不相交的集合。

~~~bash
unset BANGTEX_FAST_LSR BANGTEX_FMT_PREFETCH BANGTEX_PLAIN_FMT BANGTEX_PREAMBLE_RECORD \
  XETEX_CACHE_FAILED_TFM BANGTEX_PROBE_INSTALLED_TFM_ONLY TEXFORMATS
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
web="$PWD/build/bangtex-obj/texk/web2c"
engine="$PWD/build/bangtex"
fmt="$PWD/build/formats/xelatex.fmt"
out=$(mktemp -d "$PWD/build/phase8-repeat.XXXXXXXX")
mkdir "$out/results" "$out/histories" "$out/edits"
base="$out/full.json"
for group in quick full stress; do
  n=1
  if test "$group" = stress; then n=2; fi
  python3 -B benchmarks/bench.py run --engine "$engine" --format "$fmt" --profile "$group" \
    --seed 20261213 --check-convergence --warmups 0 --repeats "$n" --output "$out/$group.json"
done
python3 -B benchmarks/bench.py compare benchmarks/baselines/phase0-linux.json "$base"
common=(--host-id lab-01 --engine "$engine" --format "$fmt" --config-log "$web/config.log" --baseline "$base")
font=(python3 -B "$src/phase8_font.py" "${common[@]}" --before "$check/reference/bangtex-multipass")
taskset -c 0,1 "${font[@]}" --queries-only --output "$out/results/queries.json"
taskset -c 0 "${font[@]}" --queries-only --output "$out/results/queries-single.json"
taskset -c 0,1 "${font[@]}" --output "$out/results/font.json"
taskset -c 0 "${font[@]}" --case exam-table --case bibtex-citations --output "$out/results/font-single.json"
taskset -c 2,3 "${font[@]}" --case thu-dissertation --output "$out/results/font-thu-recheck.json"
for target in phase6-probe phase7-probe phase8-probe phase8-sanitize; do
  make -s -C "$web" -o Makefile -f Makefile -f "$src/phase6.mk" "$target" OUT="$out/$target"
  ln -s "$PWD/build/xdvipdfmx" "$out/$target/xdvipdfmx"
done
for key in thu-dissertation indexed-handbook bilingual-thesis edit-chapters section-bibliographies; do
  taskset -c 0,1 python3 -B "$src/phase5.py" edits "${common[@]}" --case "$key" \
    --probe "$out/phase6-probe/bangtex" --traces "$out/trace-$key" --output "$out/histories/$key.json"
done
taskset -c 0,1 python3 -B "$src/phase8_body.py" "${common[@]}" --histories "$out/histories" \
  --probe "$out/phase8-probe/bangtex" --output "$out/results/body.json"
python3 -B "$src/phase8_report.py" "$out"/results/*.json --histories "$out/histories" \
  --output "$out/report.json"
~~~

导言区历史和探针检查沿用同一套本机参考。正文验证读入第 6 阶段的逐项目历史，
单独选择某项时可以传 `--case ID`。汇总脚本要求五项都存在。

~~~bash
python3 -B "$src/phase4_edits.py" --engine "$engine" --format "$fmt" \
  --baseline "$base" --output "$out/legacy.json"
python3 -B "$src/phase7.py" edits "${common[@]}" --probe "$out/phase7-probe/bangtex" \
  --output "$out/edits/profiles.json"
(unset TEXMFCNF && make -C "$web" check)
export BANGTEX_TEST_ENGINE="$engine" XETEX_TEST_ENGINE="$engine"
export XETEX_TFM_TEST_ENGINE="$engine" XETEX_TEST_FORMAT="$fmt"
export BANGTEX_TEST_TRACE_ENGINE="$out/phase6-probe/bangtex"
export BANGTEX_TEST_PREAMBLE_PROBE="$out/phase7-probe/bangtex"
export BANGTEX_TEST_CHECKPOINT="$out/phase8-probe/bangtex"
for enabled in 0 1; do
  BANGTEX_FMT_PREFETCH="$enabled" python3 -B -m unittest discover -v -s benchmarks
done
(
  export ASAN_OPTIONS=detect_leaks=0:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1
  export BANGTEX_TEST_CHECKPOINT="$out/phase8-sanitize/bangtex"
  python3 -B -m unittest discover -v -s benchmarks -p test_phase8.py
  python3 -B "$src/phase8_body.py" "${common[@]}" --histories "$out/histories" \
    --probe "$BANGTEX_TEST_CHECKPOINT" --case thu-dissertation --case indexed-handbook \
    --output "$out/san-body.json"
)
~~~
