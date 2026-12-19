# 第 12 阶段 · 连续编辑与撤销后的 PDF 核验

**三个项目的 22 个状态全部通过。** 共执行 88 次多轮构建、260 次 TeX 和 84 次 makeindex。13 次连续修改、3 次同源重编和 3 次撤销中，保留旧产物与干净重建的中间 PDF 序列每次都有差异，但最终 PDF 和辅助文件均逐字节一致。另有 3 次初始状态核验。所有构建均在预定轮次内收敛，没有失败或跳过。

[验证脚本](phase12_edits.py)按[第 6 阶段的编辑序列](phase6_history.py)实际修改文件。先从原始源码编译，再原样重编一次，随后每次在上一次改动上继续编辑，最后一次性撤销。原样重编只验证相同输入的稳定性。正文、分页、引用和依赖变动才用于检查旧辅助文件能否正确更新。

每个项目的对照、候选各保留一个持续使用的工作目录，保留前一步的辅助文件和 PDF。另维护一份从未编译的源码副本，每一步都为两个引擎分别创建干净目录，只复制当前源码。四次构建均调用[普通多轮工作流](../workflow.py)，每个 TeX 轮次启动新进程并生成 PDF，索引工具照常运行。每个组合仅执行一次，用于验证正确性，不据此估算编辑后的加速幅度。

| 项目 | 状态数 | 实际编辑 | 原始 → 插页后 → 撤销页数 | 每次构建 |
|---|---:|---|---:|---|
| edit-chapters | 8 | 首章、末章、插页、页码引用、主题文件 | 2 → 3 → 2 | 2 轮 TeX |
| bilingual-thesis | 7 | 首章、末章、插页、超链接目标 | 8 → 9 → 8 | 3 轮 TeX |
| indexed-handbook | 7 | 开头、末尾、插页、外部表格行 | 20 → 22 → 20 | 4 轮 TeX，前三轮各运行一次 makeindex |

## 核验方法

- 逐状态比较四份最终 PDF 的原始 SHA-256、页数、页面尺寸、方向、文本、96 DPI 像素、内部链接及所有[收敛辅助文件](../oracle.py)的原始字节摘要。覆盖实际生成的 aux、toc、lof、lot、out、idx 和 ind。每次向前编辑都要求源码和最终 PDF 的摘要发生变化。撤销后要求源码、PDF、链接和辅助文件均回到初始状态。
- 在相同目录条件下逐轮比较对照和候选的 PDF 摘要、退出状态、稳定诊断、辅助文件状态与收敛轮次。旧引用会影响中间轮次，因此持续目录与干净目录之间只要求最终结果一致。若指定轮次后辅助文件仍在变化，工作流只在额外副本上检查收敛，保留指定轮次的产物。
- 双语论文插页后，第二章的正文页码从 2 变为 3，`MethodLink` 从 PDF 第 7 页指向第 9 页。修改引用后链接仍显示相同文字，目标改回第 7 页。链接检查可以发现像素比较无法覆盖的变化。
- [逐状态记录](phase12-edits.json)中，`final` 为四份相同的最终结果，`history` 和 `clean` 分别为两版在同一目录条件下共有的逐轮证据。初始、同源重编和撤销三种状态另与本机完整基准的页面和辅助文件指纹比较。失败时脚本记下编辑步骤、构建分支或差异项并以非零状态退出。

## 复现

Linux x86-64，AMD EPYC 7763，CPU 54–59。对照和候选引擎摘要分别以 `8d2b38cc` 和 `3531e85f` 起始，共用 `d288cb3a` 的私有 gzip 格式及相同的 xdvipdfmx。固定日期、时区及语言环境，不启用 Zygote 或导言区缓存。脚本清除 `BANGTEX_FMT_PREFETCH`，两版各自使用默认值，旧版同步，候选满足自动预读条件。下列路径是本次使用的本地构建产物。可省略 `--baseline` 以单独比较两版及干净重建。

```bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
taskset -c 54-59 python3 -B benchmarks/profiling/phase12_edits.py \
  --before build/phase12/before/bangtex --engine build/phase12/pool/bangtex \
  --format build/formats/xelatex.fmt --jobs 3 \
  --baseline build/phase9-work/local-baseline-full.json \
  --output build/phase12-edits-local.json
```
