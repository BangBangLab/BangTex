"""Persistent BangTex fork() CoW Zygote client, Linux inotify watcher, and supervisor.

Standard library only (uses ctypes on libc for Linux inotify).
"""

import array
import ctypes
import ctypes.util
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

MAGIC_REQ = b"BTZG"
MAGIC_RESP = b"BTZR"
PROTOCOL_VERSION = 1

CMD_RUN = 1
CMD_PING = 2
CMD_SHUTDOWN = 3

RESP_EXITED = 1
RESP_SIGNALED = 2
RESP_REJECT = 3
RESP_ERROR = 4
RESP_PONG = 5

REJECT_REASONS = {
    1: "env_mismatch",
    2: "fmt_mismatch",
    3: "progname_mismatch",
    4: "unsupported_option",
    5: "cwd_error",
    6: "protocol_error",
}

# Must stay in sync with immutable_env_keys[] in source/texk/web2c/xetexdir/bangtex-zygote.c.
IMMUTABLE_ENV_KEYS = (
    "TEXMFCNF",
    "TEXMFDBS",
    "TEXMF",
    "TEXMFDIST",
    "TEXMFMAIN",
    "TEXMFLOCAL",
    "TEXMFHOME",
    "TEXMFVAR",
    "TEXMFCONFIG",
    "TEXMFSYSCONFIG",
    "TEXMFSYSVAR",
    "TEXFORMATS",
    "TEXMFROOT",
    "SELFAUTOLOC",
    "SELFAUTODIR",
    "SELFAUTOPARENT",
    "SELFAUTOGRANDPARENT",
    "BANGTEX_FAST_LSR",
    "BANGTEX_EQTB_COW",
    "BANGTEX_PREAMBLE_RECORD",
    "BANGTEX_PREAMBLE_AUDIT",
    "KPATHSEA_DEBUG",
    "KPATHSEA_DEBUG_OUTPUT",
    "FONTCONFIG_FILE",
    "FONTCONFIG_PATH",
    "FONTCONFIG_SYSROOT",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "HOME",
    "max_print_line",
    "error_line",
    "half_error_line",
    "buf_size",
    "pool_size",
    "main_memory",
    "extra_mem_top",
    "extra_mem_bot",
    "font_mem_size",
    "font_max",
    "hash_extra",
    "trie_size",
    "hyph_size",
    "save_size",
    "stack_size",
    "param_size",
    "nest_size",
    "max_strings",
    "strings_free",
    "string_vacancies",
    "pool_free",
    "expand_depth",
    "max_in_open",
    "dvi_buf_size",
)

# Linux inotify constants.
IN_NONBLOCK = 0x00000800
IN_CLOEXEC = 0x00080000
IN_MODIFY = 0x00000002
IN_ATTRIB = 0x00000004
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_Q_OVERFLOW = 0x00004000
IN_IGNORED = 0x00008000

FILE_EVENT_MASK = (
    IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO
    | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF
)
DIR_MEMBERSHIP_MASK = (
    IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
    | IN_DELETE_SELF | IN_MOVE_SELF
)


def _recv_exact(sock, n):
    chunks = []
    got = 0
    while got < n:
        data = sock.recv(n - got)
        if not data:
            raise EOFError("unexpected EOF from zygote socket")
        chunks.append(data)
        got += len(data)
    return b"".join(chunks)


def _pack_str(s):
    raw = os.fsencode(s)
    return struct.pack("<I", len(raw)) + raw


def run_over_socket(sock_path, argv, cwd=None, env=None,
                    stdin_fd=0, stdout_fd=1, stderr_fd=2,
                    umask_val=0xFFFFFFFF):
    """Execute one compilation request over an active BangTex Zygote socket.

    Returns (resp_kind, resp_code).
    """
    cwd_str = os.fspath(cwd if cwd is not None else os.getcwd())
    env_map = os.environ if env is None else env
    parts = [
        struct.pack("<I", umask_val & 0xFFFFFFFF),
        _pack_str(cwd_str),
        struct.pack("<I", len(argv)),
    ]
    for arg in argv:
        parts.append(_pack_str(arg))
    env_items = [f"{k}={v}" for k, v in env_map.items()]
    parts.append(struct.pack("<I", len(env_items)))
    for item in env_items:
        parts.append(_pack_str(item))
    payload = b"".join(parts)

    hdr = MAGIC_REQ + struct.pack("<III", PROTOCOL_VERSION, CMD_RUN, len(payload))
    fds = array.array("i", [int(stdin_fd), int(stdout_fd), int(stderr_fd)])

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.connect(os.fspath(sock_path))
        sent = sock.sendmsg(
            [hdr],
            [(socket.SOL_SOCKET, socket.SCM_RIGHTS, fds.tobytes())],
        )
        if sent < len(hdr):
            sock.sendall(hdr[sent:])
        sock.sendall(payload)
        resp = _recv_exact(sock, 12)

    if resp[:4] != MAGIC_RESP:
        raise RuntimeError("invalid response magic from zygote")
    return struct.unpack("<II", resp[4:12])


def ping_socket(sock_path, timeout=2.0):
    """Return server PID if reachable, else None."""
    hdr = MAGIC_REQ + struct.pack("<III", PROTOCOL_VERSION, CMD_PING, 0)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(os.fspath(sock_path))
            sock.sendall(hdr)
            resp = _recv_exact(sock, 12)
        if resp[:4] != MAGIC_RESP:
            return None
        kind, code = struct.unpack("<II", resp[4:12])
        return code if kind == RESP_PONG else None
    except OSError:
        return None


def shutdown_socket(sock_path, timeout=2.0):
    """Request graceful shutdown of a BangTex Zygote process."""
    hdr = MAGIC_REQ + struct.pack("<III", PROTOCOL_VERSION, CMD_SHUTDOWN, 0)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(os.fspath(sock_path))
            sock.sendall(hdr)
            resp = _recv_exact(sock, 12)
        if resp[:4] != MAGIC_RESP:
            return False
        kind, _ = struct.unpack("<II", resp[4:12])
        return kind == RESP_PONG
    except OSError:
        return False


def immutable_env_subset(env):
    return [(k, env.get(k)) for k in IMMUTABLE_ENV_KEYS if k in env]


def _stat_sig(path):
    st = os.stat(path)
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


class InotifyWatcher:
    """Pure-stdlib Linux inotify watcher with filename and auxiliary filtering."""

    def __init__(self):
        self._libc = ctypes.CDLL(None, use_errno=True)
        self._libc.inotify_init1.argtypes = [ctypes.c_int]
        self._libc.inotify_init1.restype = ctypes.c_int
        self._libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]
        self._libc.inotify_add_watch.restype = ctypes.c_int
        self._libc.inotify_rm_watch.argtypes = [ctypes.c_int, ctypes.c_int]
        self._libc.inotify_rm_watch.restype = ctypes.c_int

        fd = self._libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        self.fd = fd
        self._path_to_wd = {}
        self._wd_to_path = {}
        # owner -> list of (wd, mode, filter_name)
        # mode: "file" (match exact basename), "dir_all" (any file), "dir_nonaux" (membership non-aux)
        self._wd_rules = {}
        self._owner_wds = {}

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        self._path_to_wd.clear()
        self._wd_to_path.clear()
        self._wd_rules.clear()
        self._owner_wds.clear()

    def _add_dir_watch(self, directory):
        key = os.fspath(directory)
        wd = self._path_to_wd.get(key)
        if wd is not None:
            return wd
        wd = self._libc.inotify_add_watch(self.fd, os.fsencode(key), FILE_EVENT_MASK)
        if wd < 0:
            return None
        self._path_to_wd[key] = wd
        self._wd_to_path[wd] = key
        self._wd_rules.setdefault(wd, set())
        return wd

    def watch_file(self, path, owner):
        p = Path(os.path.normpath(os.fspath(path)))
        parent = p.parent
        if not parent.is_dir():
            return False
        wd = self._add_dir_watch(parent)
        if wd is None:
            return False
        rule = (owner, "file", p.name)
        self._wd_rules[wd].add(rule)
        self._owner_wds.setdefault(owner, set()).add((wd, rule))
        return True

    def watch_dir(self, path, owner, ignore_auxiliary=False):
        p = Path(os.path.normpath(os.fspath(path)))
        if not p.is_dir():
            return False
        wd = self._add_dir_watch(p)
        if wd is None:
            return False
        mode = "dir_nonaux" if ignore_auxiliary else "dir_all"
        rule = (owner, mode, "")
        self._wd_rules[wd].add(rule)
        self._owner_wds.setdefault(owner, set()).add((wd, rule))
        return True

    def remove_owner(self, owner):
        items = self._owner_wds.pop(owner, set())
        for wd, rule in items:
            rules = self._wd_rules.get(wd)
            if rules is not None:
                rules.discard(rule)
                if not rules:
                    self._wd_rules.pop(wd, None)
                    path = self._wd_to_path.pop(wd, None)
                    if path is not None:
                        self._path_to_wd.pop(path, None)
                    self._libc.inotify_rm_watch(self.fd, wd)

    def drain_invalidated(self, is_auxiliary_fn=None):
        """Read all queued inotify events and return set of invalidated owners."""
        invalidated = set()
        overflow = False
        while True:
            try:
                buf = os.read(self.fd, 65536)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    break
                raise
            if not buf:
                break
            offset = 0
            while offset + 16 <= len(buf):
                wd, mask, _cookie, name_len = struct.unpack_from("iIII", buf, offset)
                offset += 16
                raw_name = buf[offset:offset + name_len]
                offset += name_len
                if mask & IN_Q_OVERFLOW:
                    overflow = True
                    continue
                if mask & IN_IGNORED:
                    continue
                name = os.fsdecode(raw_name.rstrip(b"\x00"))
                rules = self._wd_rules.get(wd)
                if not rules:
                    continue
                dir_gone = bool(mask & (IN_DELETE_SELF | IN_MOVE_SELF))
                for owner, mode, target in list(rules):
                    if dir_gone:
                        invalidated.add(owner)
                    elif mode == "file":
                        if name == target:
                            invalidated.add(owner)
                    elif mode == "dir_all":
                        invalidated.add(owner)
                    elif mode == "dir_nonaux":
                        if (mask & DIR_MEMBERSHIP_MASK):
                            if not name or not (is_auxiliary_fn and is_auxiliary_fn(name)):
                                invalidated.add(owner)
        if overflow:
            invalidated.update(self._owner_wds.keys())
        return invalidated


def _fontconfig_watch_dirs(env):
    dirs = [
        Path("/etc/fonts"),
        Path("/etc/fonts/conf.d"),
        Path("/var/cache/fontconfig"),
    ]
    home = env.get("HOME")
    if home:
        h = Path(home)
        dirs.append(h / ".cache" / "fontconfig")
        dirs.append(h / ".config" / "fontconfig")
        dirs.append(h / ".local" / "share" / "fonts")
        dirs.append(h / ".fonts")
    xdg_cache = env.get("XDG_CACHE_HOME")
    if xdg_cache:
        dirs.append(Path(xdg_cache) / "fontconfig")
    xdg_cfg = env.get("XDG_CONFIG_HOME")
    if xdg_cfg:
        dirs.append(Path(xdg_cfg) / "fontconfig")
    fc_path = env.get("FONTCONFIG_PATH")
    if fc_path:
        for part in fc_path.split(os.pathsep):
            if part:
                dirs.append(Path(part))
    fc_file = env.get("FONTCONFIG_FILE")
    if fc_file:
        dirs.append(Path(fc_file).parent)
    result = []
    seen = set()
    for d in dirs:
        try:
            if d.is_dir():
                rd = str(d.resolve())
                if rd not in seen:
                    seen.add(rd)
                    result.append(rd)
        except OSError:
            pass
    return result


def _discover_texmf_watch_files(env):
    """Best-effort one-time discovery of texmf.cnf and ls-R paths for inotify."""
    files = []
    for query in (["kpsewhich", "-all", "texmf.cnf"], ["kpsewhich", "-all", "ls-R"]):
        try:
            out = subprocess.check_output(
                query, env=env, stderr=subprocess.DEVNULL, timeout=5
            ).decode(errors="replace")
            for line in out.splitlines():
                line = line.strip()
                if line and os.path.exists(line):
                    files.append(line)
        except (OSError, subprocess.SubprocessError):
            pass
    return files


class _WorkerEntry:
    def __init__(self, key, sock_path, proc, engine, fmt, progname,
                 fmt_sig, engine_sig, watched_files, watched_dirs):
        self.key = key
        self.sock_path = sock_path
        self.proc = proc
        self.engine = engine
        self.fmt = fmt
        self.progname = progname
        self.fmt_sig = fmt_sig
        self.engine_sig = engine_sig
        self.watched_files = watched_files
        self.watched_dirs = watched_dirs
        self.created_at = time.monotonic()
        self.last_used = self.created_at
        self.hits = 0


class _PreambleEntry:
    def __init__(self, key, fmt_path, header_name, config_path, record):
        self.key = key
        self.fmt_path = fmt_path
        self.header_name = header_name
        self.config_path = config_path
        self.record = record
        self.last_used = time.monotonic()


def _first_statement(doc_path):
    with open(doc_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if "^^" in line:
                return None
            if line and not line.startswith("%"):
                return line
    return None


class ZygoteSupervisor:
    """Background supervisor managing warm BangTex Zygotes with Linux inotify invalidation."""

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
        self._is_auxiliary = None
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from bangtex_preamble import is_auxiliary
            self._is_auxiliary = is_auxiliary
        except ImportError:
            pass

    def _evict_worker(self, key):
        entry = self.workers.pop(key, None)
        if entry is None:
            return
        self.watcher.remove_owner(f"w:{key}")
        shutdown_socket(entry.sock_path, timeout=0.5)
        if entry.proc.poll() is None:
            try:
                entry.proc.terminate()
                entry.proc.wait(timeout=2.0)
            except (OSError, subprocess.SubprocessError):
                try:
                    entry.proc.kill()
                    entry.proc.wait(timeout=1.0)
                except (OSError, subprocess.SubprocessError):
                    pass
        try:
            os.unlink(entry.sock_path)
        except OSError:
            pass

    def _evict_preamble(self, key):
        entry = self.preambles.pop(key, None)
        if entry is None:
            return
        self.watcher.remove_owner(f"p:{key}")

    def _process_inotify(self):
        invalidated = self.watcher.drain_invalidated(self._is_auxiliary)
        for owner in invalidated:
            if owner.startswith("w:"):
                self._evict_worker(owner[2:])
            elif owner.startswith("p:"):
                self._evict_preamble(owner[2:])

    def _prune_dead_workers(self):
        dead = [k for k, w in self.workers.items() if w.proc.poll() is not None]
        for k in dead:
            self._evict_worker(k)

    def _evict_lru_if_full(self):
        while len(self.workers) >= self.max_workers:
            oldest = min(self.workers.values(), key=lambda w: w.last_used)
            self._evict_worker(oldest.key)

    def _spawn_worker(self, key, engine, fmt, progname, env):
        self._evict_lru_if_full()
        sock_path = self.state_dir / f"w-{key[:16]}.sock"
        try:
            os.unlink(sock_path)
        except OSError:
            pass

        r_fd, w_fd = os.pipe()
        os.set_inheritable(w_fd, True)
        cmd = [
            str(engine),
            f"-progname={progname}",
            f"-fmt={fmt}",
            f"-zygote-serve={sock_path}",
            f"-zygote-ready-fd={w_fd}",
            f"-zygote-max-jobs={self.max_jobs}",
        ]
        if self.idle_timeout > 0:
            cmd.append(f"-zygote-idle-timeout={self.idle_timeout}")

        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=str(self.state_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            pass_fds=(w_fd,),
            close_fds=True,
        )
        os.close(w_fd)
        ready_data = b""
        try:
            sel = selectors.DefaultSelector()
            sel.register(r_fd, selectors.EVENT_READ)
            deadline = time.monotonic() + 30.0
            while time.monotonic() < deadline:
                rem = max(0.0, deadline - time.monotonic())
                events = sel.select(timeout=rem)
                if not events:
                    break
                chunk = os.read(r_fd, 64)
                if not chunk:
                    break
                ready_data += chunk
                if b"\n" in ready_data:
                    break
            sel.close()
        finally:
            os.close(r_fd)

        if not ready_data.startswith(b"READY "):
            err = b""
            try:
                if proc.stderr:
                    err = proc.stderr.read()
            except OSError:
                pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.SubprocessError:
                    proc.kill()
            raise RuntimeError(f"zygote failed to start: {err.decode(errors='replace').strip()}")

        if proc.stderr:
            proc.stderr.close()

        # Drain any inotify events queued before this worker loaded its format
        # (for example, publish() renaming the new fmt into an already-watched
        # cache slot directory) so the new worker is never evicted by its own birth.
        self._process_inotify()

        fmt_sig = _stat_sig(fmt)
        engine_sig = _stat_sig(engine)
        watched_files = [str(fmt), str(engine)] + _discover_texmf_watch_files(env)
        watched_dirs = _fontconfig_watch_dirs(env)
        owner = f"w:{key}"
        for fpath in watched_files:
            self.watcher.watch_file(fpath, owner)
        for dpath in watched_dirs:
            self.watcher.watch_dir(dpath, owner, ignore_auxiliary=False)

        entry = _WorkerEntry(
            key=key,
            sock_path=str(sock_path),
            proc=proc,
            engine=str(engine),
            fmt=str(fmt),
            progname=progname,
            fmt_sig=fmt_sig,
            engine_sig=engine_sig,
            watched_files=watched_files,
            watched_dirs=watched_dirs,
        )
        self.workers[key] = entry
        return entry

    def _resolve_preamble(self, req):
        """Resolve and cache static preamble .fmt with inotify invalidation."""
        engine = req["engine"]
        base_fmt = Path(req["fmt"]).resolve(strict=True)
        doc = Path(req["doc"]).resolve(strict=True)
        config = Path(req["preamble_config"]).resolve(strict=True)
        cache_dir = Path(req["preamble_cache"]).resolve()
        env = req["env"]
        imm = immutable_env_subset(env)
        pkey = hashlib.sha256(json.dumps(
            [str(engine), str(base_fmt), str(doc), str(config), str(cache_dir),
             imm, env.get("TEXINPUTS")],
            sort_keys=True,
        ).encode()).hexdigest()

        entry = self.preambles.get(pkey)
        if entry is not None:
            # Verify line 1 of main document still loads the configured preamble
            # without scanning or hashing the document body or calling fc-list.
            try:
                expected = r"\input{" + entry.header_name + "}"
                if (_first_statement(doc) == expected
                        and os.path.isfile(entry.fmt_path)
                        and not any(os.path.lexists(m) for m in entry.record.get("missing", []))):
                    entry.last_used = time.monotonic()
                    return Path(entry.fmt_path), True
            except OSError:
                pass
            self._evict_preamble(pkey)

        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import bangtex_preamble
        saved_env = os.environ.copy()
        try:
            os.environ.clear()
            os.environ.update(env)
            fmt_path, hit = bangtex_preamble.materialize(
                engine, base_fmt, doc, config, cache_dir
            )
            header_name, declared, _label = bangtex_preamble.configuration(doc, config)
            # Load published record for exact watched inputs & search_roots.
            rec_path = fmt_path.parent / "current.json"
            record = json.loads(rec_path.read_bytes())["record"]
        finally:
            os.environ.clear()
            os.environ.update(saved_env)

        # Drain inotify events emitted by materialize()/publish() before
        # installing watches for this newly materialized preamble entry.
        self._process_inotify()

        owner = f"p:{pkey}"
        self.watcher.watch_file(str(base_fmt), owner)
        self.watcher.watch_file(str(config), owner)
        self.watcher.watch_file(str(fmt_path), owner)
        self.watcher.watch_file(str(engine), owner)
        for dep in declared:
            self.watcher.watch_file(str(doc.parent / dep), owner)
        for inp in record.get("inputs", {}):
            self.watcher.watch_file(inp, owner)
        for root_dir, recursive in record.get("roots", []):
            root_path = Path(root_dir)
            if root_path.is_dir():
                self.watcher.watch_dir(str(root_path), owner, ignore_auxiliary=True)
                if recursive:
                    for dirpath, _dirnames, _filenames in os.walk(root_path):
                        self.watcher.watch_dir(dirpath, owner, ignore_auxiliary=True)
        for fc_dir in _fontconfig_watch_dirs(env):
            self.watcher.watch_dir(fc_dir, owner, ignore_auxiliary=False)

        self.preambles[pkey] = _PreambleEntry(
            key=pkey,
            fmt_path=str(fmt_path),
            header_name=header_name,
            config_path=str(config),
            record=record,
        )
        return fmt_path, hit

    def _handle_request(self, req):
        self.last_activity = time.monotonic()
        self._process_inotify()
        self._prune_dead_workers()

        cmd = req.get("cmd")
        if cmd == "ping":
            return {"ok": True, "pid": os.getpid(), "workers": len(self.workers)}

        if cmd == "status":
            workers = []
            for w in self.workers.values():
                workers.append({
                    "key": w.key[:16],
                    "pid": w.proc.pid,
                    "socket": w.sock_path,
                    "fmt": w.fmt,
                    "progname": w.progname,
                    "hits": w.hits,
                    "age_sec": round(time.monotonic() - w.created_at, 2),
                })
            return {
                "ok": True,
                "pid": os.getpid(),
                "state_dir": str(self.state_dir),
                "workers": workers,
                "cached_preambles": len(self.preambles),
            }

        if cmd == "shutdown":
            self.running = False
            return {"ok": True, "pid": os.getpid()}

        if cmd == "ensure":
            engine = str(Path(req["engine"]).resolve(strict=True))
            fmt = Path(req["fmt"]).resolve(strict=True)
            progname = req.get("progname") or "xelatex"
            env = req.get("env") or {}
            preamble_hit = None

            if req.get("preamble_cache") and req.get("preamble_config") and req.get("doc"):
                fmt, preamble_hit = self._resolve_preamble(req)
            elif req.get("format_cache"):
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                from bangtex_format_cache import materialize as cache_fmt
                fmt = cache_fmt(fmt, Path(req["format_cache"]))

            fmt_sig = _stat_sig(fmt)
            engine_sig = _stat_sig(engine)
            imm = immutable_env_subset(env)
            wkey = hashlib.sha256(json.dumps(
                [engine, engine_sig, str(fmt), fmt_sig, progname, imm],
                sort_keys=True,
            ).encode()).hexdigest()

            entry = self.workers.get(wkey)
            if entry is not None:
                if (entry.proc.poll() is None
                        and os.path.exists(entry.sock_path)
                        and entry.fmt_sig == fmt_sig
                        and entry.engine_sig == engine_sig):
                    entry.hits += 1
                    entry.last_used = time.monotonic()
                    return {
                        "ok": True,
                        "socket": entry.sock_path,
                        "fmt": str(fmt),
                        "worker_pid": entry.proc.pid,
                        "hit": True,
                        "preamble_hit": preamble_hit,
                    }
                self._evict_worker(wkey)

            entry = self._spawn_worker(wkey, engine, fmt, progname, env)
            return {
                "ok": True,
                "socket": entry.sock_path,
                "fmt": str(fmt),
                "worker_pid": entry.proc.pid,
                "hit": False,
                "preamble_hit": preamble_hit,
            }

        return {"ok": False, "error": f"unknown command: {cmd}"}

    def serve(self, ready_fd=None):
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.state_dir, 0o700)

        lock_file = open(self.lock_path, "w")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            lock_file.close()
            raise RuntimeError("another supervisor already owns this state dir")

        tmp_sock = str(self.sock_path) + f".{os.getpid()}.tmp"
        try:
            os.unlink(tmp_sock)
        except OSError:
            pass

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old_umask = os.umask(0o077)
        try:
            srv.bind(tmp_sock)
            os.chmod(tmp_sock, 0o600)
            srv.listen(32)
            os.replace(tmp_sock, self.sock_path)
        finally:
            os.umask(old_umask)

        self.pid_path.write_text(f"{os.getpid()}\n")

        def _handle_stop(_signum, _frame):
            self.running = False

        signal.signal(signal.SIGTERM, _handle_stop)
        signal.signal(signal.SIGINT, _handle_stop)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)

        if ready_fd is not None:
            try:
                os.write(ready_fd, f"READY {os.getpid()}\n".encode())
            finally:
                os.close(ready_fd)

        sel = selectors.DefaultSelector()
        sel.register(srv, selectors.EVENT_READ, data="accept")
        sel.register(self.watcher.fd, selectors.EVENT_READ, data="inotify")

        try:
            while self.running:
                timeout = 1.0
                if self.idle_timeout > 0:
                    elapsed = time.monotonic() - self.last_activity
                    if elapsed >= self.idle_timeout:
                        break
                    timeout = min(timeout, max(0.05, self.idle_timeout - elapsed))

                events = sel.select(timeout=timeout)
                for key, _mask in events:
                    if key.data == "inotify":
                        self._process_inotify()
                    elif key.data == "accept":
                        try:
                            conn, _ = srv.accept()
                        except OSError:
                            continue
                        with conn:
                            conn.settimeout(35.0)
                            try:
                                buf = b""
                                while b"\n" not in buf and len(buf) < 1024 * 1024:
                                    chunk = conn.recv(65536)
                                    if not chunk:
                                        break
                                    buf += chunk
                                if buf:
                                    line = buf.split(b"\n", 1)[0]
                                    req = json.loads(line.decode("utf-8"))
                                    resp = self._handle_request(req)
                                else:
                                    resp = {"ok": False, "error": "empty request"}
                            except Exception as exc:
                                resp = {"ok": False, "error": str(exc)}
                            try:
                                conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                            except OSError:
                                pass
        finally:
            sel.close()
            for wkey in list(self.workers.keys()):
                self._evict_worker(wkey)
            for pkey in list(self.preambles.keys()):
                self._evict_preamble(pkey)
            self.watcher.close()
            srv.close()
            try:
                os.unlink(self.sock_path)
            except OSError:
                pass
            try:
                os.unlink(self.pid_path)
            except OSError:
                pass
            lock_file.close()


def _rpc(state_dir, payload, timeout=60.0):
    sock_path = Path(state_dir).resolve() / "supervisor.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(sock_path))
        sock.sendall((json.dumps(payload) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
    if not buf:
        raise EOFError("supervisor closed connection without response")
    return json.loads(buf.split(b"\n", 1)[0].decode("utf-8"))


def ensure_supervisor(state_dir, idle_timeout=600, max_workers=8, max_jobs=16):
    """Ensure a background ZygoteSupervisor is running for state_dir."""
    state_dir = Path(state_dir).resolve()
    try:
        resp = _rpc(state_dir, {"cmd": "ping"}, timeout=2.0)
        if resp.get("ok"):
            return resp["pid"]
    except OSError:
        pass

    state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)

    r_fd, w_fd = os.pipe()
    os.set_inheritable(w_fd, True)
    proc = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--serve-supervisor",
            str(state_dir),
            "--ready-fd",
            str(w_fd),
            "--idle-timeout",
            str(idle_timeout),
            "--max-workers",
            str(max_workers),
            "--max-jobs",
            str(max_jobs),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        pass_fds=(w_fd,),
        start_new_session=True,
        close_fds=True,
    )
    os.close(w_fd)
    ready = b""
    try:
        sel = selectors.DefaultSelector()
        sel.register(r_fd, selectors.EVENT_READ)
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            events = sel.select(timeout=max(0.0, deadline - time.monotonic()))
            if not events:
                break
            chunk = os.read(r_fd, 64)
            if not chunk:
                break
            ready += chunk
            if b"\n" in ready:
                break
        sel.close()
    finally:
        os.close(r_fd)

    if ready.startswith(b"READY "):
        if proc.stderr:
            proc.stderr.close()
        # Intentional detached background daemon; prevent Popen.__del__ ResourceWarning.
        proc.returncode = 0
        return int(ready.split()[1])

    # Another process may have raced us and started the supervisor; retry ping.
    try:
        resp = _rpc(state_dir, {"cmd": "ping"}, timeout=2.0)
        if resp.get("ok"):
            if proc.stderr:
                proc.stderr.close()
            proc.returncode = 0
            return resp["pid"]
    except OSError:
        pass

    err = proc.stderr.read().decode(errors="replace").strip() if proc.stderr else ""
    raise RuntimeError(f"failed to start zygote supervisor: {err}")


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
