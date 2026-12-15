# 在 TexBang 中用西交硕士论文验证 BangTex PGO

2026-12-14 在本机用 BangTex 工作区源码（基于 `8aa6d53e`，含未提交改动）
重建了普通版和 PGO 版。西交研究生模板使用测试时 GitHub 最新提交 `765ee0c`，
保持默认的 `master,example` 选项，独立于 PGO 训练集。新版通过 TexBang
编译得到 **49 页 PDF，全文无错误、无警告**。

与旧 PGO 相比，最稳定的收益在修改第四章后的单章预览。新版六轮都更快，
中位数缩短约 41 ms。首次全文编译中位数缩短 183 ms，编辑后全文收敛缩短
21 ms，缓存全文预览增加 2.3 ms。这三项差值均小于轮次间的波动。
单机结果不足以断言更换旧版后每种操作都会提速。

## 六轮正式测试

表中耗时为秒，取各版本的中位数。节省比例按两组中位数的差除以对照组中位数
计算，括号内为新版在同一轮耗时更短的次数。负值表示耗时增加。
[原始数据和统计结果](texbang-xjtu.json)保留全部样本、执行顺序、样本标准差和输出校验值。

| 操作 | 普通版 | 旧 PGO | 新 PGO | 较普通版节省 | 较旧 PGO 节省 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 首次全文编译，49 页 | 12.410 | 11.831 | **11.648** | 6.14%（6/6） | 1.54%（4/6） |
| 编辑第四章后预览，2 页 | 0.828 | 0.813 | **0.772** | 6.76%（5/6） | 5.01%（6/6） |
| 编辑后全文编译至引用收敛，49 页 | 13.426 | 12.723 | **12.702** | 5.40%（6/6） | 0.17%（4/6） |
| 缓存全文预览，49 页 | 2.031 | 1.979 | **1.981** | 2.45%（4/6） | −0.12%（4/6） |

首次 PDF 返回后，等待后台导言区缓存就绪的中位数分别为 2.193、2.030 和
2.016 秒。单章预览在缓存就绪后触发。首次编译计时和预览计时都不包含这段等待。
旧 PGO 为本机原有版本，包含的源码改动可能与本次构建不同。
同源码普通版和新 PGO 这一组对照更适合衡量 PGO 本身的收益。

## 正确性和交付

- 三版各编译七轮，每轮四份结果，包含预热轮在内共检查 **84 份 PDF**。
  同一阶段三版的布局、文字、像素、链接和辅助文件均一致。全文每份检测到
  164 个内部链接片段。单章预览均提示引用待更新，随后全文编译消除了这些提示。
- 独立的 TexBang API 测试导入全部 55 个文件（含 `.gitignore`），与模板原件
  逐文件相同。首次编译、缓存预览、编辑和撤销均成功，SyncTeX 正反向定位正确。
  模板自带的 `blind`、`normal`、`manual`、`plgck` 四项检查和 TexBang
  的 59 项相关测试均通过。
- 新 PGO 的完整回归 77 项（482 页）、快速检查 14 项和压力检查 4 项（各两遍）
  与第 8 阶段的本机参考一致。BangTex 的 134 项 Python 测试和普通构建目录的
  111 项 Web2C 原生检查均通过。GCC 编译生成的 C 代码时报告了 24 条变量可能
  未初始化和 1 条赋值未用警告，未报告计数缺失或不匹配。
- 已把实测文件放入 `build/bangtex-pgo/bangtex`。TexBang 安装脚本从仓库根目录
  安装到临时前缀后，引擎与实测文件逐字节一致，解压后的私有格式也一致。
  未替换系统安装，未重启服务。旧版本保留在本机
  `build/xjtu-pgo.ZxnKJHg2/original/bangtex-pgo/`。
- [构建记录](texbang-xjtu-build.json)中的 `candidate_sha256` 对应最终去符号的
  交付文件。独立重训时，GCC 在 `xetex0.c` 的两个函数中记录了不同分支计数。
  [本次使用的两份 GCC 计数文件](texbang-xjtu-profiles.zip)已归档。在原路径复用
  这些计数重新编译，去符号前后均与首轮构建逐字节相同。换输出路径复验时，
  去符号后的文件只有 ELF 的 GNU build ID 不同。

## 如何解读计时

本机为 Linux x86-64，AMD EPYC 7763，固定在逻辑 CPU 6、7。使用 GCC 13.3、
TeX Live 2023、latexmk 4.83、Biber 2.19、Poppler 24.02、Bubblewrap 0.9.0。
[构建记录](texbang-xjtu-build.json)给出普通版和 PGO 版的可执行文件、
基础格式、训练输入及参考报告的 SHA-256。

- 使用 [XJTU-thesis-2025 的 765ee0c](https://github.com/BangBangLab/XJTU-thesis-2025/tree/765ee0c7750766ea2886f329f3ef5b546eb27731)
  默认学术型硕士示例。按 Git 提交导出 54 个非隐藏文件，每次复制到空项目。
  保留 `main.tex` 中的 XeLaTeX 声明，在 TexBang 项目设置中指定 BangTex。
- [PGO 训练](pgo.md)仅覆盖两个解释器编译单元，沿用 `-O2` 以及原有的四个
  训练项目。西交论文只在训练完成后使用。通过 TexBang 1.4.2（`36127047`）的
  安装脚本分别暂存三版，每版使用同一份私有格式。旧 PGO 的二进制与本机
  系统安装版逐字节相同。系统目录中的格式文件保留原样。
- [计时脚本](texbang_xjtu.py)调用 TexBang 的 `CompileScheduler`，启用严格沙箱，
  只读挂载各临时安装目录的程序和库。TexBang 的 `shellEscape` 为 `off`，
  引擎日志显示受限的 `\write18`。核对二进制、格式和缓存命中，固定文档日期，
  保持默认字体。三版在每轮内串行运行，先各预热一次，
  再覆盖三个版本的全部六种排列。统计采用调度器报告的耗时，预热轮保留在原始
  数据中，计算中位数与样本标准差时排除。
- 首次编译从空构建目录开始，系统文件缓存可能已热。计时包含 latexmk、Biber
  及 PDF 转换。等 TexBang 自己的后台导言区缓存准备好，再编辑第四章第 5 行，
  插入 `预览验证通过。` 这句话。初次编译超过 6 秒会让首次编辑进入单章预览。
  如果先进行全文预览，调度器会改用 2 秒阈值，可能给不同版本分配不同页数。
- 单章预览返回 2 页，并提示需要重新解析引用。随后显式请求全文编译，等引用
  收敛后，再执行一次相同正文的缓存预览。四个阶段独立计时。没有把后台预热、
  HTTP 请求、浏览器显示或结果核对计入编译耗时。这条路径没有调用第 8 阶段的
  `bangtex-multipass` 校验工具。
- [离线核对脚本](texbang_xjtu_report.py)对同阶段的每份结果检查尺寸、旋转、
  文本、96 DPI 逐页像素、内部链接和辅助文件，并检索实际编辑标记。交叉检查
  编辑后的全文编译和缓存预览时，允许 `main.aux` 仅缺少一行未用的
  `\providecommand \oddpage@label [2]{}` 声明。三版同阶段的辅助文件须完全一致。
  SyncTeX 在编译现场双向核对，第四章第 5 行在全文中为第 37 页，在局部预览中为第 1 页。

## 复跑

从 BangTex 根目录运行。需要已配置的本机构建、对应的私有 XeLaTeX 格式、
安装好依赖的 TexBang Python 环境、可用的 Linux Bubblewrap，以及包含模板提交
的本地 Git 仓库。把 `TB_PY` 设为该 Python 的路径，按需调整 CPU、仓库路径和
旧版二进制路径。以下命令用新目录测试 PGO，保留现有安装。

```bash
set -eu
unset NEXTTEX_LIVE XETEX_CACHE_FAILED_TFM BANGTEX_PROBE_INSTALLED_TFM_ONLY
unset BANGTEX_FAST_LSR BANGTEX_FMT_PREFETCH BANGTEX_PLAIN_FMT BANGTEX_PREAMBLE_RECORD TEXFORMATS
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
out=$(mktemp -d "$PWD/build/xjtu-pgo.XXXXXXXX")
fmt="$PWD/build/formats/xelatex.fmt"
./build.sh --make --parallel
make -C build/bangtex-obj/texk/web2c check
python3 -B benchmarks/profiling/pgo.py build \
  --web2c build/bangtex-obj/texk/web2c --control build/bangtex \
  --fmt "$fmt" --baseline benchmarks/baselines/phase0-linux.json \
  --work "$out/pgo" --opt-level 2 --strip
taskset -c 6,7 "$TB_PY" -B benchmarks/profiling/texbang_xjtu.py \
  --texbang ../TexBang --thesis ../XJTU-thesis-2025 \
  --plain build/bangtex --previous /usr/local/lib/bangtex/bangtex \
  --candidate "$out/pgo/bangtex" --fmt "$fmt" --work "$out/run"
python3 -B benchmarks/profiling/texbang_xjtu_report.py "$out/run" \
  --output "$out/texbang-xjtu.json"
```

如果本地私有格式与仓库参考的哈希不同，先用本地普通版生成参考，再将
`--baseline` 指向该文件。保留每个训练项目的输出检查。

```bash
python3 -B benchmarks/bench.py run --engine build/bangtex --format "$fmt" \
  --warmups 0 --repeats 1 --case macro-expansion --case ams-guide \
  --case mixed-bidi --case column-floats --case chess-lecture \
  --case exam-table --case startup-page --output "$out/reference.json"
```

### 用归档计数复查构建

这一步用于在相同的 Web2C 配置、源码和工具链上复查最终链接。新训练时不需要
运行这一步。此处按本机 GCC 13 对象路径布局解压计数，所有输出放到新目录。

```bash
replay=$(mktemp -d "$PWD/build/xjtu-replay.XXXXXXXX")
mkdir -p "$replay/profiles$replay"
unzip -q benchmarks/profiling/texbang-xjtu-profiles.zip -d "$replay/profiles$replay"
make -s -j2 -C build/bangtex-obj/texk/web2c -o Makefile -f Makefile \
  -f "$PWD/benchmarks/profiling/pgo.mk" PGO_OUT="$replay" PGO_BIN=bangtex \
  "PGO_CFLAGS=-O2 -fprofile-use=$replay/profiles -Werror=missing-profile -Werror=coverage-mismatch" \
  pgo-link
strip "$replay/bangtex"
objcopy --remove-section=.note.gnu.build-id "$replay/bangtex" "$replay/rebuilt"
objcopy --remove-section=.note.gnu.build-id build/bangtex-pgo/bangtex "$replay/released"
cmp "$replay/rebuilt" "$replay/released"
```
