# 在前一轮 TeX 运行时准备 BibTeX 文件索引

2026-12-19。给 [bangtex-multipass](../../tools/bangtex-multipass) 增加显式实验选项
`--preload-bibtex-index`。TeX 和 BibTeX 的轮数、工作目录、命令行参数与顺序保留。
用独立的 `kpsewhich` 进程提前读取系统索引，等 TeX 成功后再解析实际的辅助文件。
每个 BibTeX 作业仍重新读取输入、生成文献、报告警告及退出状态。

## 考察与取舍

- [多轮基准](../workflow.py#L107)可以检测重复的辅助文件状态和振荡。
  单凭相邻两轮的 `.aux` 一致，无法证明后续宏不会读取动态输入，或确定上一轮图形、警告和延迟写入可安全省略。
  本轮保留固定轮次。另一个候选是直接复用 `.bbl` 和 `.blg`。即使输入内容匹配，复用旧结果也会跳过真实写入失败，
  还须跟踪工具依赖、样式遮蔽及警告。同一机器上实际文献处理只有几毫秒，投入不划算。
- 在 [bibtex-citations](../synthetic/bibtex-citations) 的小样本中，将 `unsrt.bst` 临时复制到工作目录，
  系统 BibTeX 四次用时 90.95、88.16、87.03、87.01 ms。仅对该进程设置 `TEXMFDBS=/dev/null`
  后为 6.86、6.45、6.78、6.30 ms。`strace` 显示原路径先打开三个 `ls-R`，再读 `main.aux`。
  删除本地样式后，直接关闭文件名索引导致样式查找失败，退出码 2。全局关闭该索引不可用。
- 在 TeX 结束后再调一次普通 `kpsewhich unsrt.bst`，四次为 91.11、84.04、82.39、85.34 ms，
  本身就相当于整个 BibTeX 调用。改为在 TeX 运行时先启动交互进程，再通过 stdin 送入样式名。
  预热时只要求它给出 `BIBINPUTS`。单独给 `-interactive` 且不提供动作会报缺少参数。
  不提前读取上一版 `.aux`，因此可处理首轮尚未生成的文件。

## 适用条件和失败处理

[实现](../../tools/bangtex_bibtex.py)依据 [BibTeX 的命令识别](../../source/texk/web2c/bibtex.web#L2784)、
[数据库与样式查找](../../source/texk/web2c/bibtex.ch#L871)及
[子辅助文件打开方式](../../source/texk/web2c/bibtex.ch#L984)限制优化范围。

1. 只处理有文献作业的轮次，要求 Linux 进程亲和性有至少两个 CPU，同一安装内的标准 TeX Live 原生
   `bibtex` 和 `kpsewhich`，常规绝对 PATH 与默认查找策略。脚本包装器、BibTeX8、BibTeXu、调试或自定义
   数据库、样式及索引搜索环境走原流程。开始与结束时检查工具身份、环境和显式给出的简单
   `TEXMFCNF` 目录中的配置文件；无法识别的配置路径跳过。
2. 在本轮 TeX 成功退出后读取每个顶层 `.aux`，递归处理 `\@input`，识别字面量
   `\bibdata`、`\bibstyle`。只接受小写 ASCII 名称、数字、下划线及非首位连字符。数据库可在项目子目录。
   每个作业最多扫描 64 个辅助文件，每个最多 8 MiB。重入、缺失、重复、路径上跳、命令含额外内容、
   输出别名或同一轮出现多种样式都保留原查找。
3. 以 `-progname=bibtex -must-exist -format=bst` 查询原始样式名，保留标准搜索顺序。自行补上
   `.bst` 会漏掉优先级更高的无扩展名文件。本地同名样式能遮蔽系统安装的样式。
   只有返回文件名恰为原名加 `.bst`、不存在同目录同名无扩展名文件、样式可读、数据库搜索首目录为
   `.` 且每个 `.bib` 在本地精确可读时，才给本轮 BibTeX 子进程设置
   `TEXMFDBS=/dev/null`、`BSTINPUTS=命中的目录`、`BIBINPUTS=.`。
4. 准备失败、查询超时、路径不明、大小写回退及查询产生诊断时使用普通 BibTeX。TeX 失败会回收查询进程，
   不执行后续文献步骤。BibTeX 的警告与错误直接来自实际工具，失败立即停止，不重试也不复用旧产物。

该选项面向可信项目。需保持 TeX Live 配置、库、文件索引和安装树在编译期间稳定，避免其他进程同时改写项目。
工具名与文件类型检查无法证明任意自定义二进制或自定义配置具有标准的搜索语义。特殊工作流应保留默认设置。
若不满足条件，可能已经支付了一次后台建表的成本。首轮 TeX 较短或 CPU 竞争激烈时，重叠时间也会缩小。

## 多轮实测

[原始数据](bibtex-index.json)和[计时脚本](bibtex_index.py)使用完整 CLI，计入 Python 启动、所有 TeX 与
BibTeX 轮次、索引准备和末轮 PDF。先在相同目录预热一对，交替执行 AB/BA。冷进程组每轮重新启动引擎，
热组使用审计导言区和 Zygote。保留已收敛的辅助文件，每次均按完整配方重跑。计时结束后核对所有
`.aux`、`.bbl`、`.blg`、`.log`、XDV、PDF、stdout 和 stderr 的字节摘要。
清华论文在首轮后按顺序执行主文与附录两个 BibTeX 作业，其他项目各一次。未同时开启 `--prestart-pdf`。

| 项目 | 模式 | 轮数 | 原命令，ms | 预备索引，ms | 耗时降幅 | 快于原命令 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| bibtex-citations | 冷进程 | 3 | 1253.20 | 1170.75 | 6.58% | 6/6 |
| two-column-paper | 冷进程 | 3 | 1671.13 | 1593.12 | 4.67% | 6/6 |
| bibtex-citations | 审计导言区 + Zygote | 3 | 444.52 | 417.71 | 6.03% | 6/6 |
| two-column-paper | 审计导言区 + Zygote | 3 | 568.76 | 505.96 | 11.04% | 6/6 |
| thu-dissertation | 审计导言区 + Zygote | 4 | 2284.55 | 2120.94 | 7.16% | 6/6 |

表中为最终六对的中位数。最初三对按表格顺序分别快 9.52%、4.45%、5.55%、10.57% 和 7.12%。
收窄到同轮同一种样式，并加入可执行文件与环境检查后，第一批六对分别快 5.96%、4.41%、5.23%、
11.05% 和 6.79%。加上显式配置变化检查后再跑表中的六对。三批共 150 次计时，每批内部的输出检查全部通过。
跨批核对时仅热组 stdout 的摘要变化。在两个独立临时目录复跑短文，差异来自每轮启动横幅中的导言区格式绝对路径，
相同目录的前后对照无需归一化。

Ubuntu 24.04 x86-64，AMD EPYC 7763，CPU 48、49，Python 3.13.12，TeX Live 2023。
引擎、基础格式、BibTeX 和 kpsewhich 的 SHA-256 前八位分别为
`381c8a04`、`d288cb3a`、`09d80947` 和 `e3f241da`。该机器安装树有约 25 万行文件索引。
较小的 TeX Live、已经常驻的文献工具或单核环境不能套用这些结果。

## 复跑和验证

[新增的测试](../test_bibtex_index.py)覆盖嵌套与循环辅助文件、本地样式遮蔽、无扩展名与大小写歧义、
重复声明、工具或环境不符、配置变更、查询超时、真实缺引用警告、损坏文献库和
`--prestart-pdf` 联合编译。与 PDF、固定多轮和 Zygote 测试合计通过 46 项。
按 [Phase 0](../PHASE0.md) 安装依赖，使用匹配的私有格式。在其他机器上调整 CPU 编号。

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
unset BANGTEX_ZYGOTE_SOCKET BANGTEX_ZYGOTE_REQUIRE
export BANGTEX_TEST_ENGINE="$PWD/build/bangtex-pgo/bangtex"
export XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt"
python3 -B -m unittest -v benchmarks.test_bibtex_index benchmarks.test_pdf_prestart \
  benchmarks.test_multipass benchmarks.test_zygote
cmd=(taskset -c 48,49 python3 -B benchmarks/profiling/bibtex_index.py
     --engine "$BANGTEX_TEST_ENGINE" --format "$XETEX_TEST_FORMAT")
"${cmd[@]}" bibtex-citations two-column-paper
"${cmd[@]}" --audited bibtex-citations two-column-paper thu-dissertation
```
