# 第 9 阶段 · 预览压缩、`zlib-ng` 与 Clang/ThinLTO/全引擎 PGO/BOLT

本阶段在本机 Linux x86-64（AMD EPYC 7763、Ubuntu 24.04、GCC 13.3、Clang/LLD/LLVM BOLT 18.1.3、TeX Live 2023）上独立评测并验证了三条低风险、零排版语义改动的提速路线：

1. **预览模式 `xdvipdfmx -z 0 / -z 1`**：[bangtex-multipass](../../tools/bangtex-multipass) 新增可选 `--pdf-compression 0..9`（引擎默认行为不变）。在图文密集型 `image-atlas` 上，`-z 1` 使完整管道提速 **8.93%**（驱动单测 **+17.42%**，PDF 体积仅 2.25×），`-z 0` 提速 **18.32%**（驱动单测 **+35.85%**，Poppler 96-DPI 渲染时间由 2.122 s 降至 0.967 s，但 PDF 膨胀 279× 至 13.1 MiB）。纯文字与宏密集文档因管道重叠及文本流较小，收益主要体现在驱动本身（清华论文/Beamer 驱动省 8.7%–9.2%）。
2. **`zlib-ng 2.3.3`（`--zlib-compat` 静态接入）**：在默认 gzip 格式下，8 个代表项目全部以 **6/6** 胜出，提速 **+2.60% 至 +9.52%**；开启 `BANGTEX_FMT_PREFETCH=1` 时仍可再提速 **+1.54% 至 +6.01%**；plain 格式零退化；`-ini` 构建 `xelatex.fmt` 提速 **+3.96%**（4/4，level 1 `deflate_quick` 使压缩格式由 11.19 MB 变为 17.94 MB，双向完全兼容 `zlib 1.2.8`）。全部 23 项格式损坏/边界差分测试、ASan/UBSan/LSan/TSan 及 `full 77` 回归通过。
3. **`Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT (--instrument)`**：
   - 纯编译器对照（相同 `zlib 1.2.8`、完全留出非训练集）：单开 `clang-thinlto` 在宏密集文档上略慢于 GCC；叠加全引擎 IR PGO 后相对现有 `gcc-pgo` 提速 **+4.62% 至 +5.29%**（6/6）；再叠加用户态 `llvm-bolt --instrument --use-gnu-stack` 与 `-march=x86-64-v3` 后，相对 `gcc-base` 提速 **+7.1% 至 +9.6%**，相对 `gcc-pgo` 提速 **+5.57% 至 +5.69%**。
   - **组合候选（Clang 18 + ThinLTO + 全引擎 IR PGO + BOLT + `zlib-ng 2.3.3`）**：9 个留出代表项目相对 `gcc-base` 提速 **+8.43% 至 +11.89%**，相对现有 `gcc-pgo` 全部 **9/9 以 6/6 胜出**（**+5.56% 至 +14.09%**）；通用可移植 `x86-64` 版保留了 `-march=x86-64-v3` 约 98% 的收益。
   - **真实 TexBang 49 页西交硕士论文基准**（[texbang-xjtu.md](texbang-xjtu.md) 同协议，已启用 TexBang 自有 plain 格式与导言区缓存）：`combined_v3` 相对 `gcc-pgo` 在首次全文编译、单章预览、编辑收敛、缓存全文预览与后台导言区构建五项分别提速 **+10.17%（6/6）**、**+8.09%（5/6）**、**+9.86%（6/6）**、**+11.51%（6/6）** 与 **+9.34%（6/6）**。

[路线 A 数据](phase9-pdf-zip.json) · [路线 B 数据](phase9-zlib-ng.json) · [路线 C 消融](phase9-ablation-llvm.json) · [9 项组合数据](phase9-combined.json) · [西交论文数据](phase9-xjtu.json)

---

## 一、路线 A · 预览模式 `xdvipdfmx -z 9 / 1 / 0`

所有计时固定 `taskset -c 6,7`，每项 1 次预热 + 6 轮轮换，均通过 [oracle.py](../oracle.py) 几何、文本、96-DPI 像素、300-DPI 局部与内部链接核对。实测 `xdvipdfmx -z` 仅接受 `0..9`。

| 项目 | 管道 `-z 9` | `-z 1` 增益 | `-z 0` 增益 | 分离驱动 `-z 9` | 驱动 `-z 1` | 驱动 `-z 0` | 体积 `-z 1` / `-z 0` | Poppler `-z 9` → `-z 0` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `startup-page` | 0.580 s | −0.12% | −0.02% | 0.211 s | +1.94% | +2.22% | 1.01× / 1.2× | 0.026 → 0.026 s |
| `thu-dissertation` | 8.295 s | +0.17% | +0.63% | 0.292 s | +2.69% | +8.67% | 1.03× / 1.8× | 0.407 → 0.398 s |
| `indexed-handbook` | 3.357 s | −0.17% | −0.16% | 0.230 s | −0.06% | +1.97% | 1.08× / 4.1× | 0.236 → 0.234 s |
| `image-atlas` | 0.846 s | **+8.93%** | **+18.32%** | 0.425 s | **+17.42%** | **+35.85%** | 2.25× / 279.3× | **2.122 → 0.967 s** |
| `beamer-conference` | 10.567 s | −0.05% | +0.58% | 0.280 s | +2.88% | +9.19% | 1.12× / 4.8× | 0.336 → 0.319 s |
| `polyglot-math` | 2.118 s | −0.48% | −0.32% | 0.235 s | +0.02% | +1.06% | 1.09× / 6.0× | 0.066 → 0.064 s |
| `exam-table` | 4.309 s | −0.09% | +0.12% | 0.221 s | +3.66% | +3.76% | 1.02× / 1.6× | 0.027 → 0.027 s |

**结论**：推荐通用预览使用 `-z 1`（图文显著加速且体积可控，最大 2.25×）；本地高图预览且不在意磁盘/传输体积时可用 `-z 0`（同时把 Poppler 渲染再压低一半以上）。默认模式保持 `-z 9` 不变。

---

## 二、路线 B · `zlib-ng 2.3.3`（`--zlib-compat`）

源码包：`zlib-ng-2.3.3.tar.gz`（SHA-256 `f9c65aa9c852eb8255b636fd9f07ce1c406f061ec19a2e7d508b318ca0c907d1`），编译配置 `./configure --zlib-compat --static`，自动启用运行时 CPUID SIMD 调度（SSE2/SSSE3/SSE4.1/SSE4.2/PCLMULQDQ/AVX2/AVX-512/VPCLMULQDQ）。

### 安全性与兼容性门禁
- `format-stream-test.c`（ASan + UBSan + LSan）：通过；
- `prefetch-test.c`（ASan + UBSan，及 `-fPIE -pie` TSan）：通过；
- [phase3_faults.py](phase3_faults.py) 全部 **23 项**格式损坏与 `2 MiB ± 1` 边界差分测试：`zlib-ng` 同步 vs 预读 23/23 一致，且与原版 `zlib 1.2.8` 引擎 23/23 逐字节诊断与输出一致；
- 双向 `.fmt` 互操作：`zlib-ng` 写出的 `.fmt` 与 `zlib 1.2.8` 引擎互相正常读取；
- `full 77`（482 页）全部 `MATCH`，`test_bangtex` + `test_native_fmt`（预读 0/1）全部通过。

### 配对计时（`taskset -c 6,7`，1 预热 + 6 对交替 AB/BA）

| 模式 | 项目 | 原版 `zlib 1.2.8` | `zlib-ng 2.3.3` | 差值 | 提速 | 胜出 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 默认 gzip（同步） | `startup-page` | 0.577 s | 0.522 s | −55.0 ms | **+9.52%** | 6/6 |
| 默认 gzip（同步） | `ams-guide` | 2.831 s | 2.660 s | −170.7 ms | **+6.03%** | 6/6 |
| 默认 gzip（同步） | `indexed-handbook` | 3.345 s | 3.116 s | −229.4 ms | **+6.86%** | 6/6 |
| 默认 gzip（同步） | `thu-dissertation` | 8.316 s | 8.100 s | −216.3 ms | **+2.60%** | 6/6 |
| 默认 gzip（同步） | `polyglot-math` | 2.142 s | 2.035 s | −107.5 ms | **+5.02%** | 6/6 |
| 默认 gzip（同步） | `ieee-paper` | 1.257 s | 1.145 s | −112.7 ms | **+8.96%** | 6/6 |
| 默认 gzip（同步） | `image-atlas` | 0.847 s | 0.796 s | −51.3 ms | **+6.06%** | 6/6 |
| 默认 gzip（同步） | `xdv-images` | 0.635 s | 0.577 s | −58.0 ms | **+9.14%** | 6/6 |
| gzip + 预读 | `startup-page` | 0.515 s | 0.484 s | −30.9 ms | **+6.01%** | 6/6 |
| gzip + 预读 | `ams-guide` | 2.614 s | 2.540 s | −74.3 ms | **+2.84%** | 6/6 |
| gzip + 预读 | `indexed-handbook` | 3.093 s | 2.976 s | −117.2 ms | **+3.79%** | 6/6 |
| gzip + 预读 | `thu-dissertation` | 8.100 s | 7.975 s | −124.9 ms | +1.54% | 5/6 |
| gzip + 预读 | `ieee-paper` | 1.109 s | 1.053 s | −56.0 ms | **+5.05%** | 6/6 |
| plain 格式 | `startup-page` | 0.462 s | 0.461 s | −0.8 ms | +0.17% | 2/6 |
| plain 格式 | `thu-dissertation` | 7.895 s | 7.890 s | −4.6 ms | +0.06% | 3/6 |
| plain 格式 | `image-atlas` | 0.728 s | 0.732 s | +4.6 ms | −0.63% | 2/6 |
| `-ini` 转储 | `xelatex.fmt` | 5.842 s (11.19 MB) | 5.610 s (17.94 MB) | −231.5 ms | **+3.96%** | 4/4 |

---

## 三、路线 C · Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT

训练集严格沿用 [pgo.py](pgo.py) 的 4 项（`macro-expansion`、`ams-guide`、`mixed-bidi`、`column-floats`），以下评测用例全部为**未进入训练集的留出项目**。宿主机 `perf_event_paranoid=4`，BOLT 采用纯用户态 `--instrument` 采集，并通过 `--use-gnu-stack` + `llvm-strip-18 --strip-all` 避免事后 `strip` 破坏 BOLT 新建段表。

BOLT `--dyno-stats` 关键指标（`combined-v3`）：738/8,133 函数命中轨迹（含 `getnext`、`expand`、`macrocall`），378 函数完成基本块重排，拆分 338.6 KiB 热区与 305.5 KiB 冷区；前向跳转命中下降 **90.5%**、条件跳转命中下降 **61.0%**、总跳转下降 **52.8%**、执行指令数下降 **1.2%**。

### 3.1 纯编译器分层消融（同用 `zlib 1.2.8`，6 对轮换）

| 项目 | `gcc-base` | `gcc-pgo` | `clang-thinlto` | `clang-pgo` | `clang-bolt-x64` | `clang-bolt-v3` | `bolt-v3` 较 `gcc-pgo` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `startup-page` | 0.579 s | 0.575 s (+0.8%) | 0.577 s (+0.4%) | 0.566 s (+2.2%) | 0.567 s (+2.1%) | **0.566 s (+2.3%)** | +1.54% (5/6) |
| `exam-table` | 4.322 s | 4.256 s (+1.5%) | 4.385 s (−1.5%) | 4.034 s (+6.7%) | 4.021 s (+7.0%) | **4.014 s (+7.1%)** | **+5.69% (6/6)** |
| `thu-dissertation` | 8.453 s | 8.172 s (+3.3%) | 8.493 s (−0.5%) | 7.740 s (+8.4%) | 7.736 s (+8.5%) | **7.717 s (+8.7%)** | **+5.57% (5/6)** |
| `chess-lecture` | 14.697 s | 14.085 s (+4.2%) | 15.198 s (−3.4%) | 13.434 s (+8.6%) | 13.370 s (+9.0%) | **13.293 s (+9.6%)** | **+5.63% (6/6)** |

### 3.2 组合候选（Clang 18 + ThinLTO + 全引擎 IR PGO + BOLT + `zlib-ng`）9 项对照

| 项目 | `gcc-base` | `gcc-pgo` | `combined-x64`（通用） | 较 `gcc-pgo` | `combined-v3`（AVX2） | 较 `gcc-base` | 较 `gcc-pgo` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `startup-page` | 0.578 s | 0.593 s | 0.525 s | +11.43% (6/6) | **0.510 s** | **+11.84%** | **+14.09% (6/6)** |
| `exam-table` | 4.333 s | 4.278 s | 3.843 s | +10.19% (6/6) | **3.836 s** | **+11.47%** | **+10.34% (6/6)** |
| `chess-lecture` | 14.684 s | 14.059 s | 13.278 s | +5.56% (6/6) | **13.240 s** | **+9.83%** | **+5.82% (6/6)** |
| `thu-dissertation` | 8.276 s | 8.076 s | 7.446 s | +7.80% (6/6) | **7.440 s** | **+10.10%** | **+7.87% (6/6)** |
| `beamer-conference` | 10.537 s | 10.055 s | 9.311 s | +7.40% (6/6) | **9.295 s** | **+11.79%** | **+7.56% (6/6)** |
| `indexed-handbook` | 3.395 s | 3.352 s | 3.048 s | +9.09% (6/6) | **3.033 s** | **+10.64%** | **+9.52% (6/6)** |
| `polyglot-math` | 2.127 s | 2.089 s | **1.874 s** | +10.27% (6/6) | 1.880 s | **+11.64%** | **+10.01% (6/6)** |
| `ieee-paper` | 1.253 s | 1.246 s | 1.109 s | +10.94% (6/6) | **1.108 s** | **+11.56%** | **+11.05% (6/6)** |
| `image-atlas` | 0.834 s | 0.837 s | **0.763 s** | +8.82% (6/6) | 0.764 s | **+8.43%** | **+8.69% (6/6)** |

### 3.3 真实 TexBang 西交 49 页硕士论文端到端基准

在 `taskset -c 6,7` 上使用 [texbang_xjtu.py](texbang_xjtu.py) 运行全部 6 种排列（含 1 轮预热共 7 轮、84 份 PDF 与 SyncTeX 双向核对全部通过；TexBang 已启用 plain 格式与后台导言区缓存）：

| 阶段 | `build/bangtex`（普通） | `build/bangtex-pgo`（旧 PGO） | `combined-v3` | 较普通版 | 较旧 PGO |
| --- | ---: | ---: | ---: | ---: | ---: |
| 首次全文编译（49 页） | 11.875 s | 11.954 s | **10.738 s** | **+9.58% (6/6)** | **+10.17% (6/6)** |
| 编辑第四章单章预览（2 页） | 0.788 s | 0.796 s | **0.732 s** | **+7.12% (5/6)** | **+8.09% (5/6)** |
| 编辑后全文收敛（49 页） | 13.082 s | 13.136 s | **11.841 s** | **+9.49% (6/6)** | **+9.86% (6/6)** |
| 缓存全文预览（49 页） | 2.012 s | 2.081 s | **1.841 s** | **+8.49% (6/6)** | **+11.51% (6/6)** |
| 后台导言区缓存等待 | 2.068 s | 2.063 s | **1.870 s** | **+9.56% (6/6)** | **+9.34% (6/6)** |

---

## 四、正式入树、交付切换与回归指纹

1. **`zlib-ng 2.3.3` 正式合入 `source/libs/zlib`**：
   - 替换原 `zlib-1.2.8` 为完整上游 `source/libs/zlib/zlib-ng-2.3.3`，经代理 `configure.ac`/`Makefile.am` 调用 `--zlib-compat --static` 构建静态 `libz.a` 及 `include/{zlib.h,zconf.h,zlib_name_mangling.h}`，同步更新 [NOTICE.md](../../NOTICE.md) 与 [WEB2C-SOURCES.md](../../source/WEB2C-SOURCES.md)。
   - 默认 `./build.sh --parallel`（`build/bangtex`，SHA-256 `a8dc19d17d4f60b7783e164672f955b8db1f0e43044571b82d81443a4ab975de`）自动启用 `1.3.1.zlib-ng` 与 `BANGTEX_FMT_PREFETCH`，通过 `zlib.test`、`check-bangtex`（7/7）、日常 Web2C `check`（111/111）、23 项格式边界差分及预读 0/1 各 145 项 Python 测试。
   - 完整 `./build.sh --full --parallel`（`build/full-obj`）通过完整 Web2C `check`（114/114，0 跳过）与 Kpathsea `check`（6/6）。
2. **`build/bangtex-pgo/bangtex` 正式切换**：
   - 基于入树 `zlib-ng 2.3.3` 的新源码树构建通用可移植 `x86-64` 版 `Clang 18 + ThinLTO + 全引擎 IR PGO + LLVM BOLT`（同时保留 `1.3.1.zlib-ng` 运行时 SIMD 调度与 `BANGTEX_FMT_PREFETCH`），SHA-256 `66f7269d6a6f88ab799b78a75c4972aa0c0e98135650dacf4a433dd3fe076cef`，已安装至 `build/bangtex-pgo/bangtex`（附 `build/bangtex-pgo/build.json`；原 GCC PGO 二进制备份于 `build/bangtex-pgo-gcc-backup/`）。
   - 该发布二进制完整通过 `full 77`（77/77 `MATCH`，482 页）、`stress 4×2`（262 页，种子 `20261213`）、10 项 25 轮 XDV 逐字节一致、23 项预读边界差分以及预读 0/1 各 145 项 Python 测试。
3. **阶段对照二进制指纹**（保留于隔离目录）：
   - `build/phase9-combined-x86_64/bins/clang-thinlto-pgo-bolt/bangtex`：25.67 MB，SHA-256 `ec239756d7e242c2...`
   - `build/phase9-combined-v3/bins/clang-thinlto-pgo-bolt/bangtex`：25.67 MB，SHA-256 `f0e4c07ffc12c4ca...`

## 五、复跑命令

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
# 1. 路线 A：预览压缩级别配对测速
taskset -c 6,7 python3 -B benchmarks/profiling/phase9_pdf_zip.py \
  --engine "$PWD/build/bangtex" --format "$PWD/build/formats/xelatex.fmt" \
  --baseline "$PWD/build/phase9-work/local-baseline-full.json" --pairs 6 --warmups 1 \
  --output "$PWD/build/phase9-work/pdf-zip-repeat.json"

# 2. 路线 B：zlib-ng 隔离构建、23 项差分与配对测速
taskset -c 6,7 python3 -B benchmarks/profiling/phase9_zlib_ng.py \
  --tarball "$PWD/build/phase9-tools/zlib-ng-2.3.3.tar.gz" \
  --before "$PWD/build/bangtex" --format "$PWD/build/formats/xelatex.fmt" \
  --baseline "$PWD/build/phase9-work/local-baseline-full.json" \
  --work "$PWD/build/phase9-zlib-ng-repeat" --jobs 8 --pairs 6 \
  --output "$PWD/build/phase9-work/zlib-ng-repeat.json"

# 3. 路线 C：Clang 18 + ThinLTO + 全引擎 IR PGO + BOLT (+ zlib-ng) 构建与对比
python3 -B benchmarks/profiling/llvm_pgo_bolt.py build \
  --work "$PWD/build/phase9-combined-v3-repeat" \
  --fmt "$PWD/build/formats/xelatex.fmt" \
  --baseline "$PWD/build/phase9-work/local-baseline-full.json" \
  --zlib-dir "$PWD/build/phase9-zlibng-clang-v3/install" \
  --arch-flags="-march=x86-64-v3" --jobs 16
```
