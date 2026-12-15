# 第 10 阶段：格式/导言区边界常驻 Zygote（`fork()` CoW）守护进程

## 1. 目标与架构

第 9 阶段将编译工具链（`Clang 18 + ThinLTO + IR PGO + LLVM BOLT`）和 `zlib-ng 2.3.3` 推到当前单进程冷启动优化的较高水位后，每次冷调用 `bangtex` 仍需重复支付约 200–300 ms 的固定启动成本（Kpathsea `ls-R`、80 MB `eqtb` RLE 解码/缺页/字节序转换、`FcInit`/`FcFontList`、导言区原生字体重建，以及 `--preamble-cache` 每次运行的 `fc-list` 校验）。

第 10 阶段在 Linux 上引入**按需启用的单线程常驻 Zygote `fork()` CoW 架构**（默认冷调用 100% 保持原路径）：

1. **引擎内精确截断点**（保留上游 `xetex.web` 原文，全部变更通过 `source/texk/web2c/xetexdir/xetex.ch` 与 C/C++ 实现）：
   - 在 `main_body` 的 `w_close(fmt_file); eqtb := zeqtb;` 之后停驻——此时 `BANGTEX_FMT_PREFETCH` 后台线程已回收（严格单线程），格式文件已关闭，FreeType Unix `ftsystem.c` 以 `mmap(PROT_READ | MAP_PRIVATE)` 映射字体后立即关闭 FD（无共享文件偏移竞争），且尚未打开任何 `.tex`/`.log`/`.aux`/`.xdv`/`.fls`/`.synctex` 或 `xdvipdfmx` 管道。
   - 停驻前预热 `bangtex_prewarm_font_manager()`（`FcInit` + `FT_Init_FreeType` + `FcFontList` + ICU 转换器），同时消除基础 `xelatex.fmt` 与导言区 `.fmt` 的 Fontconfig 冷启动开销。
   - `fork()` 子进程在 `XeTeXFontMgr_FC.cpp` 的 `atexit` 回调中跳过对 CoW 共享 `FcFontSet` 的冗余销毁（避免每轮 300+ 次 `munmap` 与 CoW 页脏化，实测单轮直接再省 ~13.7 ms 并将子进程 `Private_Dirty` 压至 3.9 MiB）。
2. **私有 `0600` Unix 域套接字协议（`AF_UNIX` + `SCM_RIGHTS`）**（`source/texk/web2c/xetexdir/bangtex-zygote.c`/`.h`）：
   - 原子绑定（`<sock>.<pid>.tmp` + `chmod 0600` + `listen` + `rename`），退出前校验 `(st_dev, st_ino)` 防止误删新代套接字。
   - `poll()` + `SIGCHLD` self-pipe 异步回收，支持并发作业（默认上限 16），`setpgid(0, 0)` 使客户端提前断开时可整组取消 worker 及下游 `xdvipdfmx`。
   - 两阶段子进程接管（`bangtex_zygote_child_validate` + `bangtex_zygote_child_commit`）：在写入客户端 stdio 之前校验不可变环境快照、`-progname`、`-fmt`（含 `stat(dev, ino, size, mtime)` 防陈旧 `.fmt`）、`%&format` 首行及互斥参数；任一不匹配通过 `reject_pipe` 返回 `RESP_REJECT`，客户端无感回退冷启动（传 `-zygote-require` 或 `BANGTEX_ZYGOTE_REQUIRE=1` 则显式报错）。
   - 子进程接管后完整重置：Kpathsea 目录缓存 / failed-TFM 缓存 / `format_info`（保留 `cnf_hash` 和 `ls-R`）、全部 CLI 参数、`SOURCE_DATE_EPOCH` / `FORCE_SOURCE_DATE` / `TZ`（`tzset()`）、`\elapsedtime` 与 `\randomseed` 时钟起点、`shell_escape`、终端 banner 及 `-recorder` 预读输入（`texmf.cnf`、`.fmt` 等）回放。
   - 内置轻量原生 C 客户端（`-zygote-socket=PATH` 或 `BANGTEX_ZYGOTE_SOCKET`），在 `main()` 进入 `maininit()` 之前直接转发，零 Kpathsea / Python 启动开销。
3. **纯标准库 Linux `inotify` 守护进程与多轮工具集成**（`tools/bangtex_zygote.py`、`tools/bangtex-zygote`、`tools/bangtex-multipass`）：
   - 通过 `ctypes` 直接调用 `libc` 的 `inotify_init1`/`inotify_add_watch`（零第三方依赖），监控 `.fmt`、`texmf.cnf`、`ls-R`、Fontconfig 配置与缓存目录，以及静态导言区配置/输入文件/搜索根目录（按文件名和辅助后缀过滤，正文编译生成的 `.aux`/`.log`/`.xdv`/`.pdf` 不触发误失效）。
   - `tools/bangtex-multipass --zygote DIR` 可与 `--preamble-cache` / `--preamble-config` 联合使用：命中时仅需 O(1) 检查主文档首行 `\input{...}`，无需每轮启动 `fc-list` 子进程或重算依赖哈希；一旦编辑 `preamble.tex`、新增遮蔽 `.sty` 或更新字体缓存，立即通过 `inotify` 失效重建。

---

## 2. 实测数据（`taskset -c 6,7`，空闲主机，1 预热 + 6 对）

被测引擎为基于第 10 阶段源码树重新构建并发布的 `build/bangtex-pgo/bangtex`（`Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT + 内置 zlib-ng 2.3.3`，SHA-256 `8aacbb5e4600cb762576522036915bf818e10cbd9b02425ef05358d77b2b196b`），完整原始数据见 [phase10-zygote-pgo-bolt.json](phase10-zygote-pgo-bolt.json) 与 [phase10-xjtu.json](phase10-xjtu.json)。

### 2.1 微基准与写时复制（CoW）内存共享

| 指标 | 冷启动 `bangtex` | Zygote C 客户端 | Zygote Python 直连 | 加速比 |
| --- | ---: | ---: | ---: | ---: |
| 最小空作业（`\csname @@end\endcsname`） | 245.0 ms | 13.85 ms | **11.99 ms** | **17.69× / 20.43×** |
| 4 路并发 `startup-page`（`-no-pdf`） | 607.9 ms | — | **58.5 ms** | **10.39×** |
| Zygote 父进程 RSS | — | — | 214.6 MiB (`219,704 KiB`) | 跨全部 worker 共享 |
| 子进程实时 `Private_Dirty` / `Rss` | — | — | **3.9 MiB** / 202.3 MiB | **98.1% CoW 共享** |

### 2.2 基础 `xelatex.fmt` 端到端配对评测（全 8 项均通过 PDF 像素/文本/链接 Oracle 校验）

多轮文档采用与 `bangtex-multipass` 一致的“中间轮 `-no-pdf`、末轮出 PDF”策略。

| 项目 | 轮次 | 冷启动中位数 (ms) | Zygote C 客户端 (ms) | Zygote Py 直连 (ms) | 最优加速比 | 绝对省时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `startup-page` | 1p | 570.0 | **254.6** | 259.3 | **2.24×** | −315.4 ms (−55.3%) |
| `ieee-paper` | 2p | 1015.1 | **363.6** | 388.9 | **2.79×** | −651.5 ms (−64.2%) |
| `indexed-handbook` | 4p | 2757.2 | 1532.6 | **1497.9** | **1.84×** | −1259.3 ms (−45.7%) |
| `image-atlas` | 1p | 953.9 | 581.6 | **575.5** | **1.66×** | −378.4 ms (−39.7%) |
| `ams-guide` | 3p | 2024.7 | **1250.7** | 1252.8 | **1.62×** | −774.0 ms (−38.2%) |
| `polyglot-math` | 2p | 1682.4 | **1150.4** | 1152.2 | **1.46×** | −532.0 ms (−31.6%) |
| `exam-table` | 3p | 3500.3 | 2654.8 | **2641.2** | **1.33×** | −859.1 ms (−24.5%) |
| `thu-dissertation` | 4p | 7602.7 | 6463.5 | **6404.5** | **1.19×** | −1198.2 ms (−15.8%) |

每轮稳定节省约 **280–325 ms** 固定启动与字体初始化开销。

### 2.3 预编译静态导言区 + `inotify` Zygote（`bangtex-multipass --zygote --preamble-cache`，PDF 逐字节一致）

| 项目 | 轮次 | 冷启动完整构建 (ms) | 第 8 阶段冷导言区缓存 (ms) | **第 10 阶段 Zygote 导言区 (ms)** | 相对完整冷启动 | 相对冷导言区缓存 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `preamble-example` | 2p | 1738.1 | 977.3 (1.78×) | **412.1** | **4.22×** (−76.3%) | **2.37×** (−57.8%) |
| `scrartcl` | 3p | 3394.9 | 1923.5 (1.76×) | **1174.7** | **2.89×** (−65.4%) | **1.64×** (−38.9%) |
| `thu-master-fandol` | 3p | 3878.8 | 2552.9 (1.52×) | **1803.8** | **2.15×** (−53.5%) | **1.42×** (−29.3%) |

### 2.4 真实 49 页西交硕士论文单轮增量编辑（`XJTU-thesis-2025`，基础 `xelatex.fmt`，PDF 624,715 B 逐字节一致）

| 场景（收敛后单轮完整编译） | 冷启动 `bangtex-pgo` | Zygote `bangtex-pgo` | 加速比 / 省时 |
| --- | ---: | ---: | ---: |
| 默认压缩 `-z 9` | 3.228 s | **2.956 s** | **1.092×** (−272.0 ms) |
| 预览压缩 `-z 1` | 3.220 s | **2.991 s** | **1.076×** (−228.1 ms) |

---

## 3. 正确性与安全门禁记录

| 验证项 | 覆盖范围 | 结果 |
| --- | --- | --- |
| Clang 18 ASan + UBSan 协议与生命周期探针 | 畸形/截断报文、拒收管线、C 客户端透传与回退、优雅关闭（`-Wall -Wextra -Werror` 零告警） | **PASS** |
| 新增 [test_zygote.py](../test_zygote.py) | `stdout`/`stderr`/`.log`/`.xdv`/`.pdf`/`.fls`/`.synctex.gz` 逐字节一致、日期/时区/`\elapsedtime`/`\randomseed`/`TEXINPUTS`/`miss-then-create` 隔离、致命错误恢复、陈旧 `.fmt`/不匹配参数/`%&fmt`/不可变环境变量拒收与冷回退、8 路并发（含导言区原生字体）、客户端断连整组取消、`inotify` 失效与 `bangtex-multipass --zygote --preamble-cache` | **11/11 OK**（GCC 与 BOLT 版均通过） |
| 全量 Python 单元测试（`unittest discover -s benchmarks`） | 含 `test_zygote.py` 共 156 项 | **156/156 OK**（0 失败） |
| Kpathsea & Web2C 原生检查 | `kpathsea check` (6/6)、`check-bangtex` (7/7)、`web2c check`（含 `tex`/`pdftex`/`mf`/`mpost`/`bibtex`/`omfonts`/`otps`） | **全部 PASS**（0 失败） |
| 全量 `full 77` 回归（482 页，`--check-convergence`） | 通过单个常驻 Zygote + `BANGTEX_ZYGOTE_REQUIRE=1`（含 `edit-*`、`recover-*`、`miss-then-create`、`path-collisions`），比对 `local-baseline-full.json` | **77/77 MATCH** |
| `stress 4×2`（种子 `20261213`） | 通过单个常驻 Zygote + `BANGTEX_ZYGOTE_REQUIRE=1` | **PASS** |
| 33 项 / 53 轮 split 模式 XDV SHA-256 逐字节比对 | 冷启动 `build/bangtex` vs Zygote `BANGTEX_ZYGOTE_REQUIRE=1` | **53/53 逐字节一致（0 差异）** |

## 4. 复跑命令

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c

# 单元测试与原生回归
make -C build/bangtex-obj/texk/web2c check-bangtex
BANGTEX_TEST_ENGINE="$PWD/build/bangtex-pgo/bangtex" \
  XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt" \
  python3 -B -m unittest -v benchmarks/test_zygote.py

# 第 10 阶段配对基准
taskset -c 6,7 python3 -B benchmarks/profiling/phase10_zygote.py \
  --engine "$PWD/build/bangtex-pgo/bangtex" \
  --format "$PWD/build/formats/xelatex.fmt" \
  --baseline "$PWD/build/phase9-work/local-baseline-full.json" \
  --warmups 1 --pairs 6 \
  --output "$PWD/benchmarks/profiling/phase10-zygote-pgo-bolt.json"
```
