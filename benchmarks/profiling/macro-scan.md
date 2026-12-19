# 宏实参中的 token 列表读取

在 [360e851bf 的常数时间实参回收](macro-args.md)基础上，缩短 `macro_call` 从已有列表读取未展开 token 的路径。GCC 日常版完整 PDF 流程中，清华论文、棋谱、试卷分别再节省 **3.61%、2.23%、6.21%**。Beamer 会议稿节省 0.96%，合成宏测试基本持平。见[三种方案的逐对时间和指纹](macro-scan.json)。

## 保留哪些行为

[原来的两处读取](../../source/texk/web2c/xetexdir/xetex.web#L9378)分别用于参数与分隔符匹配、[组内逐项拷贝](../../source/texk/web2c/xetexdir/xetex.web#L9494)。它们每次都调用 [get_token](../../source/texk/web2c/xetexdir/xetex.web#L8886)，再进入可以切换输入、扫描文件和处理对齐模板的通用 `get_next`。

[局部读取](../../source/texk/web2c/xetexdir/xetex.ch)只在当前输入是非空 token 列表时生效，沿用[原有解码规则](../../source/texk/web2c/xetexdir/xetex.web#L8714)。

- 普通字符直接解码，字面左右括号按原顺序更改 `align_state`。控制序列每次查询当前 `eqtb`，即使通过 `\let` 获得括号含义也不更改对齐计数。
- 保留 `cur_cs`、`cur_cmd`、`cur_chr`、`cur_tok` 和 `no_new_control_sequence` 的返回状态。用于分隔符回放的临时变量 `t` 只在两次匹配之间借用。
- 参数替换、对齐分隔符及其别名、外部命令、禁止展开标记、空列表和文件输入交回原来的 `get_token`，回退前不移动 `loc`。分隔符、长宏和非法段落判断仍由调用方执行。没有新格式字段或跨次缓存。

## 性能和未采用的方案

测量方法与[上一轮](macro-args.md)相同。Linux x86-64，EPYC 7763，GCC -O2，私有 gzip 格式，同一套字体与 PDF 驱动。按项目分配核心，每对串行执行，预热一对后交替 AB/BA 六对。同期有其他构建与测量负载。下表为完整多轮 PDF 墙钟中位数，每次从新目录运行，在计时外核验输入和输出。结果适用于这组 GCC 对照，发布配置需另测。

| 项目 | 360e851bf ms | 局部读取 ms | 节省 | 胜出 |
|---|---:|---:|---:|---:|
| chess-lecture | 14740.6 | 14411.8 | +2.23% | 5/6 |
| thu-dissertation | 8566.7 | 8257.2 | +3.61% | 6/6 |
| exam-table | 3939.0 | 3694.3 | +6.21% | 6/6 |
| beamer-conference | 11051.4 | 10945.1 | +0.96% | 6/6 |
| macro-expansion | 2075.2 | 2073.1 | +0.10% | 5/6 |
| startup-page | 548.1 | 547.5 | +0.10% | 2/6 |
| indexed-handbook | 3362.3 | 3345.6 | +0.50% | 3/6 |
| polyglot-math | 2052.3 | 1979.1 | +3.56% | 6/6 |
| ieee-paper | 1143.0 | 1129.3 | +1.19% | 5/6 |
| ams-guide | 2932.3 | 2943.4 | −0.38% | 3/6 |

按[第 2 阶段规则](phase2.py)，三个指定宏项目中至少两个达到 2% 且至少胜五对，十项中没有同时慢超过 2% 和 15 ms 的项目。另两种原型只用于实验，均从 360e851bf 单独叠加。

- [仅处理组内普通项](macro-scan-group.ch)通过输出检查。清华论文快 3.81%，但棋谱仅 1.44%，Beamer 仅 0.90%，只有一个指定项目达到门槛。
- [全局改写 get_token](macro-scan-global.ch)在清华论文和棋谱快 3.06%、2.59%，但合成宏测试慢 4.56%，六对全输。换核复测依旧慢 4.42%，再次六对全输。启动页首轮慢 2.23%（11.75 ms），复测慢 0.13%。将解码限定到宏实参读取两处，避开了全局改动的可复现退化。

## 导言区命中后的单轮编译

按[相同的热编译流程](macro_args_hot.py)，每次从已收敛的目录副本开始，常驻实例复用同一份审计导言区。核对每轮 PDF 和辅助文件哈希。清华论文的完整流程有收益，单轮正文编辑几乎没有变化。

| 项目 | 360e851bf ms | 局部读取 ms | 节省 | 胜出 |
|---|---:|---:|---:|---:|
| chess-lecture | 6545.5 | 6317.6 | +3.48% | 6/6 |
| thu-dissertation | 796.5 | 796.7 | −0.02% | 5/6 |
| exam-table | 357.3 | 351.1 | +1.74% | 5/6 |
| beamer-conference | 3418.3 | 3338.9 | +2.32% | 6/6 |

## 正确性与复跑

- [原生测试](../../source/texk/web2c/xetexdir/xetex-macro-scan.test)覆盖嵌套与转发、活动字符重定义、保护宏和禁止展开、括号及对齐别名、长宏，以及从宏体读出非法段落和外部命令后的错误恢复。check-bangtex 10/10，Web2C check 三组为 96/96、16/16、2/2。
- 局部、仅组内、全局三版分别跑带收敛检查的 full 77，每版共 482 页，逐项与本机第 11 阶段参考输出 MATCH。
- [差分脚本](macro_args_diff.py)使用固定日期检查两个原生输入、固定种子 20261219 的 2500 组嵌套和分隔符组合、九种错误情形。对照、局部读取及其 ASan/UBSan 版的退出码、终端、日志和存在时的 XDV 匹配，标准错误为空。插桩范围为解释器及格式适配层，第三方库沿用原构建。
- 独立计时版与正式构建的生成 C、头文件、字符串池相同。两份去符号二进制仅 20 字节构建标识不同。

按[上一轮复跑步骤](macro-args.md#复跑)设置环境、私有格式、引擎和参考报告。将 `before` 改为 360e851bf 的普通版。先用候选运行上一轮的 `phase2.py macro`、`macro_args_hot.py` 和两组 make 测试，选择新的输出路径。再运行以下命令。

~~~bash
make -s -C "$web" -o Makefile -f Makefile -f "$p/phase2.mk" \
  OUT="$PWD/build/san-local" phase2-sanitize
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  python3 -B "$p/macro_args_diff.py" "$before" "$after" build/san-local/bangtex
~~~

要重建两个未采用的方案，在 360e851bf 对应的 Web2C 构建目录下，将其路径设为 `oldweb`，保留 `p` 指向本版 profiling 目录。分别执行以下命令。

~~~bash
for kind in group global; do
  make -s -C "$oldweb" -o Makefile -f Makefile -f "$p/phase2.mk" \
    changes="$p/macro-scan-$kind.ch" OUT="$PWD/build/scan-$kind" token-fast
done
~~~
