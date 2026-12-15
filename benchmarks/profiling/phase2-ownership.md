# BangTex 单线程执行与资源所有权

本文对应[第二阶段](../../TODO.md)。路径以 [Web2C 源目录](../../source/texk/web2c/)为基准。每一轮 TeX 都是独立进程。解释器、诊断、文件查找及可见副作用保留在该进程的主线程。本阶段只拆分格式字节流和多轮工具的缓存，未修改排版后端的调用方式。

## 一轮编译的边界

| 时机 | 写入者及可变状态 | 首次使用、释放与失效 |
| --- | --- | --- |
| 启动 | `xetexdir/xetexextra.c` 引入 `lib/texmfmp.c` 的 `main`。命令行、环境和 Kpathsea 决定程序名、搜索路径、格式、输出目录及记录器 | WEB 主程序初始化动态表和输入缓冲后选择初始化模式或加载格式。换进程重新初始化，不能跨轮传裸指针 |
| 恢复 | WEB `open_fmt_file` 选择文件，`load_fmt_file` 依次恢复字符串池、`mem`、`eqtb`、哈希、字体和断词表 | 每次先读足字节再转换字节序。WEB 和 `undumpcheckedthings` 做版本和范围检查。还原中途失败就退出本轮，禁止在半恢复的全局表上重放。成功关闭后才处理正文 |
| 取词与执行 | `get_next` 写输入栈、`cur_cs/cur_cmd/cur_chr` 和 `align_state`。`get_x_token`、`expand`、`macro_call`、`back_input` 会进一步修改栈、参数、分组和当前 token | 下一个扫描动作立即读取这些状态。参数插入、列表结束、回退、活动字符、重扫、对齐与错误上下文均依赖当时的栈。组结束由 `unsave` 恢复局部定义，列表耗尽由 `end_token_list` 释放引用 |
| 排版与输出 | `main_control` 建节点，`line_break`、`build_page` 和输出例程依次修改节点及寄存器 | 读盒子、读段落行数、断词重测和复制节点都可能先消费结果。实际 `ship_out` 决定延迟写入时点，丢弃的盒子不写。释放后同一节点地址可重用 |
| 结束 | `final_cleanup` 处理栈、结束条件和可选的 `store_fmt_file`。`close_files_and_terminate` 收尾 XDV、文件和扩展 | 正常路径包含字体管理器终止及关闭写流。致命错误或格式拒绝可跳过部分收尾。进程退出不能恢复已有外部写入，工具不自动重跑 |

## 格式流协议

主线程适配层位于 [bangtex-format-web.c](../../source/texk/web2c/xetexdir/bangtex-format-web.c)，相关入口在 [texmfmp.h](../../source/texk/web2c/texmfmp.h)、[texmfmp.c](../../source/texk/web2c/lib/texmfmp.c) 和 [xetex.ch](../../source/texk/web2c/xetexdir/xetex.ch)。`word_file` 通过变更文件及 `xetex.defines` 映射到 [bangtexformat](../../source/texk/web2c/xetexdir/bangtex-format.h)。其他 Web2C 引擎继续使用原接口。

1. `open_input/open_output` 负责路径选择、记录器和目录缓存失效。`bangtex_format_open` 无条件接管一份尚未读写过的二进制 `FILE *`。复制描述符后立即关闭原 `FILE *`。复制、关闭或分配失败时释放已有资源。`gzdopen` 失败由模块关闭副本，成功后只由 `gzclose` 关闭。缓冲区为 1 MiB，gzip 写入用级别 1，环境变量 `BANGTEX_PLAIN_FMT=1` 选择透明写入。读取由 zlib 识别。
2. `bangtex_format_bytes` 检查元素宽度 1、2、4、8 或 16 字节及非负计数，乘积上限为 `INT_MAX`，零个元素不做 I/O。`do_dump` 在交换内存前检查大小，成功写完后交换回来。`do_undump` 读足后才交换。调用方拥有缓冲区，模块只在调用期间借用。正的短传输继续处理剩余字节，零进展或错误返回失败。失败可能已移动前缀，调用者终止本轮，不能使用部分结果。
3. 正常加载或写入结束时，`w_close` 检查刷新和关闭状态。已由 WEB 拒绝的格式走 `w_discard`，保留第一条错误。读写或检查直接退出时，`atexit` 回收唯一的 `fmtfile`。即使关闭失败也清空句柄，重复清理安全。信号强制终止不保证执行退出回调。
4. [多轮工具](../../tools/bangtex-multipass)仅在给出显式可信格式和私有缓存目录时准备快照。每次调用读取一次源内容，校验一次命中项，同一调用的各轮使用同一路径。只有准备阶段可以警告后改用源文件。引擎仍检查兼容性并恢复字体，不能把缓存命中视为通过检查。缓存替换不会清除其他作业仍在使用的旧版本。

## 后端边界与回归入口

| 资源 | 持有者和失效条件 | 可观测行为 |
| --- | --- | --- |
| 文件搜索、失败与生成 | [openclose.c](../../source/texk/web2c/lib/openclose.c) 使用 `nameoffile`、`fullnameoffile` 和输出目录，Kpathsea 持有进程内目录索引。新输出会调用 `kpse_dir_cache_invalidate_file`。同路径替换、上次未找到或大小写冲突都要求重新考虑当前搜索顺序 | `path-collisions`、`miss-then-create`、`edit-font`、`edit-image`、`recover-write` 及 `-recorder`。不得在后台触发字体生成或改变记录顺序 |
| 字体与映射 | [XeTeX_ext.c](../../source/texk/web2c/xetexdir/XeTeX_ext.c) 的 `bangtex_reload_native_fonts` 从原始 UTF-8 名称、类型和字号重新查找，恢复全局表并还原临时文件名。类型不合释放新引擎。之前已装入的条目不能拿来继续本轮 | `test_native_fmt.py` 检验 OpenType、中文、数学字体、缺字体和替换格式。缓存不会固定外部字体内容 |
| 塑形和度量 | [布局实现](../../source/texk/web2c/xetexdir/XeTeXLayoutInterface.cpp) 中的 `layoutChars` 会重置同一引擎的 HB 缓冲，`deleteLayoutEngine` 销毁它。[字体实例](../../source/texk/web2c/xetexdir/XeTeXFontInst.cpp) 拥有 FT face，字形 advance 缓存随 face 释放。Graphite 迭代、ICU 断行和双向处理也含可变状态 | `measure_native_node` 消费 UTF-16 和字体上下文，把字形数组和度量写入节点。复制节点时深复制字形信息，释放时清空指针。`shaping-isolation`、`feature-reentry`、`rtl-reentry`、`glyph-depth` 检查跨节点污染 |
| 图片、驱动和副作用 | [XeTeX_pic.c](../../source/texk/web2c/xetexdir/XeTeX_pic.c) 的 `find_pic_file` 查路径、读取边界并关闭图片流，PDF 还取决于页码与裁剪框。WEB 紧接着变换四角，最终嵌入由外部驱动完成 | `image-atlas`、`xdv-images`、`recover-image`、`copied-writes`、`output-reentry`。中间 PDF 被读取或驱动有副作用的工作流继续逐轮生成 PDF |

将来若拆分 C++ 后端，接口需在调用方仍持有有效对象时复制完整输入。计算端独占后端上下文，在 C++ 内捕获异常并提供配对释放函数。主线程校验代次并按原次序提交或丢弃结果。现有 C++ 实现尚未按此方式隔离，本阶段没有授予其他线程访问这些对象的权限。
