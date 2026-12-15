# 第 11 阶段 · 导言区运行时审计扩容与原生 C 校验器

本阶段围绕“扩大安全静态导言区缓存覆盖面 + 降低冷命令行全字节校验开销”两条主线推进，继续保持上游 [xetex.web](../../source/texk/web2c/xetexdir/xetex.web) 原文不变（全部引擎改动通过 `.ch` 与独立 C 文件接入）、默认冷启动路径零额外开销、`.fmt` 二进制线格式零破坏。

## 1. 核心改动

### 1.1 引擎侧通用导言区副作用审计与贡献列表 `\special` / 延迟 `\write` 保留

- 新增 [bangtex-preamble-audit.h](../../source/texk/web2c/xetexdir/bangtex-preamble-audit.h) 与 [bangtex-preamble-audit.c](../../source/texk/web2c/xetexdir/bangtex-preamble-audit.c)，并通过 [xetex.ch](../../source/texk/web2c/xetexdir/xetex.ch)、[xetex.defines](../../source/texk/web2c/xetexdir/xetex.defines)、[xetex.h](../../source/texk/web2c/xetexdir/xetex.h)、[xetex.am](../../source/texk/web2c/xetexdir/am/xetex.am) 和 [texmfmp.c](../../source/texk/web2c/lib/texmfmp.c) 接入：
  - 仅在设置环境变量 `BANGTEX_PREAMBLE_AUDIT=PATH` 时启用（未设置时热路径仅单次零值整数判空，并将 `BANGTEX_PREAMBLE_AUDIT` 加入 Zygote 不可变环境白名单）。
  - 实时输出 JSONL 事件，拦截并记录全部潜在非确定性/外部副作用原语：系统时钟读取（`\time`/`\day`/`\month`/`\year`）、计时器（`\elapsedtime`/`\resettimer`）、随机数（`\randomseed`/`\uniformdeviate`/`\normaldeviate`/`\setrandomseed`）、日期与文件时间（`\creationdate`/`\filemoddate`）、输入探测（`\openin` 含命中/未命中路径）、输出流与文件/Shell 写入（`\openout`、`\write0..15`、`\write18`），以及 `\dump` 时刻的模式/分组栈、页面状态、未关闭读写流和非安全节点。
- **零格式破坏的贡献列表 `\special` 与延迟 `\write` 原生保留**：
  - 定位了历史上 `\dump` 丢失 `xcolor` / `hyperref` / `changepage` 导言区节点（如 `\special{color push gray 0}`、`pdf:majorversion 1`、`pdf:minorversion 5`、`dvipdfmx:config C 0x0010` 以及 `XJTU-thesis-2025` 的 `\write1{\noexpand\providecommand\noexpand\oddpage@label[2]{}}`）的根因：LaTeX2e 类初始化中的 `\onecolumn` / `\clearpage` 会留下 `page_head` 上的空 `\write-1{}` 与 `dead_cycles=1`，导致 Knuth 原版 `its_all_over()` 在 `\dump` 时提前触发假分页并清空节点；同时 `load_fmt_file()` 虽已随 `mem[hi_mem_min..mem_end]` 完整恢复 `link(contrib_head)`，但未推进 `tail`。
  - 在 `BANGTEX_PREAMBLE_AUDIT` 激活的 `\dump` 路径下，若 `page_contents=empty` 且 `page_head` 与 `contrib_head` 上仅含 `special_node` 与非 Shell 延迟 `write_node`（流号 `<=17`），`its_all_over()` 直接放行、`store_fmt_file()` 审计并把 `page_head` 节点顺序合并到 `contrib_head`、`load_fmt_file()` 校验并推进 `tail` 指向末尾。若出现任何字符/盒子/胶/非安全节点，则立即记录 `page_nonempty` / `page_unsafe_node` / `contrib_unsafe_node` 触发审计拒绝。
  - 无需修改 `.fmt` 二进制格式，且普通 `xelatex.fmt` 仅做一次 `link(contrib_head) <> null` 判空；彻底取代第 7 阶段针对 `xcolor` 的手写 `RESTORE_COLOR` 补丁。

### 1.2 通用审计模式（`"audit": true`）、PGF 种子重设与良性警告重放

- 在 [bangtex_preamble.py](../../tools/bangtex_preamble.py) 中保持原有严格声明模式与第 7 阶段 `PROFILES` 100% 向后兼容的同时，新增 `"audit": true` 配置模式：
  - 允许项目把完整的 `\begin{document}` 前导言区（含任意宏类、宏包与本地 `\input{thusetup.tex}` / 本地 `.cls`）拆分至带守卫的独立导言文件。
  - **PGF 默认随机种子跨日期精确重设**：若导言区加载了 PGF 且 `\pgfmath@rnd@z` 仍等于转储时的默认 `\time * \year`（0 归 1），在一次性 `\everyjob` 中精确重算运行时的 `\time * \year`；若用户显式调用 `\pgfmathsetseed{...}` 则原样保留显式种子。
  - **良性警告保真重放**：在 `-ini` 导言区加载期间临时包装 LaTeX2e 的 `\GenericWarning` 与 `expl3` 的 `\__msg_info_aux:NNnnnnnn`（转储前恢复原定义并清理全部临时宏），捕获如 `Package fontspec Warning`、`LaTeX Font Warning`、`Package inputenc Warning`、`Package xeCJK Warning` 等良性警告并在加载时通过 `\everyjob` 重放到终端和 `.log`；若出现致命错误（`! `、`file:line:`、`Missing character:`、`BT:`）或绕过标准通道的未捕获警告则直接拒绝缓存。
  - **完整依赖自动追踪**：所有被读取的本地 `.tex`/`.cls`/`.sty`/`.cfg`/`.def` 及静态只读 `.pdf` 图标资源（排除 `<job>.pdf` 及全部辅助文件扩展名）均自动记入 `record["inputs"]` 全字节 SHA-256，并在联合 `--zygote` 时自动纳入 `inotify` 监控（同步修复了 [bangtex_zygote.py](../../tools/bangtex_zygote.py) 中同槽位发布新 `.fmt` 产生的旧 `inotify` 事件误杀新生 worker 的竞态，以及 `pkey` 纳入 `TEXINPUTS`）。

### 1.3 原生 C 导言区校验器与 v3 拆分槽位缓存

- 新增零第三方依赖（仅链接 `-lfontconfig -pthread`）的独立原生工具 [bangtex-preamble-check.c](../../tools/bangtex-preamble-check.c)，由 [build.sh](../../build.sh) 自动编译裁剪至 `build/bangtex-preamble-check`（39 KiB）：
  - 内置标准 FIPS 180-4 SHA-256，x86-64 下通过 `<cpuid.h>` 运行时动态分派硬件 **SHA-NI** 指令集（单核实测 `1,059 MiB/s`），无 SHA-NI 平台自动回退至便携 C 实现。
  - 直接调用 `libfontconfig`（`FcInitLoadConfigAndFonts` + `FcConfigFileInfoIter` + `FcFontList` / `FcPatternFormat`）和原生 `opendir`/`lstat`/`readlink` 递归目录摘要，与 Python `font_state`、`directory_state` 及 `hashlib.sha256` 逐比特一致（包括含内嵌换行符的字体元数据和 UTF-8 路径 JSON 转义）。
  - 升级缓存元数据至 **v3 拆分槽位**：命中时先按轻量键定位 `current.json`，再把引擎、基础格式、导言快照、全部记录输入、缺失路径、搜索目录和 Fontconfig 状态一次性交给 `bangtex-preamble-check verify-cache`，由主线程执行 `libfontconfig` 查询的同时，工作线程并发执行硬件 SHA-NI 全字节校验与目录遍历（单核串行、多核最多 3 个哈希工作线程；无原生二进制或设 `BANGTEX_PREAMBLE_CHECK=0` 时透明回退至纯 Python 校验，共享同一 v3 槽位）。

## 2. 验证与全门禁

- **Clang 18 ASan + UBSan**：`tools/bangtex-preamble-check.c` 以 `-Wall -Wextra -Werror -fsanitize=address,undefined` 编译并运行全部 4 个子命令（`font-state`、`hash-files`、`dir-state`、`verify-cache`），零警告零报错。
- **Web2C / Kpathsea 原生测试**：新增 [xetex-preamble-audit.test](../../source/texk/web2c/xetexdir/xetex-preamble-audit.test)（测试 JSONL 审计与 `\dump` 跨轮 `contrib_head` `\special` 保留）。
  - `make -C build/bangtex-obj/texk/kpathsea check`：**6/6 PASS**
  - `make -C build/bangtex-obj/texk/web2c check-bangtex`：**8/8 PASS**
  - `make -C build/bangtex-obj/texk/web2c check`：**全部通过**
- **Python 回归测试**：新增 [test_phase11.py](../../benchmarks/test_phase11.py)（10 项，覆盖 SHA-NI 边界、Fontconfig/目录状态逐比特一致、篡改/符号链接/同时间戳修改/缺文件出现/遮蔽检测、11 种负向审计拦截、跨日期 PGF 种子重设与显式种子保留、LaTeX2e + `expl3` 警告重放、本地 `\input` 修改触发 Zygote `inotify` 失效及 4 项真实多轮文档逐字节 PDF 一致性）。
  - GCC 版 `build/bangtex` 全量 `unittest discover -s benchmarks`：**166/166 OK**（13 skipped，0 failed）。
  - 同步基于最新源码树重建并切换 `Clang 18 + ThinLTO + IR PGO + LLVM BOLT` 通用 `x86-64` 发布版 `build/bangtex-pgo/bangtex`（SHA-256 `381c8a04d4cd5b1b26e17af9f77f68a7cf08e019c2c864350a8dbea20b4f44c7`，`build/bangtex` 为 `8d2b38cc...`，`build/bangtex-preamble-check` 为 `eb1e59a2...`）：
    - `test_phase11.py` + `test_zygote.py`：**21/21 OK**
    - `full 77`（482 页含 `--check-convergence`）：**77/77 MATCH**

## 3. 配对实测结果

测试脚本：[phase11_preamble.py](phase11_preamble.py)，原始数据：[phase11-preamble.json](phase11-preamble.json)。所有评测基于切换后的 `build/bangtex-pgo/bangtex` 与 `build/formats/xelatex.fmt`，1 次预热 + 6 对轮换测量，**全部 7 个真实项目在 Cold / 审计导言区 CLI / 审计导言区 + Zygote 三种模式下最终 PDF SHA-256 100% 逐字节一致**。

### 3.1 原生 C 校验器 vs 纯 Python 校验器（冷 CLI 缓存命中全字节准备耗时）

每次命中均对引擎（24.48 MiB）、基础格式（10.67 MiB）、导言快照（38.8–40.2 MiB）、103–181 个输入文件、目录树和 93 个 Fontconfig 配置 + 3,684 条字体清单做**零省略全字节校验**：

| 项目 | 快照 / 输入数 | 4 核工作站 Python | 4 核工作站原生 C | 4 核加速（节省） | 2 核固定 (`taskset -c 6,7`) Python → 原生 C |
| --- | ---: | ---: | ---: | ---: | ---: |
| `thu-dissertation` | 39.7 MiB / 143 | 116.7 ms | **45.2 ms** | **2.58×** (−71.6 ms) | 179.2 ms → **105.4 ms** (**1.70×**, −73.8 ms) |
| `exam-table` | 38.8 MiB / 103 | 112.1 ms | **45.5 ms** | **2.46×** (−66.6 ms) | 139.6 ms → **81.0 ms** (**1.72×**, −58.5 ms) |
| `XJTU-thesis-2025` | 40.2 MiB / 181 | 111.6 ms | **45.7 ms** | **2.44×** (−66.0 ms) | 156.9 ms → **100.4 ms** (**1.56×**, −56.5 ms) |

说明：4 核环境下 3 个 SHA-NI 工作线程将约 90 MiB 全量哈希完全隐藏在约 40 ms 的 `libfontconfig` 查询背后，使整次冷 CLI 严格全字节校验稳定在 **45–46 ms**。

### 3.2 7 个新解锁真实项目端到端提速（`taskset -c 6,7`，中位数）

包含从零完整多轮编译（含 `bibtex`/`biber`）以及收敛后的单轮正文编辑预览（`body1`，生成完整 PDF）：

| 项目（已解锁完整导言区） | 页数 / 轮数 | 首次建快照 | 完整多轮 Cold | 完整多轮 审计 CLI | 完整多轮 审计 + Zygote | 单轮正文 Cold | 单轮正文 审计 CLI | 单轮正文 审计 + Zygote | PDF 逐字节一致 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `exam-table` (`scrartcl+exsheets`) | 1p / 3p | 2.18 s | 4.16 s | 1.83 s (**2.27×**) | **0.86 s (4.82×)** | 1.81 s | 1.04 s (**1.74×**) | **0.61 s (2.97×)** | ✅ |
| `bilingual-thesis` (`ctexbook+hyperref`) | 8p / 3p | 1.48 s | 3.20 s | 1.83 s (**1.74×**) | **0.85 s (3.75×)** | 1.39 s | 1.04 s (**1.34×**) | **0.72 s (1.94×)** | ✅ |
| `thu-dissertation` (`thuthesis+thusetup`) | 34p / 4p | 2.13 s | 10.36 s | 5.68 s (**1.83×**) | **3.74 s (2.77×)** | 2.68 s | 1.52 s (**1.76×**) | **1.08 s (2.47×)** | ✅ |
| `section-bibliographies` (`biblatex+biber`) | 3p / 3p | 1.54 s | 4.62 s | 2.87 s (**1.61×**) | **2.07 s (2.24×)** | 1.27 s | 0.73 s (**1.75×**) | **0.44 s (2.91×)** | ✅ |
| `XJTU-thesis-2025` (真实 49 页学位论文) | 49p / 3p | 3.12 s | 10.19 s | 5.85 s (**1.74×**) | **5.17 s (1.97×)** | 3.23 s | 1.83 s (**1.77×**) | **1.54 s (2.10×)** | ✅ |
| `beamer-conference` (`beamer+tikz`) | 31p / 3p | 1.65 s | 12.49 s | 10.84 s (**1.15×**) | **9.48 s (1.32×)** | 3.69 s | 3.26 s (**1.13×**) | **2.94 s (1.25×)** | ✅ |
| `chess-lecture` (`beamer+chessboard`) | 34p / 2p | 1.55 s | 13.38 s | 12.42 s (**1.08×**) | **11.85 s (1.13×)** | 8.01 s | 7.49 s (**1.07×**) | **7.01 s (1.14×)** | ✅ |

- 相比第 7 阶段只能缓存 2 个手审最小类前缀（且不得不把 `thusetup.tex`、`exsheets.sty`、`beamer`/`tikz`/`biblatex`/`ctexbook` 留在导言区外），本阶段一次解锁了 **全部 7 个代表性真实项目（含 49 页 `XJTU-thesis-2025`）的完整导言区**。
- 联合第 10 阶段 `--zygote` 后，`exam-table` 完整 3 轮提速 **4.82×**（4.16 s → 0.86 s），`bilingual-thesis` 提速 **3.75×**（3.20 s → 0.85 s），`thu-dissertation` 完整 4 轮提速 **2.77×**（10.36 s → 3.74 s，单轮正文编辑压至 **1.08 s**），49 页真实学位论文 `XJTU-thesis-2025` 完整 3 轮（含 `biber`）从 **10.19 s 压至 5.17 s（1.97×）**、单轮正文编辑从 **3.23 s 压至 1.54 s（2.10×）**。

## 4. 复跑命令

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
./build.sh --make --parallel
make -C build/bangtex-obj/texk/kpathsea check
make -C build/bangtex-obj/texk/web2c check-bangtex
XETEX_TEST_ENGINE="$PWD/build/bangtex-pgo/bangtex" \
BANGTEX_TEST_ENGINE="$PWD/build/bangtex-pgo/bangtex" \
XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt" \
  python3 -m unittest benchmarks/test_phase11.py benchmarks/test_zygote.py -v
taskset -c 6,7 python3 benchmarks/profiling/phase11_preamble.py \
  --engine build/bangtex-pgo/bangtex \
  --format build/formats/xelatex.fmt \
  --warmup 1 --pairs 6 \
  --out benchmarks/profiling/phase11-preamble.json
```
