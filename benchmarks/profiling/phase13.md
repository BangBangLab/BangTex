# 第 13 阶段 · 缩短启动和宏处理时间

2026-12-19，起点 `c5401572d`。在 AMD EPYC 7763、Linux x86-64 上，10 个项目完整生成 PDF 的耗时相对上一版继续下降。各项目降幅的中位数为 **LLVM 发布版 10.32%**、**GCC 日常版 8.71%**。发布版的清华学位论文四轮合计少用 501 ms，国际象棋讲义少用 851 ms。

[逐次数据与验证摘要](phase13-data.json) · [发布版构建记录](phase13-release-build.json) · [上一阶段对照](phase12-results.md) · [安装与开关](../../INSTALL)

## 瓶颈在哪里

用 [cpu.py](cpu.py) 与 gperftools 对 GCC 新旧版本各采样 10 个项目的首轮 XDV，每项 3 次，750 Hz。用于解析符号的程序去除符号后与计时程序逐字节一致。前后分别采到 33,180 和 30,348 个样本。以下比例为函数自身占该项目引擎 CPU 样本的比例，不含独立 PDF 驱动，也不直接代表等待时间。

- **短文档的成本集中在启动。** 旧版启动页的 427 个样本中，`inflate_fast_avx2` 占 40.5%，未细分的 libc 占 28.3%，Fontconfig 占 7.7%，`hash_insert_db` 占 5.6%。新版共 331 个样本。解压热点从 173 个样本变为 174 个，占比升至 52.6%。缩短启动主要靠省去枚举和让解压与其他工作重叠。
- **大文档的成本集中在取词、宏调用和回收。** 旧版国际象棋讲义的 `getnext`、`macrocall` 和 `zeqdestroy` 分别占 30.0%、16.4% 和 8.6%。前两个函数在 Beamer 会议稿占 27.1% 和 16.5%，清华论文占 21.7% 和 21.5%，试卷占 17.6% 和 26.0%。新版棋谱的取词和宏调用仍占 29.1% 和 17.1%。编译器内联和函数拆分会改变样本归属，另用链表自检和命中计数验证实际工作量。
- 宏可以立即读取前一步改变的定义、盒子尺寸和文件内容。本轮保持解释器单线程执行，只把独立的 gzip 解压提前。此前的[依赖跟踪](phase1.md)也记录了塑形任务和图片尺寸很快就会被主线程取用的情况。

## 实现和回退

**文件字体按需初始化。** [字体接口](../../source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp)直接读取已有字体的设计字号和渲染器状态。按文件加载时无需为此枚举系统字体。隔离探针中，仅使用文件字体时 `FcInit`、`FcFontList`、按名查找各调用 0 次，同一输入再按名字选字体时各调用 1 次。显式 Zygote 字体预热仍初始化字体表。macOS 保留对 Cocoa 自动释放池的初始化。

**并行加载格式和索引。** [Web2C 启动代码](../../source/texk/web2c/lib/texmfmp.c)在第一次文件查找前向[格式流](../../source/texk/web2c/xetexdir/bangtex-format.c)提供显式绝对 `-fmt=/path/name.fmt`。沿用一个后台线程和 8 MiB 输出队列。早启动要求 Linux 预读构建、至少两个可用逻辑 CPU、普通输入文件名和至少 2 MiB 的普通 gzip 文件。初始化、Zygote 预热、末级路径为符号链接等情况跳过早启动。

Kpathsea 仍负责正式选取和记录文件。只在正式描述符偏移为零，且设备、inode、大小、纳秒级修改和状态变化时间都匹配时接管预读流。否则停止线程并用正式输入继续。进程提前退出也会清理未接管的流。相对和隐式格式名仍可在正式打开时开始预读。`BANGTEX_FMT_PREFETCH=0` 关闭两种预读，`1` 可在正式打开时跳过大小和 CPU 数限制。CPU 亲和性无法反映共享配额。请保持编译期间的文件稳定，用原子重命名发布新格式，元数据比较无法对并发原地修改提供快照隔离。

**AVX2 扫描文件名数据库。** [Kpathsea](../../source/texk/kpathsea/db.c)在支持的 x86-64 GCC/Clang 构建中运行时检测 AVX2。在 32 KiB 缓冲中每次标记 32 字节的 CR/LF，用 4 KiB 位图顺序取出换行位置并直接计算行长。只读完整向量，保留重复文件名的原始顺序。短尾、含 NUL 的向量区、超大缓冲区、位图分配失败或 CPU 不支持时使用标量逻辑。无需全局 `-march`。设置 `BANGTEX_FAST_LSR=0` 会关闭整个快速建表路径。

**取词与宏定义回收。** [xetex.ch](../../source/texk/web2c/xetexdir/xetex.ch)把文件扫描从取词常用路径拆出，简化普通字符和实参插入。平衡文本扫描与组内实参共享批量复制，遇到括号、对齐、参数、外部命令等特殊情况交回相应的逐项处理。保留上游 WEB、格式布局和展开顺序。

本次运行中扫描到的长宏定义在插入保护标记前达到 32 个节点时，按引用计数节点地址记录尾指针和长度。1,024 个直接映射槽位在本机共 12 KiB。命中时到最后一个引用才清除标记，把整条链挂回空闲表。别名和正在展开的旧定义可以继续使用。短定义、冲突和从格式加载的定义按原路径回收。缓存中没有宏展开结果。

独立计数程序只在实际命中且最后一个引用消失时计数。首轮 XDV 中，棋谱直接回收 569,283 条定义、62,240,945 个节点，清华论文 30,418 条、16,276,429 个节点，多语数学 10,577 条、12,515,278 个节点。各项 XDV 和辅助文件均与旧版一致。日常和发布程序均不含计数器。

## 完整 PDF 编译

每列各自与上一版同工具链比较。日常版用 GCC `-O2`，发布版用 Clang 18、ThinLTO、全引擎 PGO 和 BOLT。两版都用同一份私有 gzip 格式和相同的宏包、字体、PDF 驱动。每次从新目录、新进程开始，保留系统页缓存。按项目规定执行所有轮次和外部工具，每轮都输出 PDF。未启用常驻进程、导言区缓存和可选字体策略。输入和输出在计时区间外逐次校验。

每项绑定两个逻辑 CPU。每批预热一对，按 AB、BA 交替计时 6 对，第二批调整了部分 CPU 分配。不同项目并行运行，部分时段还有构建或回归任务。下表分别取每版两批共 12 次墙钟时间的中位数，降幅为 1 减去新版中位数与旧版中位数的比值。“更快”列统计配对中新版耗时更短的次数。总览对 10 个项目的降幅取中位数，每项权重相同。

| 项目 | 发布版旧 → 新，ms | 降幅 | 更快 | GCC 旧 → 新，ms | 降幅 | 更快 |
|---|---:|---:|---:|---:|---:|---:|
| 单页启动 | 386.0 → 322.8 | 16.36% | 12/12 | 441.2 → 411.8 | 6.66% | 10/12 |
| IEEE 论文 | 873.2 → 729.7 | 16.43% | 12/12 | 965.0 → 835.8 | 13.39% | 12/12 |
| 宏展开压力测试 | 1503.4 → 1349.6 | 10.23% | 12/12 | 1954.8 → 1791.9 | 8.33% | 12/12 |
| 多语数学 | 1508.7 → 1292.5 | 14.33% | 12/12 | 1760.4 → 1407.5 | 20.05% | 12/12 |
| AMS 手册 | 2057.4 → 1862.3 | 9.48% | 12/12 | 2245.1 → 2145.3 | 4.45% | 9/12 |
| 带索引手册 | 2458.5 → 2202.7 | 10.40% | 12/12 | 2691.0 → 2502.7 | 7.00% | 11/12 |
| 试卷 | 3057.5 → 2716.2 | 11.16% | 12/12 | 3266.6 → 2770.8 | 15.18% | 12/12 |
| 清华学位论文 | 6377.2 → 5876.2 | 7.86% | 12/12 | 6840.1 → 6078.9 | 11.13% | 12/12 |
| Beamer 会议稿 | 8279.8 → 7881.2 | 4.81% | 11/12 | 9619.3 → 9177.1 | 4.60% | 12/12 |
| 国际象棋讲义 | 11938.1 → 11086.7 | 7.13% | 12/12 | 13549.8 → 12316.9 | 9.10% | 12/12 |

发布版两批分别下降 10.19% 和 10.42%，合计 119/120 对更快。GCC 两批分别下降 10.83% 和 9.64%，合计 114/120 对更快。合并结果直接用全部样本计算，不能对两批百分比取平均。按同一方法比较每次构建各步骤的 CPU 时间之和与单步峰值 RSS，发布版 CPU 时间下降 7.64%，峰值 RSS 减少 8.93 MiB，GCC 分别下降 6.96% 和 8.02 MiB。RSS 未累加同时运行的进程。

**单 CPU 对照。** 限制亲和性为一个逻辑 CPU，默认不启动解压线程。启动页、IEEE 和宏展开各测 6 对，发布版分别下降 11.36%、10.31%、8.88%，18/18 对更快。GCC 分别下降 7.88%、8.48%、6.85%，16/18 对更快。另编译了禁用预读的版本，启动页和 IEEE 的 XDV 校验通过。尚无独立低核机器、ARM 或其他操作系统的性能数据。

**另测原版 XeTeX。** [README 的 6 项对照](../../README.md)使用仓库原版 `bc89c789` 和本轮 GCC，各用匹配的私有格式，预热后每项 6 对。36 对全部更快，耗时降幅 18.69% 至 48.89%，峰值 RSS 差值中位数约 141 MiB。这组累计收益已经包含之前各阶段的改动，不能与本轮降幅相加。

## 分项实验和未采用的方案

用 [native_text.py](native_text.py) 逐轮比较 PDF 和辅助文件字节。字体一项只改延迟枚举。预读一项用链接包装器将 `bangtex_format_hint` 替换为空函数作对照，保留正式打开时的预读。AVX2 一项用 [phase4.mk](phase4.mk) 的 `phase4-index` 分别链接有无 `DB_AVX2` 的同一份索引代码。第一批 12 对运行期间机器负载较高，第二批调整 CPU 后测 20 对。正数表示耗时下降，负数表示变慢。

| 改动 | 启动页第一批 | IEEE 第一批 | 启动页第二批，ms | 降幅与更快次数 | IEEE 第二批，ms | 降幅与更快次数 |
|---|---:|---:|---:|---:|---:|---:|
| 延迟字体枚举 | 16.70% | 8.38% | 385.54 → 345.40 | 10.41%，20/20 | 845.30 → 771.58 | 8.72%，20/20 |
| 提前开始解压 | 9.95% | −5.94% | 339.16 → 321.55 | 5.19%，20/20 | 753.34 → 716.59 | 4.88%，20/20 |
| AVX2 换行扫描 | 0.87% | −4.65% | 325.01 → 321.47 | 1.09%，15/20 | 720.15 → 718.31 | 0.26%，12/20 |

AVX2 对完整 PDF 的影响较小。另用仅含 `\end` 的 `-ini` 输入消除格式解压和排版，预热两对后测 60 对，标量 102.53 ms，AVX2 98.27 ms，差约 4.25 ms。不能从这个差值推算所有文档的收益。第一批 IEEE 的两项退化在第二批未重现，两批之间的负载和 CPU 都变了，无法单独归因。

- 尝试把解压队列放大至 12 或 16 MiB。相对 8 MiB 的向量扫描版本，首轮 XDV 时间变化很小，CPU 时间上升，保留 8 MiB。
- 试过 256 项 FreeType 字符到字形索引缓存。6 个排版项目各 10 对，完整 PDF 变化为 −0.69% 至 0.89%，未合入。
- 宏定义槽位扩大到 16,384 后，首轮 XDV 棋谱只快 0.11%，多语数学在高负载时慢 9.67%。把阈值降至 8 个节点或改用 256 槽、64 节点阈值也未得到稳定改善。保留 1,024 槽和 32 节点的组合。

## 正确性

[本轮摘要](phase13-data.json)的 `checks` 保存验证结果和报告摘要。完整集、压力集的输入、输出判据与页数逐项匹配[既有基线](phase12-validation.json)。完整集检查页面尺寸、方向、文字、渲染像素、辅助文件及项目专属断言，允许时间戳等元数据差异。以下注明字节比较的检查口径更严。

| 检查 | 结果 |
|---|---|
| GCC、发布、宏链表自检、ASan + UBSan 四种构建 | 各通过完整集 77/77，482 页，压力集 4/4，262 页，均检查收敛 |
| 原生测试 | 日常树 Web2C 120/120，完整树 123/123，两个构建树 Kpathsea 各 6/6 |
| Python 测试 | GCC 和发布版各 188/188，无跳过，含第 6、7、8 阶段探针 |
| [宏差分](macro_args_diff.py) | 四种构建与旧版的 14 组终端输出、日志及所生成的 XDV 一致，含 2,500 组实参、10,000 次重定义和错误恢复 |
| [宏定义自检](macro-defs-check.ch) | 最后一个引用释放时实际遍历，核对节点数、尾节点和空终止，另有 [Web2C 用例](../../source/texk/web2c/xetexdir/tests/macro-defs.tex) |
| [格式边界](phase3_faults.py) | GCC 和发布版各 23 组，分别用相对和绝对格式名对照旧版，状态、诊断、产物和文件记录一致，[摘要](phase12-eqtb-faults.json)未变 |
| [XDV](phase12-xdv.json) | 启动页、IEEE、AMS、多语数学、试卷每轮在旧版同步 gzip、新版预读及同步 gzip、新旧版 plain 五条路径逐字节一致 |
| [编辑与撤销](phase12-edits.md) | GCC 复跑 3 个项目、22 个状态，保留历史产物和干净重建的最终 PDF、辅助文件和链接一致 |
| 格式再生成 | 固定日期后，旧 GCC、新 GCC、自检版和发布版新生成的 gzip 格式逐字节一致，样例 PDF 和 aux 也相同 |
| [格式队列](prefetch-test.c) | 线程创建和分配失败、单 CPU、文件替换、同 inode 修改、FIFO、符号链接等通过，独立 TSan 和开启泄漏检查的 ASan + UBSan 通过 |
| [索引扫描](../test_phase4.py) | 覆盖所有 32 个字节位置、跨缓冲区、NUL 和超长行。另做 8 组随机差分，共 207,344 项，标量、AVX2 和插桩版的桶内键与顺序均与传统路径一致 |

组合插桩使用 `ASAN_OPTIONS=detect_leaks=0:halt_on_error=1` 和 `UBSAN_OPTIONS=halt_on_error=1`，覆盖解释器和改动涉及的原生路径，未对全部第三方库插桩。计时用已有的私有格式（`d288cb3a…`）。固定日期重新生成的格式（`35508350…`）只用于兼容性检查。

本机保留旧发布程序和回执，核对 SHA-256 后在 `build/bangtex-pgo/` 内分别原子替换引擎和回执。驱动、校验器、私有格式及系统 TeX 保持原样。切换后用旧发布版、新发布版和 GCC 版分别编译含文件字体、命名字体、中文、连字与数学公式的文档，固定日期下 PDF 和 aux 逐字节相同，`-recorder` 均记录了预期格式。

本机使用 Ubuntu 的系统 TeX Live。在新终端里直接运行仓库构建的引擎时，若没有设置 `TEXMFCNF`，会因找不到 `texmf.cnf` 而报告 `Must increase the hyph_size`。按下方命令设置搜索目录后，已在空白环境中编译通过中英文文档和启动页。其他安装可用 `kpsewhich -all texmf.cnf` 查找相应目录。

## 复跑

从仓库根目录运行。先按 [INSTALL](../../INSTALL) 配置环境和格式，以相同工具链保留上一版引擎及其同目录驱动。以下是本机路径和 CPU 编号。在其他机器上用旧引擎和同一份格式运行 `bench.py run --profile full --check-convergence` 建立本地基线，按实际名称替换 `base`、`old` 和 `taskset` 参数。

~~~bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
src=$PWD/benchmarks/profiling
web=$PWD/build/bangtex-obj/texk/web2c
fmt=$PWD/build/formats/xelatex.fmt
base=$PWD/build/phase9-work/local-baseline-full.json
old=$PWD/build/phase13/release-before/bangtex
new=$PWD/build/bangtex-pgo/bangtex
out=$(mktemp -d "$PWD/build/phase13-repeat.XXXXXXXX")
common=(--before "$old" --engine "$new" --format "$fmt" --baseline "$base")

# 单个项目两批，每批预热一对并测量六对。去掉 --case 可串行运行全部十项。
taskset -c 40,41 python3 -B "$src/phase3.py" default "${common[@]}" \
  --case startup-page --output "$out/startup-1.json"
taskset -c 10,11 python3 -B "$src/phase3.py" default "${common[@]}" \
  --case startup-page --output "$out/startup-2.json"

# 另建带检查的 WEB 变体，生产引擎不执行额外遍历。
make -C "$web" -o Makefile -f Makefile -f "$src/phase2.mk" token-fast \
  OUT="$out/checked" changes="$src/macro-defs-check.ch $src/macro-args-check.ch"
python3 -B "$src/macro_args_diff.py" "$old" "$new" "$out/checked/bangtex"
python3 -B "$src/phase3_faults.py" --before "$old" --engine "$new" \
  --format "$fmt" --output "$out/faults.json"
python3 -B "$src/phase3.py" xdv "${common[@]}" --case startup-page \
  --case ieee-paper --case ams-guide --case polyglot-math --case exam-table \
  --output "$out/xdv.json"
python3 -B benchmarks/bench.py run --engine "$new" --format "$fmt" \
  --profile full --check-convergence --warmups 0 --repeats 1 --output "$out/full.json"
python3 -B benchmarks/bench.py compare "$base" "$out/full.json"
~~~

GCC 对照改用 `build/phase13/before/bangtex` 和 `build/bangtex`，重新生成 `common` 并使用新输出目录。限制 `taskset` 为一个 CPU 可复跑单 CPU 对照。压力集将 `full` 换成 `stress` 并分别运行新旧引擎。完整构建、探针、原生检查和 Python 测试见[复跑步骤](phase12-results.md#复跑)。发布版用 [llvm_pgo_bolt.py](llvm_pgo_bolt.py) 从头构建，训练输入与上一版相同，见[构建记录](phase13-release-build.json)。

在 [JSON](phase13-data.json) 中，`pdf` 保存两批墙钟时间、CPU 时间（毫秒）、峰值 RSS（KiB）与亲和性。`single_cpu`、`isolated_pdf` 分别记录单 CPU 和分项对照。`original` 的墙钟时间以秒为单位。`diagnostics` 含采样、命中数、最小输入和未采用方案的数据。以下命令可只用 Python 标准库复核两批的合并结果。

~~~bash
python3 -B - <<'PY'
import json
from statistics import median

with open("benchmarks/profiling/phase13-data.json") as f:
    data = json.load(f)
for name, build in data["pdf"].items():
    gains, wins = [], 0
    for project in build["cases"].values():
        old, new = ([t for b in project["batches"] for t in b[k]["wall_ms"]]
                    for k in ("before", "after"))
        assert len(old) == len(new) == 12
        gains.append(100 * (1 - median(new) / median(old)))
        wins += sum(a > b for a, b in zip(old, new))
    print(name, f"{median(gains):.2f}%", f"{wins}/{12 * len(gains)}")
PY
~~~
