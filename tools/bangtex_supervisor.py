"""Manage warm BangTex processes and invalidate their watched inputs."""

from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import subprocess
import time

import bangtex_format_cache
import bangtex_preamble
from bangtex_process import start_zygote, stop_process
from bangtex_watch import InotifyWatcher, fontconfig_watch_dirs, texmf_watch_files
from bangtex_zygote_protocol import immutable_env_subset, receive_json, send_json, shutdown_socket


def _stat_sig(path):
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def _cache_key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


@dataclass
class _Worker:
    sock_path: str
    proc: subprocess.Popen
    fmt: str
    progname: str
    created_at: float = field(default_factory=time.monotonic)
    last_used: float = field(init=False)
    hits: int = 0

    def __post_init__(self):
        self.last_used = self.created_at

    def status(self, key):
        return {
            "key": key[:16], "pid": self.proc.pid, "socket": self.sock_path,
            "fmt": self.fmt, "progname": self.progname, "hits": self.hits,
            "age_sec": round(time.monotonic() - self.created_at, 2),
        }

    def close(self):
        shutdown_socket(self.sock_path, timeout=0.5)
        with suppress(OSError, subprocess.SubprocessError):
            stop_process(self.proc)
        with suppress(OSError):
            os.unlink(self.sock_path)


class ZygoteSupervisor:
    """Serve one private state directory and its set of warm engines."""

    def __init__(self, state_dir, idle_timeout=600, max_workers=8, max_jobs=16):
        self.state_dir = Path(state_dir).resolve()
        self.idle_timeout = max(0, int(idle_timeout))
        self.max_workers = max(1, int(max_workers))
        self.max_jobs = max(1, int(max_jobs))
        self.sock_path = self.state_dir / "supervisor.sock"
        self.pid_path = self.state_dir / "supervisor.pid"
        self.lock_path = self.state_dir / "supervisor.lock"
        self.watcher = InotifyWatcher()
        self.workers = {}
        self.preambles = {}
        self.running = True
        self.last_activity = time.monotonic()

    def _evict_worker(self, key):
        entry = self.workers.pop(key, None)
        if entry is not None:
            self.watcher.remove_owner(("worker", key))
            entry.close()

    def _evict_preamble(self, key):
        self.preambles.pop(key, None)
        self.watcher.remove_owner(("preamble", key))

    def _process_inotify(self):
        for kind, key in self.watcher.drain_invalidated(bangtex_preamble.is_auxiliary):
            if kind == "worker":
                self._evict_worker(key)
            else:
                self._evict_preamble(key)

    def _spawn_worker(self, key, engine, fmt, progname, env):
        if len(self.workers) >= self.max_workers:
            oldest = min(self.workers, key=lambda k: self.workers[k].last_used)
            self._evict_worker(oldest)

        sock_path = self.state_dir / f"w-{key[:16]}.sock"
        sock_path.unlink(missing_ok=True)
        proc = start_zygote(engine, fmt, sock_path, env, progname=progname,
                            max_jobs=self.max_jobs, idle_timeout=self.idle_timeout)
        worker = _Worker(str(sock_path), proc, str(fmt), progname)
        owner = ("worker", key)
        try:
            # Old publication events belong to the previous generation.
            self._process_inotify()
            files = [fmt, engine, *texmf_watch_files(env)]
            if not self.watcher.watch_inputs(owner, files, directories=fontconfig_watch_dirs(env)):
                raise RuntimeError("cannot watch the warm engine's inputs")
            self.workers[key] = worker
            return worker
        except BaseException:
            self.watcher.remove_owner(owner)
            worker.close()
            raise

    def _resolve_preamble(self, req, base, env):
        engine = req["engine"]
        doc = Path(req["doc"]).resolve(strict=True)
        config = Path(req["preamble_config"]).resolve(strict=True)
        cache = Path(req["preamble_cache"]).resolve()
        key = _cache_key(engine, str(base), str(doc), str(config), str(cache),
                         bangtex_preamble.cache_environment(env))
        snapshot = self.preambles.get(key)
        if snapshot is not None:
            if snapshot.matches(doc):
                return snapshot.fmt, True
            self._evict_preamble(key)

        snapshot, hit = bangtex_preamble.prepare(engine, base, doc, config, cache, env=env)
        # Drain renames from publication before installing the new watches.
        self._process_inotify()
        owner = ("preamble", key)
        if self.watcher.watch_inputs(owner, snapshot.files, roots=snapshot.roots,
                                     directories=fontconfig_watch_dirs(env)):
            self.preambles[key] = snapshot
        return snapshot.fmt, hit

    def _ensure(self, req):
        engine = str(Path(req["engine"]).resolve(strict=True))
        fmt = Path(req["fmt"]).resolve(strict=True)
        progname = req.get("progname") or "xelatex"
        env = req.get("env") or {}
        preamble_hit = None
        if req.get("preamble_cache") and req.get("preamble_config") and req.get("doc"):
            fmt, preamble_hit = self._resolve_preamble(req, fmt, env)
        elif req.get("format_cache"):
            fmt = bangtex_format_cache.materialize(fmt, Path(req["format_cache"]))

        key = _cache_key(engine, _stat_sig(engine), str(fmt), _stat_sig(fmt),
                         progname, immutable_env_subset(env))
        entry = self.workers.get(key)
        hit = entry is not None and entry.proc.poll() is None and os.path.exists(entry.sock_path)
        if hit:
            entry.hits += 1
            entry.last_used = time.monotonic()
        else:
            self._evict_worker(key)
            entry = self._spawn_worker(key, engine, fmt, progname, env)
        return {
            "ok": True, "socket": entry.sock_path, "fmt": entry.fmt,
            "worker_pid": entry.proc.pid, "hit": hit, "preamble_hit": preamble_hit,
        }

    def _handle_request(self, req):
        self.last_activity = time.monotonic()
        self._process_inotify()
        for key, worker in list(self.workers.items()):
            if worker.proc.poll() is not None:
                self._evict_worker(key)

        cmd = req.get("cmd")
        if cmd == "ping":
            return {"ok": True, "pid": os.getpid(), "workers": len(self.workers)}
        if cmd == "status":
            return {
                "ok": True, "pid": os.getpid(), "state_dir": str(self.state_dir),
                "workers": [w.status(key) for key, w in self.workers.items()],
                "cached_preambles": len(self.preambles),
            }
        if cmd == "shutdown":
            self.running = False
            return {"ok": True, "pid": os.getpid()}
        if cmd == "ensure":
            return self._ensure(req)
        return {"ok": False, "error": f"unknown command: {cmd}"}

    def _serve_connection(self, srv):
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        with conn:
            conn.settimeout(35.0)
            try:
                req = receive_json(conn, limit=1024 * 1024)
                resp = self._handle_request(req)
            except Exception as exc:
                # A failed document or malformed request must not end the daemon.
                resp = {"ok": False, "error": str(exc)}
            with suppress(OSError):
                send_json(conn, resp)

    @contextmanager
    def _listen(self):
        """Hold the state directory lock until all workers have stopped."""
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.state_dir.chmod(0o700)
        with self.lock_path.open("w") as lock, socket.socket(socket.AF_UNIX) as srv:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("another supervisor already owns this state dir") from exc
            tmp_sock = self.sock_path.with_suffix(f".sock.{os.getpid()}.tmp")
            tmp_sock.unlink(missing_ok=True)
            old_umask = os.umask(0o077)
            try:
                srv.bind(str(tmp_sock))
                tmp_sock.chmod(0o600)
                srv.listen(32)
                tmp_sock.replace(self.sock_path)
            finally:
                os.umask(old_umask)
                tmp_sock.unlink(missing_ok=True)
            try:
                self.pid_path.write_text(f"{os.getpid()}\n")
                yield srv
            finally:
                for key in list(self.workers):
                    self._evict_worker(key)
                self.preambles.clear()
                self.sock_path.unlink(missing_ok=True)
                self.pid_path.unlink(missing_ok=True)

    def _stop(self, _signum, _frame):
        self.running = False

    def serve(self, ready_fd=None):
        try:
            with self._listen() as srv, selectors.DefaultSelector() as selector:
                signal.signal(signal.SIGTERM, self._stop)
                signal.signal(signal.SIGINT, self._stop)
                signal.signal(signal.SIGPIPE, signal.SIG_IGN)
                selector.register(srv, selectors.EVENT_READ)
                selector.register(self.watcher.fd, selectors.EVENT_READ)
                if ready_fd is not None:
                    os.write(ready_fd, f"READY {os.getpid()}\n".encode())
                    os.close(ready_fd)
                    ready_fd = None
                while self.running:
                    timeout = 1.0
                    if self.idle_timeout:
                        remaining = self.idle_timeout - (time.monotonic() - self.last_activity)
                        if remaining <= 0:
                            break
                        timeout = min(timeout, max(0.05, remaining))
                    for key, _ in selector.select(timeout):
                        if key.fileobj is srv:
                            self._serve_connection(srv)
                        else:
                            self._process_inotify()
        finally:
            self.watcher.close()
            if ready_fd is not None:
                os.close(ready_fd)
