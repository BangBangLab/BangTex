# 第 12 阶段 · 冷启动、排版与 PDF 输出

2026-12-19，起点 `15debc0e3`。Linux x86-64，AMD EPYC 7763。除单列的热请求外，冷启动指新建进程，系统文件页缓存保持自然状态。测试中存在其他绑在不相交逻辑核上的构建和基准。耗时取墙钟中位数，降幅为 1 减去候选中位数与对照中位数之比。各实验使用各自的匹配对照，不能累加百分比。

## 一、初筛与未采用的方案

[初筛原始数据](phase12-exploration.json)保留首次实验的逐轮结果、输出摘要和 CPU 样本分布。键名对应实验与项目。以下原型只用于选择方向，后面分别记录进入正式源码的版本。初筛时原始 Web2C 测试 112/112 通过。

### 热请求测到了什么

用第 11 阶段发布版 `381c8a04` 拆分审计通过的导言区，按规定完成 TeX 和文献步骤，连接已启动的 Zygote。在 CPU 6、7 上预热后交替测 4 对，固定日期并逐轮核对 PDF。这里重编译的是已收敛且未改动的源码，未计入缓存创建、守护进程启动、命令行和主管查询。第 11 阶段的 `body1` 也是同源重编译。真实编辑应用 [phase6_history.py](phase6_history.py) 的修改和撤销序列另测。

| 项目 | 热 XDV，ms | 热 PDF，ms | 额外等待，ms |
|---|---:|---:|---:|
| 双语论文 | 50.4 | 259.4 | 209.0 |
| 试卷 | 137.0 | 349.4 | 212.4 |
| 清华论文 | 456.8 | 665.2 | 208.4 |
| Beamer 会议稿 | 2805.1 | 2847.1 | 42.0 |
| 棋谱讲义 | 5861.2 | 5884.3 | 23.2 |

差值包含文件输出和管道重叠的影响。进程 CPU 定时器以约 1 kHz 采样三轮热 XDV，经剥离后与发布版一致的 BOLT 符号表归类。Beamer 的 8507 个样本中 `expand`、`maincontrol`、`zscantoks` 占 33.9%、29.0%、10.4%，棋谱 17779 个样本分别占 20.3%、32.5%、13.5%。符号含内联代码，不能直接把样本占比换算成可节省的时间。

### AVX2 字节序转换

[swap_items](../../source/texk/web2c/lib/texmfmp.c)已有标量内建字节交换。用 GCC 在隔离副本中加 `target("avx2")` 函数，处理 2、4、8 字节元素，至少 64 项且运行时支持 AVX2 才分派。每次非对齐读取 32 字节，每个 128 位分道内按元素宽度逆序，原址写回，尾部走标量。反汇编确认生成 `vpshufb`。每项预热 1 次、交替测 8 对，逐次比对输出和 aux。原始数组列依次为墙钟 ms、峰值 RSS MiB、次缺页数和进程树 CPU ms，A 为原版。

| 启动页路径 | 原版 → AVX2，ms | 降幅 | 换核复测降幅 |
|---|---:|---:|---:|
| gzip → XDV | 301.39 → 299.38 | 0.67% | 0.95% |
| gzip → PDF | 510.98 → 509.79 | 0.23% | 0.41% |
| plain → XDV | 234.62 → 232.01 | 1.11% | 1.01% |
| gzip 预读 → XDV | 253.49 → 253.08 | 0.16% | 0.41% |

PDF 两批仅省 1.19 和 2.07 ms，预读进一步掩盖转换成本。暂不引入额外平台分派。沿用 zlib-ng 已有的运行时 SIMD，避免全局提高 x86 指令集要求。[第 9 阶段](phase9.md)的 x86-64-v3 同时改变多种指令特性，不能用来归因 AVX2。

### 其他方向与首轮反例

- **提前启动驱动**。首次 Python 等待路径使用超时轮询，引入了额外延迟，弃用该批计时。改成阻塞等待 TeX 和同一个系统 xdvipdfmx 都退出，从驱动启动前开始计时。预热后 6 对，双核试卷 350.08 → 212.14 ms、清华论文 669.08 → 524.15 ms、双语论文 258.03 → 222.44 ms，Beamer 仅 2861.29 → 2860.13 ms，3/6 更快。单核前三项分别为 353.17 → 357.44、767.32 → 763.87、276.25 → 282.48 ms。成功路径的管道原型只证明有可重叠的等待，实际命令行还要处理取消、无页、文件名和驱动错误。原始数据单位 ms。
- **长段落**。普通和受限水平模式预先判断尾节点能否合并，减少从段首查找前驱的次数。初筛 XDV 6 对、PDF 4 对，普通 39 页下降 0.12% / 0.07%，32 段各 800 词下降 11.40% / 8.32%，两段各 4096 词下降 17.34% / 10.93%。普通文档没有可辨认的收益。原始段落数据单位秒。
- **宏实参**。最初保留链尾及实际 token 数的原型有计数器可能未初始化的 GCC 告警，冷首轮 XDV 4 对的试卷、Beamer 和棋谱分别下降 8.85%、3.13%、3.99%。丢弃这个版本。显式初始化后，热 PDF 四对试卷 359.01 → 343.15 ms、清华论文 689.74 → 672.29 ms、Beamer 3185.93 → 3083.00 ms。棋谱从 6506.42 增至 6660.15 ms，慢 2.36%，同一版换 CPU 42、43 重测却从 6457.79 降到 6177.91 ms，快 4.33%。这两批不足以确定变化原因。冷首轮和热请求的输入和输出流程也不同。
- **多线程、缓存与实现语言**。[第 1 阶段](phase1.md)估算四个常忙的塑形线程在清华论文中只省 1.24%，加上逐批唤醒后反而更慢。122 次图片尺寸查询全部立即使用。TeX 的分组、类别码、盒子尺寸回读和延迟写入限制跨段并发。优先测独立的驱动进程、格式预读和局部算法。[第 8 阶段](phase8.md)正文恢复估算清华论文净省 4.75%、索引手册 3.52%，需要维护更多可变状态。先保留导言区边界。引擎本身已编译成 C，链表重复扫描和内存写入次数不会自动随语言改变。没有实现整机 Rust 改写，也没有把语言推断计作实测。跨语言模块应先证明有足够批量的独立输入和可验证的所有权边界。

## 二、控制序列哈希表按需清零

[通用 tex.ch](../../source/texk/web2c/tex.ch)中，恢复格式和 INITEX 都按 `hash_top` 分配后逐项清零。当 `hash_extra=600000` 时，索引 2228226 到 10653970 每项 8 字节，约 64.3 MiB。低端控制序列区和高端扩展区之间隔着 Unicode 表对应的空洞。格式按区间填充，未使用的哈希项只需要两个字段均为零。

在 [XeTeX 专用变更文件](../../source/texk/web2c/xetexdir/xetex.ch)替换两处初始化。保持原有偏移和容量，用 `xcalloc_array(two_halves,1+hash_top-hash_offset,0)` 表达初值。[cpascal.h](../../source/texk/web2c/cpascal.h)对两个维度各加一，末参数 0 表示一列。未触碰的页面可由分配器和内核延迟提供。未改变 eqtb 恢复、格式布局、其他引擎或上游 WEB。生成的 xetex0.c 与对照逐字节一致，xetexini.c 只有上述两处变化。物理页节省取决于平台，热 Zygote 命中不能每轮重复计算启动收益。

初筛的六对 gzip → XDV 为 301.46 → 254.91 ms，plain → XDV 为 232.24 → 187.20 ms，gzip 预读 → XDV 为 252.95 → 220.71 ms。启动页 PDF 次缺页中位数从约 60029 降到 43639。初筛和正式重建使用不同二进制，以下单列正式重建的结果。

| 正式 GCC 13.3 -O2，普通 PDF | 改前 → 改后，ms | 降幅 | 更快配对 | 峰值 RSS，MiB |
|---|---:|---:|---:|---:|
| 启动页，1 轮 | 512.26 → 462.32 | 9.75% | 6/6 | 210.45 → 146.38 |
| IEEE 论文，2 轮 | 1114.59 → 1015.60 | 8.88% | 6/6 | 212.64 → 148.58 |
| AMS 手册，3 轮 | 2599.39 → 2464.41 | 5.19% | 6/6 | 215.30 → 151.66 |

[逐轮数据](phase12-hash.json)中每次取各步骤峰值最大值，再对六次取中位数。路径已改成仓库相对路径。对照 `8d2b38cc`、候选 `cfc7df13`，共同使用 `d288cb3a` 的私有格式。各预热一次，CPU 6、7 上 AB/BA 交替。脚本的 `off` 模式仅用于比较两个普通引擎，不据此宣称完成第 3 阶段的全部性能门槛。

### 核验和复现

- 新增 [format-hash](../../source/texk/web2c/xetexdir/xetex-format-hash.test)，同桶控制序列在 dump、恢复、继续插入和分组还原后保持正确。转储和加载各取 `hash_extra=0/65536`，覆盖四种组合。新旧引擎均通过。此构建关闭了维护者模式，修改 xetex.am 后首次增量生成未注册新测试。重新运行下列 Automake 和 config.status 后核对实际执行列表，Web2C 95 + 16 + 2 共 113 项通过，无跳过。
- 固定 `SOURCE_DATE_EPOCH=1609459200 FORCE_SOURCE_DATE=1 TZ=UTC LC_ALL=C`，同一目录依次用两版运行 `-ini -etex -progname=xelatex -jobname=xelatex -interaction=nonstopmode -halt-on-error -no-shell-escape xelatex.ini`，生成文件逐字节相同，SHA-256 为 `35508350f311329a08de469d9d569a826c96e6b0abfed6cbe6ec37346f45ed10`。
- [23 项格式边界差分](phase12-hash-faults.json)比较旧版同步与新版预读的退出码、诊断、日志和文件。全部一致。对完整 77 项运行收敛检查，和本机第 9 阶段全量基线比较全部 MATCH。单次全量只用于正确性。

在同一工具链先保存改前引擎为 `$old`，保持驱动可发现。设置 `$fmt` 为私有 xelatex.fmt，`$base` 为本机完整基线，`$out` 为新目录。确保 TEXMFCNF 与构建私有格式时一致。

```bash
(cd source/texk/web2c && automake --foreign Makefile)
(cd build/bangtex-obj/texk/web2c && ./config.status Makefile)
./build.sh --make --parallel
make -C build/bangtex-obj/texk/web2c check
new=$PWD/build/bangtex
taskset -c 6,7 python3 -B benchmarks/profiling/phase3.py off \
  --before "$old" --engine "$new" --format "$fmt" --baseline "$base" \
  --case startup-page --case ieee-paper --case ams-guide --output "$out/ab.json"
python3 -B benchmarks/profiling/phase3_faults.py --before "$old" \
  --engine "$new" --format "$fmt" --output "$out/faults.json"
python3 -B benchmarks/bench.py run --engine "$new" --format "$fmt" \
  --profile full --check-convergence --warmups 0 --repeats 1 --output "$out/full.json"
python3 -B benchmarks/bench.py compare "$base" "$out/full.json"
```
