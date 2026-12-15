# 第 0 阶段回归测试

先看 [本次验收记录](PHASE0-RESULTS.md) 和 [历史测试协议](README.md)。每个用例在独立目录中编译，检查输出后再计入结果。只运行可信的 TeX 输入，关闭 shell escape 不能隔离文件读写。

## 选择运行范围

| 命令选项 | 用例 | 用途 |
| --- | ---: | --- |
| 省略 --profile 或使用 --profile legacy | 33 | 与原版 XeTeX 的历史报告比较 |
| --profile quick | 14 | 日常检查，包含预期报错和恢复 |
| --profile full | 77 | 原有 33 项、35 个[定向测试](regression/cases.json)、9 个[复杂项目](complex/cases.json) |
| --profile stress | 4 | 长段落、字体交替、300 个独立输入和 200 次强制换页 |

使用 [INSTALL](../INSTALL) 生成私有 XeLaTeX 格式。在仓库根目录用 Bash 执行以下命令。报告路径必须是新路径。

~~~bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
export BANGTEX_TEST_ENGINE="$PWD/build/bangtex"
export XETEX_TEST_ENGINE="$BANGTEX_TEST_ENGINE" XETEX_TFM_TEST_ENGINE="$BANGTEX_TEST_ENGINE"
export XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt"
runner=(python3 -B benchmarks/bench.py run --engine "$BANGTEX_TEST_ENGINE" --format "$XETEX_TEST_FORMAT")
python3 -B benchmarks/bench.py list --profile full
python3 -B -m unittest discover -s benchmarks
make -C build/bangtex-obj/texk/web2c check-TESTS \
  TESTS='xetexdir/xetex.test xetexdir/xetex-filedump.test xetexdir/xetex-bug73.test xetexdir/xetex-write-order.test'
"${runner[@]}" --profile quick --warmups 0 --repeats 1 --output benchmarks/results/quick.json
"${runner[@]}" --profile full --check-convergence --output benchmarks/results/full.json
python3 -B benchmarks/bench.py compare benchmarks/baselines/phase0-linux.json benchmarks/results/full.json
"${runner[@]}" --profile stress --seed 20261213 --output benchmarks/results/stress.json
~~~

用 --profile full --suite complex 或 --suite regression 单独复跑新增项目。可重复传入 --case ID。对照不同范围报告时，在 compare 上明确列出同一组 --case ID。只检查编译结果时可以使用 --warmups 0 --repeats 1，单次样本不能用于推断提速。

## 来源和依赖

沿用 [TeX Live 2023 文档树](upstream/README.md)，使用本机已有版本。新项目依赖 Poppler 的 pdftohtml、BibTeX、Biber、MakeIndex 及完整的 XeLaTeX、CJK 和数学字体包。运行器使用 Python 3.9+ 和 Unix 的 wait4，未增加 Python 包依赖。

| 项目 | 上游及 Debian/Ubuntu 包 | 运行时准备 |
| --- | --- | --- |
| thu-dissertation | THU thesis 示例，texlive-publishers-doc，LPPL 1.3c | 临时副本显式选择 Fandol，缺字回退到 Harano Aji Mincho。正文和附录各调用一次 BibTeX |
| beamer-conference | Till Tantau 的会议示例，texlive-latex-recommended-doc，LPPL 或 GPL | 仅将临时副本从 Latin-1 转为 UTF-8 并移除旧 inputenc 声明 |
| section-bibliographies | biblatex 分章示例，texlive-bibtex-extra，LPPL 1.3 | Biber 生成三组独立的章节引用 |

三个项目都在解压后先校验上游 SHA-256，再执行清单内声明的适配。原始源码和第三方字体均留在本机。需要固定的图片、字体和文献库按清单通过 kpsewhich 定位并校验。编译输入的最终哈希还包含适配后的源码和编译流程。其余六个复杂项目及定向样例为项目自编。图集中的 alpha.png 为程序生成的 2400 × 1400 RGBA 测试色块，包含 12 档透明度。损坏图片样例中的 bad.png 故意只含纯文本。

## 用例如何判错

- 每项都有输入与流程哈希。旧用例保持原有指纹。新增项目逐轮记录退出码、关键错误、警告、BT 标记及辅助文件哈希。日志中的临时目录替换为固定标记，文本文件统一换行符。不会过滤新增警告来消除差异。
- 清单中 rounds 按轮次声明 exit、messages、forbid、files、absent。预期失败必须命中指定诊断、位置与退出码。崩溃、超时、错误种类变化都算失败。tools 依序指定 after、name 和可选的 stem、inputs、outputs、timeout。执行器只调用 BibTeX、Biber 或 MakeIndex。
- links 检查源页、可见标签和目标页。只对声明了 links 的文档提取内部链接。regions 使用从左上角开始的 300 DPI 像素坐标，依次给出页码、横纵坐标、宽和高。盒子宽高深和基线距离按 sp 检查。全页仍使用 96 DPI RGB、几何和文本指纹。
- edits 在上次工作的目录中依序替换源码或资源，并同步更新一份干净输入。每次编辑都与从该输入新建空目录的编译比较 PDF 和辅助文件。恢复测试先检查失败时不能出现的产物，再修复输入重新编译。损坏格式、过期原生字体、输出目录和大小写搜索另由 Python 引擎测试覆盖。
- 使用 --check-convergence 时，对多轮项目比较辅助文件集合和内容。固定轮次结束仍在变化时，在独立副本继续运行 TeX，最多共八轮。报告区分周期振荡和未收敛。额外轮次不改写计时用 PDF，也不加入耗时。
- 修复引擎前先保留复现输入，在原版和修改前的引擎上复查。将正确的预期写入独立断言，给引擎缺陷补 Web2C 原生回归。每项基线变更都要核对差异原因。

## 结果与复现

报告版本 2 保留旧版输入哈希、逐页指纹和计时字段，compare 同时读取版本 1。默认运行一次预热和三次测量。记录每个步骤的墙钟时间、用户及系统 CPU 时间、样本标准差和峰值 RSS。peak_kib 是各步骤 wait4 返回的最高单进程内存峰值，各进程同时驻留的内存总量可能更高。编辑、干净重建、输出检查和额外收敛轮次与初始编译分别计量。PDF 模式的驱动时间包含在引擎时间内，需单独测量时使用 --mode split。

失败时保留报告旁的同名 .failures 目录，包含引擎信息、输入、工作目录、命令和错误。--artifacts 可指定新目录并保留成功项目最后一次的文件。检查 .evidence 下的 commands.jsonl 和每轮日志。缺少依赖会显示 missing_dependency 并使整轮返回非零，避免把缺测报告用作完整基线。压力测试记录种子和实际操作序列。可复现的失败会尝试删除无关操作，最多试验 32 次，保留复现同类错误的缩减输入 reduced.tex。缩减结果不保证是全局最小样例。
