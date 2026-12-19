"""Public BangTex Zygote client and supervisor entry point."""

import os
from pathlib import Path
import socket
import sys
import threading

from bangtex_process import start_ready_process
from bangtex_zygote_protocol import (
    CMD_PING, CMD_RUN, CMD_SHUTDOWN, IMMUTABLE_ENV_KEYS, MAGIC_REQ, MAGIC_RESP,
    PROTOCOL_VERSION, REJECT_REASONS, RESP_ERROR, RESP_EXITED, RESP_PONG,
    RESP_REJECT, RESP_SIGNALED, immutable_env_subset, ping_socket,
    receive_json, run_over_socket, send_json, shutdown_socket,
)


def __getattr__(name):
    # Keep the original imports available without loading the Linux server,
    # file watcher and preamble compiler in every short-lived client.
    if name == "ZygoteSupervisor":
        from bangtex_supervisor import ZygoteSupervisor
        return ZygoteSupervisor
    if name == "InotifyWatcher":
        from bangtex_watch import InotifyWatcher
        return InotifyWatcher
    raise AttributeError(name)


def _rpc(state_dir, payload, timeout=60.0):
    sock_path = Path(state_dir).resolve() / "supervisor.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(sock_path))
        send_json(sock, payload)
        return receive_json(sock)


def _supervisor_pid(state_dir):
    try:
        resp = _rpc(state_dir, {"cmd": "ping"}, timeout=2.0)
        if resp.get("ok"):
            return resp["pid"]
    except (OSError, EOFError):
        pass
    return None


def ensure_supervisor(state_dir, idle_timeout=600, max_workers=8, max_jobs=16):
    """Ensure a background ZygoteSupervisor is running for state_dir."""
    state_dir = Path(state_dir).resolve()
    pid = _supervisor_pid(state_dir)
    if pid is not None:
        return pid

    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_dir.chmod(0o700)
    cmd = [
        sys.executable, str(Path(__file__).resolve()), "--serve-supervisor", str(state_dir),
        "--idle-timeout", str(idle_timeout), "--max-workers", str(max_workers),
        "--max-jobs", str(max_jobs),
    ]
    try:
        proc = start_ready_process(cmd, "--ready-fd", name="zygote supervisor",
                                   timeout=10, start_new_session=True)
    except RuntimeError:
        # Another client may have won the state directory lock.
        pid = _supervisor_pid(state_dir)
        if pid is not None:
            return pid
        raise
    # A long-running editor should reap its daemon when it eventually stops.
    threading.Thread(target=proc.wait, daemon=True).start()
    return proc.pid


def ensure_zygote(state_dir, engine, fmt, progname="xelatex", env=None,
                  format_cache=None, preamble_cache=None, preamble_config=None,
                  doc=None, idle_timeout=600, max_workers=8, max_jobs=16):
    """Ensure a warm, inotify-verified Zygote worker exists and return its info dict."""
    ensure_supervisor(state_dir, idle_timeout=idle_timeout,
                      max_workers=max_workers, max_jobs=max_jobs)
    payload = {
        "cmd": "ensure",
        "engine": str(Path(engine).absolute()),
        "fmt": str(Path(fmt).resolve(strict=True)),
        "progname": progname,
        "env": dict(os.environ if env is None else env),
    }
    if format_cache is not None:
        payload["format_cache"] = str(Path(format_cache).resolve())
    if preamble_cache is not None and preamble_config is not None and doc is not None:
        payload["preamble_cache"] = str(Path(preamble_cache).resolve())
        payload["preamble_config"] = str(Path(preamble_config).resolve(strict=True))
        payload["doc"] = str(Path(doc).resolve(strict=True))
    resp = _rpc(state_dir, payload, timeout=180.0)
    if not resp.get("ok"):
        raise RuntimeError(resp.get("error", "supervisor ensure failed"))
    return resp


def supervisor_status(state_dir):
    return _rpc(state_dir, {"cmd": "status"}, timeout=5.0)


def stop_supervisor(state_dir):
    try:
        return _rpc(state_dir, {"cmd": "shutdown"}, timeout=5.0)
    except OSError:
        return {"ok": True, "already_stopped": True}


def _main():
    import argparse
    from bangtex_supervisor import ZygoteSupervisor

    parser = argparse.ArgumentParser()
    parser.add_argument("--serve-supervisor", required=True)
    parser.add_argument("--ready-fd", type=int, default=None)
    parser.add_argument("--idle-timeout", type=int, default=600)
    parser.add_argument("--max-workers", type=int, default=8)
    parser.add_argument("--max-jobs", type=int, default=16)
    args = parser.parse_args()
    sup = ZygoteSupervisor(
        args.serve_supervisor,
        idle_timeout=args.idle_timeout,
        max_workers=args.max_workers,
        max_jobs=args.max_jobs,
    )
    sup.serve(ready_fd=args.ready_fd)


if __name__ == "__main__":
    _main()
