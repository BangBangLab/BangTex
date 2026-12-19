# 宏实参链表回收

在 15debc0e3 的 GCC 日常版上，记录宏实参的尾节点与实际长度，清华论文、Beamer 会议稿和棋谱的完整 PDF 流程分别节省 **3.66%、2.31%、4.58%**，各胜 6/6 对。只更改 [XeTeX 变更文件](../../source/texk/web2c/xetexdir/xetex.ch)，保留上游 WEB、原有格式及参数栈容量。详见[逐对时间和校验摘要](macro-args.json)。

## 哪些工作可以省去

原来的 `macro_call` 构造实参时已经走到链尾，只有表头进入 `param_stack`。宏结束时，`end_token_list` 对每个实参调用 `flush_list`，再次逐节点找尾、更新 `dyn_used`，随后把整条链接到 `avail`。参见 [构造和去括号](../../source/texk/web2c/xetexdir/xetex.web#L9494)、[退栈](../../source/texk/web2c/xetexdir/xetex.web#L8155)和[回收](../../source/texk/web2c/xetexdir/xetex.web#L3240)。

新路径为每个活跃实参附加一个 `two_halves`。在本机每格 8 字节，`param_size=10000` 时多用约 78 KiB，局部数组最多 9 格。退栈时按原顺序拼链，非空实参的回收耗时不再随其长度增长。构造实参仍逐 token 匹配和拷贝。

- `m` 把一组视作一项，不能当作节点数。新计数覆盖普通 token、分隔符匹配失败后补回的 token 和组内每个 token。仅当整个参数恰好是一组时才减去两端括号并改用 `rbrace_ptr`。空实参按空表头跳过，绝不解引用已释放的括号。
- 取参数时可能耗尽上层输入，使 `param_ptr` 回退。和原来的 `pstack` 一样，先暂存九个以内的结果，等参数全部匹配并通过栈容量检查后一起入栈。错误路径仍用原有 `flush_list` 释放尚未入栈的链。
- 这里未缓存展开值。宏体、参数读取、对齐状态、引用计数、错误输出及中断检查保持原位置。元数据只伴随活跃输入，格式无需新增字段。

## 实测与反例

Linux x86-64，AMD EPYC 7763，GCC -O2。两版使用相同编译选项、同一套第三方对象和同一私有 gzip 格式。每项先预热一对，再交替 AB/BA 六对，表中为墙钟中位数，正数表示耗时降低。各项目在不同核心并行测试，每一对在同一核心上串行运行。同期有其他构建和测试负载，亚百分比变化应按噪声看待。这组结果仅适用于此次 GCC 对照，整合后的 Clang PGO/BOLT 需要单独复验。

[多轮测量](phase2.py)按原项目轮数、外部工具和各轮普通 PDF 管道运行，每次从新目录开始。输入哈希和输出指纹逐次与本机第 11 阶段 full 77 报告比对，校验时间不计入表内。

| 项目 | 原版 ms | 候选 ms | 节省 | 胜出 |
|---|---:|---:|---:|---:|
| exam-table | 4276.0 | 3929.9 | 8.09% | 6/6 |
| chess-lecture | 15577.1 | 14863.9 | 4.58% | 6/6 |
| thu-dissertation | 8956.1 | 8627.9 | 3.66% | 6/6 |
| polyglot-math | 2134.3 | 2056.8 | 3.63% | 6/6 |
| beamer-conference | 11500.8 | 11235.4 | 2.31% | 6/6 |
| macro-expansion | 2078.8 | 2039.5 | 1.89% | 5/6 |
| indexed-handbook | 3438.9 | 3408.7 | 0.88% | 5/6 |
| ams-guide | 2935.1 | 2916.3 | 0.64% | 4/6 |
| startup-page | 518.3 | 520.2 | −0.36% | 1/6 |
| ieee-paper | 1165.8 | 1184.3 | −1.58% | 1/6 |

IEEE 首测慢了 18.4 ms。将它和启动页从 CPU 38 换至 CPU 40 复测，IEEE 为 1120.9 → 1116.9 ms，启动页为 516.2 → 514.9 ms，均未复现减速。按[第 2 阶段标准](phase2.md)，三个真实宏项目均超过 2% 且至少胜五对，无项目同时复现超过 2% 和 15 ms 的退化。

[热编译测量](macro_args_hot.py)先构建审计导言区，按规定轮次生成辅助文件。两个常驻实例读取同一份快照，每次从相同的已收敛目录副本生成一次完整 PDF。计时包含本地套接字请求和 PDF 驱动，排除一次性建缓存、启动常驻实例、目录复制和结果校验。每次 PDF 与准备阶段参考文件的 SHA-256 一致，各次辅助文件摘要相同。

| 热编译项目 | 原版 ms | 候选 ms | 节省 | 胜出 |
|---|---:|---:|---:|---:|
| chess-lecture | 6868.3 | 6620.1 | 3.61% | 6/6 |
| thu-dissertation | 868.5 | 828.1 | 4.65% | 5/6 |
| beamer-conference | 3536.6 | 3431.5 | 2.97% | 6/6 |
| exam-table | 382.4 | 380.5 | 0.49% | 3/6 |

早期原型用两份数组，第一版触发 GCC 路径上计数器可能未初始化的警告，第二版显式初始化后，棋谱的两次热编译对照分别慢 2.36% 和快 4.33%。两次方向相反，不能据此判定增益。正式候选将尾和长度合并成一格，重新测量全部项目，保留独立的冷、热结果。试卷单轮命中后的收益很小，完整流程的 8.09% 不应推广到正文编辑。

## 正确性

- [原生回归](../../source/texk/web2c/xetexdir/xetex-macro-args.test)覆盖空组、嵌套、重叠分隔符、以左括号结束的参数模板、九参数和重复转发，并比较运行一次和一千次后的内存统计。check-bangtex 9/9，Web2C check 的三组测试 95/95、16/16、2/2。
- full 77 含收敛共 482 页，逐项与第 11 阶段报告 MATCH。另加[诊断变更文件](macro-args-check.ch)逐条重走实参链，检查非空链尾和所有长度，quick 14 项通过。此探针不进入正式版。
- 对照、候选、逐链诊断、ASan/UBSan 四版用同一日期运行原生用例、固定种子 20261219 的 2500 组嵌套和部分分隔符组合，以及非法段落、额外右括号、输入提前结束、输入栈溢出、参数栈溢出、固定前缀错误和外部命令七个错误场景。退出码、日志和终端逐字节匹配，未报告 sanitizer 错误。插桩覆盖解释器和格式适配层，未覆盖所有第三方库。

## 复跑

从 15debc0e3 和候选各构建一份普通版，引擎旁提供 xdvipdfmx。用同一套字体及私有格式准备一次成功的 full PDF 基线。以下命令从候选仓库根目录执行，设置 `before` 为原版绝对路径，`base` 为本机基线报告。第一组可按上表分核心传入重复的 `--case` 单独运行，最后合并各报告的 `cases` 再用 `phase2.gate` 判定。

~~~bash
export TEXMFCNF=/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c
fmt="$PWD/build/formats/xelatex.fmt"
after="$PWD/build/bangtex"
web="$PWD/build/bangtex-obj/texk/web2c"
p="$PWD/benchmarks/profiling"
python3 -B "$p/phase2.py" macro --before "$before" --macro "$after" \
  --format "$fmt" --baseline "$base" --output build/args-pdf.json
python3 -B "$p/macro_args_hot.py" --before "$before" --macro "$after" \
  --format "$fmt" --case exam-table --case chess-lecture --case thu-dissertation \
  --case beamer-conference --output build/args-hot.json
make -C "$web" check-bangtex
make -C "$web" check
make -s -C "$web" -o Makefile -f Makefile -f "$p/phase2.mk" \
  changes="$p/macro-args-check.ch" OUT="$PWD/build/checked" token-fast
make -s -C "$web" -o Makefile -f Makefile -f "$p/phase2.mk" \
  OUT="$PWD/build/san" phase2-sanitize
~~~
