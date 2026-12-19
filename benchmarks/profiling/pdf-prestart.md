# 提前初始化默认 PDF 驱动

2026-12-19，基于 `15debc0e3`。给 [bangtex-multipass](../../tools/bangtex-multipass) 加上
`--prestart-pdf`，使系统的 `xdvipdfmx` 读取文件索引和字体映射时，引擎可以同时恢复格式或处理第一页。
这是用于可信文档的可选预览功能。适合有空闲 CPU、第一页出得较晚的作业。单核、很快出第一页的长篇演示稿
以及编译中会改写驱动配置或字体映射的项目，建议保持原流程。

## 计时范围与结果

[计时脚本](pdf_prestart.py)调用完整命令行工具，比较加开关前后的墙钟时间。
先在私有目录按项目的原定轮次及文献步骤生成参考 PDF，之后每次删除旧 PDF，保留辅助文件并原样编译一轮。
热组先按[第 11 阶段](phase11.md)拆分导言，首次建缓存和启动 Zygote 放在预热轮。每项一次预热，
接着交替 AB/BA 六对。计时包含 Python 启动、主管进程查询、驱动初始化、XDV 转发和等待全部进程退出。
固定日期和默认压缩级别。每轮计时后校验 PDF 的 SHA-256，首轮和复测共 168 份输出均与各自参考逐字节一致。
这里衡量已收敛文档的原样重跑，未修改正文或清理系统页缓存。

| 项目 | 引擎模式 | 原命令中位数，ms | 提前启动，ms | 耗时降幅 | 快于原命令 |
| --- | --- | ---: | ---: | ---: | ---: |
| startup-page | 冷进程 | 551.58 | 396.00 | 28.21% | 6/6 |
| image-atlas | 冷进程 | 799.93 | 637.51 | 20.30% | 6/6 |
| exam-table | 审计导言区 + Zygote | 400.37 | 289.99 | 27.57% | 5/6 |
| thu-dissertation | 审计导言区 + Zygote | 706.85 | 622.39 | 11.95% | 6/6 |
| bilingual-thesis | 审计导言区 + Zygote | 309.53 | 298.08 | 3.70% | 6/6 |
| beamer-conference | 审计导言区 + Zygote | 2916.43 | 2930.45 | −0.48% | 1/6 |

[两批逐轮数据](pdf-prestart.json)保留全部慢样本。第一轮 CLI 实验中，启动页、图集、试卷和清华论文分别快
26.72%、19.53%、28.31% 和 11.91%。加上驱动检查、一次性交接和异常路径保护后复测，结果见表。
复测中试卷有一轮从 410.91 ms 升至 419.71 ms。双语论文首批只快 0.59%（3/6），两批提升幅度不稳定。
Beamer 首批慢 0.06%（3/6），复测慢 0.48%。它在原流程中已有充分的后续排版时间与驱动初始化重叠。

本机为 Ubuntu 24.04 x86-64、AMD EPYC 7763、Python 3.13.12，固定 CPU 48、49。
使用通用 PGO/BOLT 引擎 `381c8a04`、格式 `d288cb3a`、系统 xdvipdfmx 20220710 `55ef9c7a`，
均列 SHA-256 前八位。其他任务使用不同核心，仍可能争用内存和存储。

## 做过的实验与取舍

1. [首次出页](../../source/texk/web2c/xetexdir/xetex.web#L14547)触发
   [外部驱动](../../source/texk/web2c/xetexdir/XeTeX_ext.c#L2701)。
   本机驱动链接系统 Kpathsea 和 zlib，引擎里的索引和 Zygote 无法跨程序复用。
   给驱动喂入一份 1,076 字节的双页 XDV，交替四对。
   立即喂入到退出中位 210.35 ms，人工等 350 ms 后喂入到退出中位 30.88 ms。
   通过 `/proc` 看到驱动先打开 `ls-R-TEXLIVEDIST`、`dvipdfmx.cfg` 和 `pdftex_dl14.map`，
   随后阻塞在读管道。延迟实验只用于定位可重叠的工作，等待 350 ms 会增加整次调用耗时。
2. 早期 FIFO 原型用 `cat` 转发 XDV，在 CPU 30、31 上直连 Zygote，试卷和清华论文分别快
   39.40% 和 21.66%。单核试卷慢 1.21%，清华论文快 0.45%，双语论文慢 2.26%。
   原型在 TeX 返回后才收集驱动状态，无法让引擎按原路径报告驱动失败。驱动提前退出时 FIFO 打开也可能阻塞。
   因此发布选项改为私有套接字交接，同时跳过单核。直连数据不含完整 CLI 及错误处理开销。
3. 尝试用临时 PDF 名称隔离早退。固定同一日期和输入时，`-o one.pdf` 与 `-o two.pdf`
   的 PDF 尾部 `/ID` 不同。最终保留原文件名。测试还发现，先打开 PDF 再等输入的替身脚本会提前创建文件，
   因此跳过脚本包装器。原生 TeX Live 驱动在取得输入之前不会打开 PDF。
4. [正式实现](../../tools/bangtex_pdf.py)在每个 PDF 轮次提前起一个驱动。
   首次出页时，原有 `popen` 运行轻量转发程序，通过私有目录中的 Unix 域套接字取得驱动 stdin 写端。
   Linux `splice` 在两条管道之间转发。关闭写端后，转发程序等待驱动结果并以相同状态退出，
   保留引擎的 `pclose` 错误和非零退出。未出页时先终止驱动再关写端，防止把空流交给驱动。
   建立通道失败且 TeX 尚未启动，可以直接走原命令。实际输出名与预期不符时，
   转发程序用实际参数执行普通驱动。交接后的失败不重跑 TeX。

## 使用边界与验证

- 仅在 Linux、Python 支持 `splice` 和套接字描述符传递、进程亲和性包含至少两个 CPU、
  引擎旁的驱动与 PATH 中同名原生程序为同一文件、主文件名可预测时启用。
  文件名含空格、脚本包装器等走原流程。亲和性无法识别容器 CPU 配额或其他负载。
- 只用于标准、可信且在读取 XDV 之前不打开输出的 TeX Live 驱动。文件类型检查不能证明任意替换二进制满足该行为。
  驱动配置、字体映射、文件索引和搜索路径需要在本轮保持稳定。驱动诊断先写临时流，退出后按 stdout 和 stderr
  分别回放，相对 TeX 消息的显示时间可能变化。出页后故障仍可能留下部分 PDF，沿用直接写目标文件的行为。
- 开关兼容 `--zygote`、`--zygote-socket`、`--pdf-compression` 和 `--pdf-every-pass`。
  中间仅写 XDV 的轮次保留原命令。不会让两轮 TeX 同时运行。默认关闭。
- [新回归](../test_pdf_prestart.py)覆盖 2,000,000 字节传输、压缩参数、输出名变化、读前和读后失败、
  准备失败、早退、无页时保留旧 PDF、驱动写入失败、SIGTERM 回收、单核与脚本回退、失效套接字、每轮 PDF，
  以及冷启动和 Zygote 下的两轮逐字节对照。连同原多轮与 Zygote 回归，共 35 项通过。

## 复跑

从仓库根目录执行。按本机可用 CPU 调整亲和性。需要 [Phase 0 依赖](../PHASE0.md)和匹配的私有格式。

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
unset BANGTEX_ZYGOTE_SOCKET BANGTEX_ZYGOTE_REQUIRE
export BANGTEX_TEST_ENGINE="$PWD/build/bangtex-pgo/bangtex"
export XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt"
python3 -B -m unittest -v benchmarks.test_pdf_prestart benchmarks.test_multipass benchmarks.test_zygote
cmd=(taskset -c 48,49 python3 -B benchmarks/profiling/pdf_prestart.py
     --engine "$BANGTEX_TEST_ENGINE" --format "$XETEX_TEST_FORMAT")
"${cmd[@]}" startup-page image-atlas
"${cmd[@]}" --audited exam-table thu-dissertation bilingual-thesis beamer-conference
```
