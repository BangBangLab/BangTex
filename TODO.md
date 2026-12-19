# BangTex 开发计划

目标是缩短单篇 LaTeX 文档从源码到可用 PDF 的时间，同时保持 XeLaTeX 的排版结果、执行顺序和错误行为。分别衡量首次完整编译、原样重编译和局部修改后的重编译。

**第 13 阶段已完成。** [性能分析、实测与复跑方法](benchmarks/profiling/phase13.md)覆盖按文件加载字体、并行解压格式与建立索引、AVX2 扫描 `ls-R`、取词和宏定义回收。在 10 个项目上，相对第 12 阶段同工具链构建，默认 PDF 编译耗时降幅的中位数为 **LLVM 发布版 10.32%**、**GCC 日常版 8.71%**。两批共计各 120 对，分别有 119 对和 114 对更快。[逐次记录](benchmarks/profiling/phase13-data.json)也保留了高负载下的退化和单 CPU 结果。两版各通过 188 项 Python 测试、77 个常规项目和 4 个压力项目。

**第 12 阶段已完成。** [组合结果与复跑方法](benchmarks/profiling/phase12-results.md)覆盖 10 个项目。相比第 11 阶段发布版，默认 PDF 编译耗时下降 **7.56% 至 25.48%**，各项目降幅的中位数为 **18.94%**，峰值 RSS 低约 **128 MiB**。GCC 日常版和 LLVM 发布版分别跑了 60 对，全部更快。两版均通过 77 个常规项目、4 个压力项目和 187 项 Python 测试。[连续编辑与撤销](benchmarks/profiling/phase12-edits.md)的 22 个状态也都与干净重建一致。

[分项实验记录](benchmarks/profiling/phase12.md)涵盖控制序列哈希表、Unicode 表写时复制、ls-R 建表、大格式后台预读、宏实参和原生文字布局，保留了 AVX2 等未采用方案及失败数据。可信的多核 Linux 项目还可在 [多轮编译工具](tools/bangtex-multipass) 中显式提前启动 PDF 驱动和加载 BibTeX 索引。适用条件见 [INSTALL](INSTALL)。

**前期进度**。已完成[第 11 阶段导言区运行时审计扩容与原生 C 校验器](benchmarks/profiling/phase11.md)、[第 10 阶段格式/导言区边界常驻 Zygote（`fork()` CoW）守护进程](benchmarks/profiling/phase10.md)与[第 9 阶段预览压缩、`zlib-ng` 入树与 Clang/ThinLTO/全引擎 PGO/BOLT 发布切换](benchmarks/profiling/phase9.md)。引擎新增按需启用的运行时导言区副作用审计（`BANGTEX_PREAMBLE_AUDIT`）与零 `.fmt` 格式改动的 `contrib_head` `\special`/延迟 `\write` 原生保留，[bangtex_preamble.py](tools/bangtex_preamble.py) 新增 `"audit": true` 审计模式（含 PGF 默认随机种子跨日期重设、LaTeX2e/`expl3` 良性警告重放与本地输入自动追踪）及独立原生 C 校验器 [bangtex-preamble-check.c](tools/bangtex-preamble-check.c)（`libfontconfig` + 硬件 SHA-NI + `pthreads`，4 核全字节命中校验由 112–117 ms 降至 **45–46 ms**，提速 **2.44× 至 2.58×**）；并基于最新源码树同步重建切换通用 `x86-64` 发布版 `build/bangtex-pgo/bangtex`（SHA-256 `381c8a04...`）。7 个新解锁真实项目（`thu-dissertation` 含 `thusetup.tex`、`exam-table` 含 `exsheets`、`beamer-conference`、`chess-lecture`、`bilingual-thesis`、`section-bibliographies` 及 49 页 `XJTU-thesis-2025`）在全部 3 种模式下 **PDF SHA-256 100% 逐字节一致**，`taskset -c 6,7` 实测完整多轮提速 **1.08× 至 2.27×**（CLI）和 **1.13× 至 4.82×**（联合 `--zygote`，49 页西交学位论文由 10.19 s 压至 **5.17 s**，单轮正文编辑由 3.23 s 压至 **1.54 s**）；已通过 Clang ASan/UBSan、166 项 Python 测试、`full 77`（482 页含收敛）、Kpathsea (6/6)、`check-bangtex` (8/8) 及完整 Web2C 检查。默认冷调用路径保持不变。

## 第 0 阶段 · 扩充 Benchmark，优先发现引擎回归

本阶段已完成。见[运行说明](benchmarks/PHASE0.md)和[验收记录](benchmarks/PHASE0-RESULTS.md)。完整回归包含 77 项，默认命令保留原有 33 项。

原有 [Benchmark](benchmarks/README.md) 包含 15 个上游项目和 18 个合成用例，[仓库 XeTeX 基线](benchmarks/baselines/repo-bc89c789-linux.json) 共 329 页。保留这组可比数据。每个新增用例都要说明它能发现哪种错误、怎样判断结果正确。性能数据作为参考。

### 0.1 先让测试能发现“编译成功但结果错误”

- [x] **先验证跨页链接**，基于 [cross-references](benchmarks/synthetic/cross-references/main.tex) 新建用例，保留原用例及其基线。保存每一轮的标签、目录和警告，复用 [已有的链接检查](benchmarks/test_engine.py)，确认第 2 页的前向引用跳到第 3 页，反向引用跳回第 2 页。构造一个文字和页面图像相同、链接却指向错误页的对照文件，确认比较器能报出源页和错误目标。
- [x] 扩展 [bench.py](benchmarks/bench.py) 和 [oracle.py](benchmarks/oracle.py)，按用例声明每轮预期的退出状态、关键诊断、文件及内容。允许预期失败且没有 PDF 的用例。保留旧报告的读取能力。
- [x] 保留逐页尺寸、旋转、文本、96 DPI 像素和辅助文件比较。对精细排版记录行数，以 sp 为单位比较盒子尺寸和基线位置，并对关键区域做高分辨率渲染检查。
- [x] 给比较器本身加反例。交换两次延迟写入、删掉一条警告、改变一个盒子宽度、留下旧的辅助文件，分别验证测试能定位差异。只归一化已说明的时间戳和临时路径等易变字段。
- [x] 分开报告通过、输出差异、意外失败、崩溃、超时、结果不稳定和缺依赖跳过。失败时保留复现命令、引擎与格式版本、首个分歧轮次、页码、日志和相关文件。

### 0.2 新增复杂文档

每个项目固定源文件、资源、字体、编译步骤和许可信息。优先选可离线复现的公开源码，沿用 [上游清单](benchmarks/upstream/cases.json) 的哈希校验。对难定位的故障另写最小用例。

| 已覆盖的项目 | 组合场景 | 重点检查的错误 |
| --- | --- | --- |
| 中文学位论文 | 多章、双语摘要、目录、图表清单、罗马页码切换、交叉引用 | 章首页错位、页码未重置、目录或书签指错页 |
| 长篇技术书 | 双面排版、页眉标记、跨页长表、索引、脚注、空白页 | 表头重复或丢失、页眉继承错误、脚注被截断 |
| 双栏科研论文 | 跨栏浮动体、公式组、子图、引用和附录 | 浮动体乱序、编号漂移、正文或图片丢失 |
| 多语言数学教材 | 中日韩文、阿拉伯文、组合附标、行内公式、字体特性交替 | 双向顺序错误、错误复用字形、断行或公式尺寸变化 |
| Beamer 课程 | 多层覆盖、重复帧、TikZ、PGFPlots、导航链接 | 覆盖层串页、图片错位、页数或导航目标错误 |
| 图集与海报 | 大图、透明 PNG、多页 PDF、裁剪、旋转、同一资源多次变换 | 错用图片页、裁剪状态泄漏、重复嵌入导致内存异常 |
| 文献与索引项目 | 多文件引用、BibTeX 和 Biber 两种文献流程、MakeIndex 索引 | 中间结果过期、排序变化、引用未收敛、额外编译轮次 |

- [x] 先加入中文论文、多语言教材和双栏论文，再补齐其余场景。每个项目至少提供一个能独立判断对错的断言，例如指定标签应指向的章节和页码。
- [x] 扩展编译流程描述，记录每个外部工具的输入、输出、执行次序和超时。固定轮次用于可比计时，另做有轮次上限的收敛检查，识别反复振荡的辅助文件。

### 0.3 用小用例触发边界条件

- [x] 组合嵌套输入、活动字符、动态类别码、分组、全局赋值和条件展开。让后续宏读取前一步的结果，检查**解释器状态**是否正确恢复。
- [x] 让后续输入依赖**刚得到的排版结果**。段落后立即读取 `\prevgraf`，装盒后立即读取 `\wd`、`\ht`、`\dp` 并决定下一段内容。覆盖连字边界、断词、字距、零宽字符和同一字体的不同字号。
- [x] 在**分页时**组合自定义 `\output`、插入项、页眉标记、复制或丢弃的盒子、立即写入与延迟写入。逐项核对事件顺序、次数及同轮回读结果。
- [x] 检查**文件查找和缓存失效**，覆盖不同目录下的同名文件、大小写冲突、输出目录、首次查找失败后新建文件、同路径替换字体或图片，以及损坏或过期的格式文件。复用现有 [文件查找](benchmarks/test_casefold.py) 和 [原生字体格式](benchmarks/test_native_fmt.py) 测试。
- [x] 测试**失败后的恢复**，在嵌套输入中分别触发未定义命令、缺文件、损坏图片和写入失败。检查首个错误的位置、退出码、错误后的写入及残留产物。修复输入后在原目录重编译，排查旧结果污染。
- [x] 模拟**连续编辑**，按“完整编译 → 原样重编译 → 修改首章或末章 → 替换依赖 → 撤销”执行。每一步都与同一份源码在空目录中按相同规则重新编译的最终结果比较。
- [x] 用**压力测试**查找偶发错误。按固定随机种子组合上述操作，覆盖超长段落、频繁切换字体、大量小文件和大量页面。记录种子和执行顺序。重复运行并缩减失败输入，保留能稳定复现的最小样例。

### 0.4 建立基线并验收

- [x] 对兼容场景比较仓库原版 XeTeX、修改前的 BangTex 和候选版本。各自使用兼容的私有格式。BangTex 专有行为用明确断言验证。记录已知差异及其原因，逐项审核基线更新。
- [x] 将测试分为提交前快速检查、完整回归和长时间压力测试。固定工具链、字体、时间和区域设置，报告缺失依赖。对实际引擎缺陷按 [仓库规范](AGENTS.md) 补 Web2C 原生回归测试。
- [x] 性能参考沿用一次预热、至少三次测量，记录各轮耗时、总耗时中位数、波动、CPU 时间和峰值内存。按项目列出退化，单列缺字体和外部工具耗时。输出检查放在计时区间之外。
- [x] **验收时复跑原有 33 项**，确认它们仍可与历史基线比较，新增项目有可复现的基线，预设错误都能被检查器捕获。完整报告列出所有跳过和已知问题，候选版本没有未解释的新增差异。性能改善不能抵消正确性失败。

## 第 1 阶段 · 用数据确定重构顺序

- [x] **定位耗时**。覆盖第 0 阶段的九个复杂项目，另选启动、宏密集型、中文、双向文字、图像、立即读盒子和压力用例。分开测量格式加载、文件及字体查找、取词与展开、塑形、断行、分页、写 XDV 的 CPU 样本。每个样本只归入一个阶段，保留无法归类的部分。
- [x] **核对完整工作流**。按原轮次运行，区分引擎自身 CPU、等待、字体生成、PDF 驱动和文献索引工具。分离 XDV/PDF 的数字只用于归因，正常管道的总时间单列。校验输入、每轮诊断及最终输出，核对探针对结果及耗时的影响。
- [x] **记录依赖**。在隔离构建中观测跨节点塑形和图片尺寸读取。逐次记录就绪、执行结束、首次使用或失效、输入和结果大小。统计任务耗时分布、同时未消费的结果数及可用于重叠的主线程时间。节点复用、重测、复制、释放和退出要能区分。
- [x] **估算净收益**。按事件顺序回放 2、4、8 个工作线程，比较零开销和有复制、排队、合并开销的情形。对立即消费的任务单独核算。结合[单节点实验](benchmarks/profiling/bidi_parallel.md)给出可证伪的判断。
- [x] **用对照实验决定下一步**。按文档类型提交瓶颈、收益范围和复跑步骤，选一个能单独验证的任务。可并行部分较小时，先实测消除重复工作的收益，并写明何时再评估线程池。

[第一阶段报告与复跑步骤](benchmarks/profiling/phase1.md)记录了 27 个首轮 CPU 剖析、28 个项目的 49 轮依赖跟踪和五组格式对照。启动页约 62% 的引擎 CPU 样本落在加载格式，清华论文和 Beamer 会议稿取词与展开分别约占 65% 和 72%。所有 122 次图片尺寸查询都立即取用。文本跨节点调度对真实项目的收益估计较小。以下顺序据此调整。

## 第 2 阶段 · 同步重构和实测

### 2.0 恢复可运行的检查入口

- [x] 从匹配本仓库手册的 TeX Live 修订补齐 `install.texi`、`ref.txi`，记录[来源及校验值](benchmarks/profiling/phase2.md)。`make -C build/bangtex-obj/texk/web2c check-bangtex` 生成手册并执行全部 5 项 XeTeX 测试。当时通用 `check` 因缺少 `ctie.man` 等组件停止，第 3 阶段已修复。

### 2.1 接口与生命周期

- [x] [所有权与调用链](benchmarks/profiling/phase2-ownership.md)列出启动、表恢复、取词、排版、文件查找、字体、图片、输出和退出的写入者、首次使用、释放与失效条件。仅拆分格式 I/O。主线程继续独占 `mem`、`eqtb`、输入栈、节点、诊断和外部副作用。
- [x] 保留上游 WEB 和生成流程。`xetex.ch` 与 `xetex.defines` 接入不透明格式句柄，C 接口写明借用缓冲、所有权转交、字节单位、失败状态和关闭语义。

### 2.2 同步格式流

- [x] [Web2C 适配层](source/texk/web2c/xetexdir/bangtex-format-web.c)负责查找、记录、报错与提前退出清理。[字节流](source/texk/web2c/xetexdir/bangtex-format.c)接管二进制文件，区分标准库对象、描述符和 zlib 所有权。保持 gzip、plain、1 MiB 缓冲和级别 1。字节序、范围检查、表恢复和原生字体重建仍在原调用点执行。
- [x] 读写均在交换字节前检查长度。覆盖短读写、构造失败、关闭失败、重复清理、CRC、尾部截断、版本错误、缺字体及同路径恢复。先前已拒绝格式时只回收资源。正常加载的关闭错误在读正文前报告。

### 2.3 多轮格式缓存

- [x] [bangtex-multipass](tools/bangtex-multipass) 增加 `--format-cache DIR`，要求显式可信 `--format`。按内容校验与原子发布，每次调用校验一次。验证损坏恢复、并发发布、同路径更换、首次启动前回退及引擎报错不重试。保留原有轮次、BibTeX 顺序和最终 PDF 策略。
- [x] 对照原 gzip、重构后 gzip、计入校验的缓存命中，并直接运行多轮命令测首次建缓存。单页首次使用有额外开销，默认关闭。

### 2.4 宏展开实验

- [x] 在隔离构建中统计取词、参数插入、列表结束、条件与特殊控制序列、回退和重扫。通过 [token-fast.ch](benchmarks/profiling/token-fast.ch) 只尝试已分词列表中的普通字符和部分无需展开的控制序列，对齐、括号、参数和展开仍走原路径。
- [x] 六对交替 AB/BA 测量中，清华论文、Beamer 会议稿、国际象棋讲义分别提升 0.76%、1.15%、1.08%。没有达到至少两个真实宏密集项目各提升 2% 且各胜出至少五对的条件。候选保留在实验目录。后续候选也要排除其他项目同时超过 2% 和 15 ms 的可复现退化。

### 2.5 同步验收

- [x] 正式引擎与缓存格式各通过 quick 14、full 77 和固定种子 stress 4 项两遍。宏候选另跑同样的输出比较。10 项共 25 轮核对 XDV，另验原生测试、Python 测试、ASan、UBSan 和泄漏。详见[数据与复跑步骤](benchmarks/profiling/phase2.md)。保留第 0 阶段基线和原有默认 33 项。

commiy## 第 3 阶段 · 修复同步路径并验证 gzip 预读

已完成。见[第三阶段报告和复跑命令](benchmarks/profiling/phase3.md)。按顺序冻结对照，先修复再验收。任何输出或诊断差异都要先定位，禁止用提速抵消。

### 3.0 补齐完整 Web2C 工具链

- [x] 从[匹配的 TeX Live 源码](source/WEB2C-SOURCES.md)恢复缺少的程序、手册、测试、构建规则和依赖库，保留许可和逐文件校验值。修正现代 Autoconf 的头文件检查和 ptexenc 接口版本差异。构建不下载源码，不安装到系统。
- [x] 日常构建保留 `build/bangtex-obj` 和 `build/bangtex`。完整构建用 `./build.sh --full --parallel` 和独立的 `build/full-obj`，两者均支持 `--make`。在干净副本中验证，完整构建不得改写日常产物。
- [x] 修复 MetaPost 生成 MPX 后的目录缓存失效和外部日文引擎的格式查找。日常 `check-bangtex` 5 项、日常通用 `check` 109 项、完整 Web2C 112 项、Kpathsea 6 项全通过，无跳过。记录[实际程序及测试名称](benchmarks/profiling/phase3-checks.json)。

### 3.1 按分配栈修复泄漏

- [x] 固定最小 `-ini`、加载与退出任务，解析旧版 126 个分配共 3,522 字节的栈。释放配置续行、未引用的 ls-R 目录、临时路径与数组、变量值、输入名和扩展名。保持共享哈希中的目录所有权及查找顺序。
- [x] 加入[路径回归](source/texk/kpathsea/tests/cnfpaths.test)和[真实引擎泄漏检查](benchmarks/test_format_leaks.py)。验证续行遇 EOF、嵌套展开、重复目录、冷启动、坏格式和缺文件早退。单独修复失败查找残留的 16 字节。最小任务启用 LSan，不对全部外部库作零泄漏承诺。

### 3.2 排除宏展开退化

- [x] 固定输入和解释器主体，分开记录正文前、导言、展开循环与剩余耗时。替换启动对象、重排同一批对象并检查分配次数。退化主要发生在展开循环，硬件缓存计数因主机权限未获得。
- [x] 将解释器放到链接顺序前部。正式接入线程库后再次检查关闭模式，在 Linux x86-64 上对齐展开函数，消除两个核心上重现的约 4.2% 退化。未采用第 2 阶段取词候选。保留[慢样本和重测](benchmarks/profiling/phase3-macro.json)。

### 3.3 冻结并验收同步参考

- [x] 在引入线程前，gzip 和缓存 plain 分别核对 quick 14、full 77、固定种子 stress 4 项两遍。10 项共 25 轮 XDV 与旧版一致。复跑 Python、原生、流故障注入及 ASan、UBSan、LSan。
- [x] 正常 PDF 工作流逐项目一次预热、六对交替 AB/BA，记录每步墙钟时间、CPU 和峰值 RSS。对可疑退化换核心复测，记录波动及未通过的中间版本。保留第 0 阶段基线。

### 3.4 回放并隔离单生产者原型

- [x] 采集 31,483 次读取的偏移、长度、耗时及间隔。按请求顺序[回放](benchmarks/profiling/phase3-replay.json) 64、256、512、1024 KiB 共四种块长和 2、4、8 个槽位，计入额外复制和满队列等待。最优配置估计每轮净省 80.76 ms，超过 15 ms 原型门槛。
- [x] 一个生产者顺序解压，主线程按需消费。环形队列最多 8 MiB。只有主线程访问 TeX 表、文件查找、记录器和诊断。按同步 zlib 的读取范围提交错误，保留首个失败请求及关闭时机。启动失败可在消费前回退。取消时唤醒等待方，回收线程后释放缓冲并关闭文件。
- [x] 覆盖满队列取消、空队列等待、资源不足、读取错误、短尾、CRC、多个 gzip 成员及同路径恢复。修正大请求恰好填满时的截断诊断。记录启动、等待、复制、阻塞与内存。与同步 gzip 和已准备的 plain 分开比较。

### 3.5 正式接入和复验

- [x] 先让原型通过完整回归、XDV、故障对照、TSan、ASan、UBSan、LSan 和性能门槛。至少两个上游项目各快 2% 且至少胜出六对中的五对。其他项目不得出现同时超过 2% 和 15 ms 的可复现退化。
- [x] 由 Autoconf 检测 Linux、捆绑 zlib、pthread 和 pread。第 3 阶段仅 `BANGTEX_FMT_PREFETCH=1` 启用。第 12 阶段改为按可用 CPU 和格式大小自动选择，plain、写格式和不支持的平台继续同步。验证强制关闭线程支持的构建。
- [x] 正式版重新验收。四个上游项目达到门槛，所有代表项目的关闭模式变化小于 1%。已有 plain 的六组对照均更快。仅把预读用于需要直接读 gzip 的任务，保持默认关闭。详见[逐轮数据](benchmarks/profiling/phase3-prefetch.json)。

### 3.6 后续同步优化与多任务调度的进入条件

- [x] [分开测量](benchmarks/profiling/phase4-survey.json) Kpathsea 的 ls-R 建表、哈希插入、目录缓存与 Fontconfig 初始化。BangTex 默认用临时桶尾指针按原序插入，分配失败时回退，设 `BANGTEX_FAST_LSR=0` 可关闭。[串行对照](benchmarks/profiling/phase4-index.json)中三个上游项目达到门槛。保留大小写、输出目录、生成文件可见性和缺字体处理，全进程查找失败缓存仍可选。
- [x] [分别测量](benchmarks/profiling/phase4-workflow.json)每轮生成 PDF、仅最终生成 PDF、格式复用、两者组合和单独启用 gzip 预读。计入实际命令的准备和校验时间。依赖中间 PDF 或驱动副作用的文档继续使用原流程。
- [x] [本机复测](benchmarks/profiling/phase5.md)覆盖 1、2、4 个核心，GCC 12 与 13，私有格式冷热缓存及原生字体格式。单核预读在五份新增上游文档中均未达标。
- [ ] 捆绑 zlib 升级时重新验证错误边界。扩大默认启用范围前需要独立的跨平台证据。

仅当重新探测发现足够多的独立任务时才建设通用线程池。当前格式预读不依赖此项。

- [ ] **先离线验证**。对选定计算重放真实输入，测量一次提交、唤醒、复制、合并、销毁的成本和吞吐。按实测盈亏点选择同步执行或批处理。若端到端收益小于正常波动，记录停止原因和重新启动实验的条件。
- [ ] 只接入一个通过验收的任务类型。首版默认关闭，单线程模式不创建工作线程。为每个任务分配序号与所属代次，限制线程数、队列长度及在途字节。满队列时由主线程同步计算或先回收，工作线程不得等待主线程处理 TeX 回调。
- [ ] 主线程在首次使用前按依赖收取结果，按原顺序提交副作用。定义就绪、运行、完成、已提交、已丢弃的状态转换。覆盖重复等待、取消、过期结果、资源不足、启动失败、退出时有未完成任务。先停止接收，再取消或排空、回收线程，最后销毁共享资源。
- [ ] 通过固定种子扰动顺序，强制逆序完成、满队列、极低内存预算、错误和中途退出。用 TSan 查竞争，超时和资源计数检查死锁与泄漏。主线程只重算尚未提交且可安全重放的任务。
- [ ] **原型验收**。单线程及 2、4、8 线程分别运行第 0 阶段各组，逐轮与同步参考比较。报告普通 PDF 的中位数、波动、峰值内存、排队等待和回退次数，在真实项目及未调优项目上复核。若只在合成压力场景获益，保留实验结论和单线程默认值。

### 3.7 延后的排版接口

- [ ] 文本调度只在新跟踪显示真实项目有净收益时重启。分别隔离 HarfBuzz 缓冲、FT face 和缓存、Graphite 迭代器及 ICU 状态。先在单线程交替使用两个上下文，核对 UTF-16 全文、范围、脚本方向、字号和特性、字距及度量模式。
- [ ] 核对字形顺序、坐标、宽高深、舍入、零宽字形、断词重测与 ActualText。验证复制、释放和地址复用，主线程按节点代次提交。
- [ ] 图片先寻找早于边界查询且不改变文件可见性的就绪点。拆分路径选择、文件快照、页码及裁剪框、尺寸计算和提交，覆盖坏文件、多页 PDF 与同路径替换。

## 第 4 阶段 · 加速重复编译

- [x] [多轮编译工具](tools/bangtex-multipass)支持显式声明的独立静态导言区。记录引擎、基础格式、宏包、字体、搜索路径、配置及输入依赖，试载后原子发布。已测试命中、失效、并发发布和损坏恢复。见[示例](benchmarks/profiling/preamble-example)与[适用条件](INSTALL)。
- [x] 完成[正文前缀复用的可行性评估](benchmarks/profiling/phase6.md)。未找到已验证的恢复点，继续完整编译。
- [x] **用第 0 阶段的连续编辑用例验收导言区缓存**。5 个项目的 [22 个编辑状态](benchmarks/profiling/phase4-edits.json)与完整编译一致。已分开报告准备、命中、重建、磁盘占用和 gzip 预读的收益。多语言数学样例相对仅末轮 PDF 的 plain 缓存命中快 40.45%，短导言区的 BibTeX 样例慢 10.73%，详见[第四阶段报告](benchmarks/profiling/phase4.md)。

## 第 5 阶段 · 发布与持续回归

- [x] [八组配置](benchmarks/profiling/phase5-data/matrix.json)各通过 quick 14、full 77 和 stress 4 项两遍。[专项检查](benchmarks/profiling/phase5-checks.json)包含预读开关各 104 项 Python 测试、日常 check-bangtex 7 项、两份 Web2C check 111 和 114 项、两份 Kpathsea 各 6 项。无新增失败。
- [x] [五份未参与本轮调优的上游文档](benchmarks/profiling/phase5.md)在双核热缓存下快速 ls-R 均快 3.27% 至 4.75%。记录预读、缓存、普通 PDF 和仅末轮 PDF 的适用条件、峰值内存和回退方式，维持现有默认设置。
- [x] 用工作区最新源码重建 PGO，并通过 [TexBang 西交硕士论文基准](benchmarks/profiling/texbang-xjtu.md)。默认示例编译为 49 页，84 份输出核对通过。相对旧 PGO，首次全文编译耗时中位数下降 1.54%，单章预览下降 5.01%，缓存全文预览基本持平。
- [ ] **暂缓**在独立的低核机器和其他平台上复跑。保留各自引擎、私有格式和本地参考，按[复跑说明](benchmarks/profiling/phase5.md)分别评分。单机限制 CPU 亲和性的结果只代表本机。

## 第 6 阶段 · 局部重编译评估

- [x] 五个项目、37 个连续编辑状态和 118 轮 XDV 与完整编译匹配。记录首章、末章、插页、跨章引用、依赖和撤销，逐轮核对诊断、辅助文件和收敛。
- [x] [离线回放](benchmarks/profiling/phase6-replay.json)检查 2,686 个候选位置，均有未验证的状态或写入。清华论文修改末章的零成本上限为 13.96%，计入整表快照等成本后估算为 2.84%，其余四项为负。暂不启动原型。
- [x] [拆分长导言区中的类、宏包及字体初始化耗时](benchmarks/profiling/phase7.md)，核实能否在保留警告、文件可见性和动态输入的条件下复用。保持静态导言区显式声明。
- [x] 在隔离构建中验证[写时复制和私有文件重放](benchmarks/profiling/phase8.md)，复评正文复用。进入原型阶段仍需至少两个项目且含真实上游文档，各安全净省至少 10%、超过 100 ms 和两倍样本标准差。本轮无项目达标。

## 第 7 阶段 · 复用长导言区的类初始化

- [x] [隔离探针](benchmarks/profiling/phase7.ch)记录 8 个项目首次和原样编译的 46 轮导言区及 7 轮恢复结果。定位清华类首次颜色指令、PGF 的时间依赖和双语论文的字体警告。只为通过审核的声明及依赖组合开放缓存。
- [x] [多轮工具](tools/bangtex-multipass)支持每轮 PDF 和同一轮按序执行多个 BibTeX 作业。保持默认仅末轮 PDF。新增 `thu-master-fandol` 和 `scrartcl` 两个显式配置，保留独立文件与守卫，准备失败时完整编译。
- [x] [逐轮核对](benchmarks/profiling/phase7-checks.json)新增 12 个编辑状态共 44 轮，并复跑原有 5 个项目的 22 个状态。验证动态日期和钩子、文件遮蔽、失败退出、辅助文件、XDV、PDF、链接及收敛。
- [x] [实测并复算](benchmarks/profiling/phase7-report.json)相同 PDF 策略下的完整命令。本机每轮 PDF 时，相对已校验的 plain 格式缓存，清华论文原样和正文编辑分别省时 21.91% 和 21.97%，试卷分别省时 35.17% 和 34.07%。试卷修改静态前缀后重建慢 0.82%。旧工作流未复现同时超过 2% 和 15 ms 的退化。
- [ ] **暂缓**在独立机器复核两组结果。遇到 TeX Live、字体或查找集合不同，先逐组合审核输入和动态行为，保留现有回退。
- [x] [降低 Fontconfig 校验开销](benchmarks/profiling/phase8.md)。本机双核条件下，单独校验从 102 ms 降至 69 ms。继续检查同路径替换、配置变更及先前缺失的文件，已用完整命令验证净收益。

## 第 8 阶段 · 校验开销与轻量正文快照

- [x] [导言区校验](tools/bangtex_preamble.py)在多个可用 CPU 上重叠执行字体清单和配置检查，再并行校验快照及依赖。单核串行，缓存键和内容检查保持不变。
- [x] [配对测量](benchmarks/profiling/phase8-report.json)覆盖四个项目。相对第 7 阶段的缓存命中，双核原样重编译耗时下降 0.46% 至 7.30%，清华论文换核复测下降 1.60%。单核对照未超过双重退化线。
- [x] [正文实验](benchmarks/profiling/phase8_body.py)核对五个项目的末章编辑。12 轮验证写时复制和文件前缀恢复，4 轮因辅助文件变动完整执行。清华论文和索引手册估算净省 4.75% 和 3.52%。保留隔离验证工具，未启用正文复用。
- [x] [回归记录](benchmarks/profiling/phase8-checks.json)覆盖第 0 阶段、34 个导言区编辑状态、预读开关、Web2C 和 ASan、UBSan。重新考虑正文复用的条件见[第 8 阶段报告](benchmarks/profiling/phase8.md)。

## 第 9 阶段 · 预览压缩、`zlib-ng` 与 Clang/ThinLTO/全引擎 PGO/BOLT

- [x] **预览模式 PDF 压缩级别**。[多轮工具](tools/bangtex-multipass)新增可选 `--pdf-compression 0-9`（复用标准 `-output-driver`，默认保持 `xdvipdfmx` 的 `-z 9`）。[配对评测](benchmarks/profiling/phase9-pdf-zip.json)显示在 `image-atlas` 上 `-z 1` / `-z 0` 使完整管道提速 8.93% / 18.32%（驱动单测 +17.42% / +35.85%，`-z 0` 使 Poppler 渲染再快 54.4% 但体积膨胀 279×）；纯文字项目端到端收益小于 0.7%。
- [x] **`zlib-ng 2.3.3` 隔离验证**。[隔离驱动](benchmarks/profiling/phase9_zlib_ng.py)通过 ASan/UBSan/LSan、TSan、23 项格式边界差分、双向 `.fmt` 互操作及 `full 77` 回归。[配对测量](benchmarks/profiling/phase9-zlib-ng.json)中默认 gzip 全部 8 项以 6/6 胜出（+2.60% 至 +9.52%），预读模式再提速 +1.54% 至 +6.01%，plain 模式无退化，`-ini` 提速 3.96%。
- [x] **`Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT`**。[构建与对照脚本](benchmarks/profiling/llvm_pgo_bolt.py)验证 `--use-gnu-stack` + `llvm-strip-18` 安全裁剪，在[分层消融](benchmarks/profiling/phase9-ablation-llvm.json)与[9 项组合评测](benchmarks/profiling/phase9-combined.json)中，组合产物相对旧 GCC PGO 9 项均 6/6 胜出（+5.56% 至 +14.09%），在[西交 49 页论文基准](benchmarks/profiling/phase9-xjtu.json)中五项指标全面提速 8.09% 至 11.51%（84 份 PDF 与 SyncTeX 通过）。通用 `x86-64` 与 `-march=x86-64-v3` 均通过 `full 77`、`stress 4×2`、25 轮 XDV 逐字节一致及 145 项 Python 测试。详见[第 9 阶段报告](benchmarks/profiling/phase9.md)。
- [x] 将 `zlib-ng 2.3.3` 正式合入 `source/libs/zlib`（更新 [NOTICE.md](NOTICE.md) 与 [WEB2C-SOURCES.md](source/WEB2C-SOURCES.md)），重建默认 `./build.sh` 与完整 `--full`（通过 `zlib.test`、日常 Web2C 111 项、完整 Web2C 114 项、Kpathsea 6 项、23 项边界差分与预读 0/1 各 145 项 Python 测试）；基于新源码树重建通用 `x86-64` 版 `Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT`（含内置 `zlib-ng` 与 `BANGTEX_FMT_PREFETCH`），全门禁通过后正式切换为 `build/bangtex-pgo/bangtex`。

## 第 10 阶段 · 格式/导言区边界常驻 Zygote（`fork()` CoW）守护进程

- [x] **引擎内单线程停驻与原生客户端**。保持上游 `xetex.web` 原文，通过 [xetex.ch](source/texk/web2c/xetexdir/xetex.ch)、[bangtex-zygote.c](source/texk/web2c/xetexdir/bangtex-zygote.c)/[.h](source/texk/web2c/xetexdir/bangtex-zygote.h)、[texmfmp.c](source/texk/web2c/lib/texmfmp.c)、[openclose.c](source/texk/web2c/lib/openclose.c)、[XeTeXLayoutInterface.cpp](source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp) 与 [XeTeXFontMgr_FC.cpp](source/texk/web2c/xetexdir/XeTeXFontMgr_FC.cpp) 在 `w_close(fmt_file); eqtb := zeqtb;` 边界停驻并预热 `XeTeXFontMgr`；经私有 `0600` `AF_UNIX` + `SCM_RIGHTS` 协议并发 `fork()` 作业，支持整组断连取消、两阶段校验拒收与透明冷回退、完整每请求状态重置（Kpathsea/日期/时区/计时器/随机种子/CLI/`-recorder` 预读回放）及子进程跳过 CoW 共享 Fontconfig 析构。默认冷启动路径零改动。
- [x] **`inotify` 守护进程与多轮工具集成**。新增纯标准库 Linux `inotify` 守护进程与直连客户端 [bangtex_zygote.py](tools/bangtex_zygote.py) / [bangtex-zygote](tools/bangtex-zygote)，监控 `.fmt`、`texmf.cnf`、`ls-R`、Fontconfig 目录及静态导言区依赖；[多轮工具](tools/bangtex-multipass)支持 `--zygote DIR` 与 `--zygote-socket PATH`，联合 `--preamble-cache` 时彻底消除每轮 `fc-list` 轮询。
- [x] **全门禁验证与 `Clang+ThinLTO+PGO+BOLT` 同步升级**。通过 Clang ASan+UBSan 探针、新增 [test_zygote.py](benchmarks/test_zygote.py)（11/11）、156 项全量 Python 测试、Kpathsea (6/6) / `check-bangtex` (7/7) / 完整 Web2C `check`、单个常驻 Zygote（`BANGTEX_ZYGOTE_REQUIRE=1`）下的 `full 77`（482 页，77/77 MATCH）、`stress 4×2` 及 33 项 53 轮 XDV SHA-256 逐字节一致。同步重建并切换 `build/bangtex-pgo/bangtex`（SHA-256 `8aacbb5e...`），`taskset -c 6,7` 配对实测基础 `xelatex.fmt` 提速 **1.19× 至 2.79×**、静态导言区提速 **2.15× 至 4.22×**、空作业 **20.43×**、4 路并发 **10.39×**、49 页西交硕士论文单轮再省 **272 ms**（1.092×）。详见[第 10 阶段报告](benchmarks/profiling/phase10.md)。

## 第 11 阶段 · 导言区运行时审计扩容与原生 C 校验器

- [x] **引擎运行时导言区审计与 `contrib_head` 节点原生保留**。保持上游 `xetex.web` 原文，新增 [bangtex-preamble-audit.c](source/texk/web2c/xetexdir/bangtex-preamble-audit.c)/[.h](source/texk/web2c/xetexdir/bangtex-preamble-audit.h) 与 [xetex.ch](source/texk/web2c/xetexdir/xetex.ch) 钩子，仅在 `BANGTEX_PREAMBLE_AUDIT` 启用时输出 JSONL 审计日志（拦截时钟、计时器、随机数、日期、文件时间、`\openin`/`\openout`/文件及 Shell 写入与不安全节点），并在 `\dump` / `load_fmt_file` 边界零格式改动保留 `page_head`/`contrib_head` 上的 `special_node` 与非 Shell 延迟 `write_node`（`<=17`）。新增 Web2C 原生回归 [xetex-preamble-audit.test](source/texk/web2c/xetexdir/xetex-preamble-audit.test)。
- [x] **独立原生 C 校验器与 v3 拆分槽位缓存**。新增 [bangtex-preamble-check.c](tools/bangtex-preamble-check.c)（由 [build.sh](build.sh) 编译至 `build/bangtex-preamble-check`），结合直连 `libfontconfig`、运行时分派硬件 SHA-NI SHA-256 与 `pthreads` 并发校验；4 核全字节命中校验降至 **45.2–45.7 ms**（提速 **2.44× 至 2.58×**，与 Python 逐比特一致且支持 `BANGTEX_PREAMBLE_CHECK=0` 透明回退）。
- [x] **通用 `"audit": true` 模式与 7 项真实项目全门禁验收**。[bangtex_preamble.py](tools/bangtex_preamble.py) 接入运行时审计、PGF 默认随机种子跨日期重设、LaTeX2e/`expl3` 良性警告重放与本地输入自动追踪，并修复 [bangtex_zygote.py](tools/bangtex_zygote.py) 同槽位 `.fmt` 发布 `inotify` 竞态。通过 Clang ASan+UBSan、[test_phase11.py](benchmarks/test_phase11.py)（10/10）、166 项全量 Python 测试、Kpathsea (6/6) / `check-bangtex` (8/8) / 完整 Web2C `check`，并重建切换 `build/bangtex-pgo/bangtex`（SHA-256 `381c8a04...`，通过 `full 77` 482 页 77/77 MATCH）。7 项真实文档（含 49 页 `XJTU-thesis-2025`）全模式 **PDF SHA-256 100% 逐字节一致**，`taskset -c 6,7` 完整多轮提速 **1.08× 至 2.27×**（CLI）和 **1.13× 至 4.82×**（联合 `--zygote`）。详见[第 11 阶段报告](benchmarks/profiling/phase11.md)。
