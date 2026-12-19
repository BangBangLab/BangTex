# 多轮编译与常驻引擎维护指南

命令用法和私有格式的生成步骤见 [INSTALL](../INSTALL)。常驻编译依赖 Linux 的
`fork()`、Unix 域套接字和 inotify。普通多轮编译可以独立运行。

## 一次编译经过哪些模块

1. [bangtex-multipass](bangtex-multipass) 校验参数，在首轮前选定格式和可选套接字。
   它逐轮执行 TeX，按指定顺序调用 BibTeX。常驻进程返回的退出码或终止信号直接传给调用方，避免重复执行同一轮。
2. [bangtex_zygote.py](bangtex_zygote.py) 提供客户端接口，供多轮工具和
   [bangtex-zygote](bangtex-zygote) 共用。`ensure_zygote()` 向管理进程请求匹配的引擎，
   `run_over_socket()` 将编译请求直接发给该引擎。两种通信分别使用单行 JSON 和二进制帧，
   编解码集中在 [bangtex_zygote_protocol.py](bangtex_zygote_protocol.py)。
3. [bangtex_supervisor.py](bangtex_supervisor.py) 管理常驻引擎和导言区快照的生命周期。
   [bangtex_process.py](bangtex_process.py) 负责启动、等待 `READY <pid>` 和失败清理。
   [bangtex_watch.py](bangtex_watch.py) 只报告需要失效的对象，由管理进程决定如何回收。
4. [原生服务端](../source/texk/web2c/xetexdir/bangtex-zygote.c) 在加载格式后等待请求，
   为每个作业派生子进程，处理断连和退出。直接执行引擎时，
   [原生客户端](../source/texk/web2c/xetexdir/bangtex-zygote-client.c) 在 Web2C 初始化前解析连接选项。

## 修改时要保持的约定

- **请求资源**。[原生协议模块](../source/texk/web2c/xetexdir/bangtex-zygote-protocol.h)
  将收到的标准流描述符和载荷交给请求对象，连接套接字由调用方管理。
  父进程在所有路径上调用 `zygote_dispose_request()`，包括接收失败时。
  子进程保留载荷，因为 `argv` 和 `putenv()` 仍引用其中的字符串。
- **环境隔离**。传入请求的 `env`，避免改写管理进程的 `os.environ`。
  引擎启动时固化的环境变量由[原生状态模块](../source/texk/web2c/xetexdir/bangtex-zygote-state.c)
  校验。变更清单时同步更新 Python 的 `IMMUTABLE_ENV_KEYS`，让进程选择与原生校验一致。
- **导言区快照**。[bangtex_preamble.py](bangtex_preamble.py) 的 `prepare()` 返回
  `(PreambleSnapshot, hit)`。使用快照自带的依赖注册监听，重新读取 `current.json` 可能读到其他进程发布的新版本。
  监听不完整时撤销该对象的注册，下次请求重新验证。只需要格式路径时用 `materialize()`。

## 验证改动

在仓库根目录完成首次构建并生成私有格式后，运行以下检查。新增原生源文件时在
[xetex.am](../source/texk/web2c/xetexdir/am/xetex.am) 注册，并按 [构建说明](../AGENTS.md) 重新生成构建文件。

```bash
./build.sh --make --parallel
make -C build/bangtex-obj/texk/web2c check
export BANGTEX_TEST_ENGINE="$PWD/build/bangtex"
export XETEX_TEST_FORMAT="$PWD/build/formats/xelatex.fmt"
python3 -B -m unittest -v benchmarks.test_zygote_tools benchmarks.test_zygote \
  benchmarks.test_multipass benchmarks.test_phase4
```

没有安装 TeX 时可单独运行 `benchmarks.test_zygote_tools`，检查消息边界、启动失败和文件监听。
