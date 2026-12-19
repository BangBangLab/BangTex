"""BangTex worker binary protocol and supervisor JSON framing."""

import array
import json
import os
import socket
import struct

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

# Must stay in sync with immutable_env_keys[] in source/texk/web2c/xetexdir/bangtex-zygote-state.c.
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


_HEADER = struct.Struct("<4sIII")
_RESPONSE = struct.Struct("<4sII")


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


def _exchange(sock_path, command, payload=b"", fds=None, timeout=None):
    header = _HEADER.pack(MAGIC_REQ, PROTOCOL_VERSION, command, len(payload))
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(os.fspath(sock_path))
        if fds is not None:
            rights = array.array("i", map(int, fds))
            sent = sock.sendmsg([header], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)])
            header = header[sent:]
        if header:
            sock.sendall(header)
        if payload:
            sock.sendall(payload)
        magic, kind, code = _RESPONSE.unpack(_recv_exact(sock, _RESPONSE.size))
    if magic != MAGIC_RESP:
        raise RuntimeError("invalid response magic from zygote")
    return kind, code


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
    return _exchange(sock_path, CMD_RUN, payload, (stdin_fd, stdout_fd, stderr_fd))


def _control(sock_path, command, timeout):
    try:
        kind, code = _exchange(sock_path, command, timeout=timeout)
        return code if kind == RESP_PONG else None
    except (OSError, EOFError, RuntimeError):
        return None


def ping_socket(sock_path, timeout=2.0):
    """Return server PID if reachable, else None."""
    return _control(sock_path, CMD_PING, timeout)


def shutdown_socket(sock_path, timeout=2.0):
    """Request graceful shutdown of a BangTex Zygote process."""
    return _control(sock_path, CMD_SHUTDOWN, timeout) is not None


def immutable_env_subset(env):
    return [(k, env.get(k)) for k in IMMUTABLE_ENV_KEYS if k in env]


def send_json(sock, message):
    sock.sendall((json.dumps(message) + "\n").encode("utf-8"))


def receive_json(sock, *, limit=None):
    """Read the single JSON line sent on a supervisor connection."""
    buf = bytearray()
    while True:
        chunk = sock.recv(65536)
        line, end, _ = chunk.partition(b"\n")
        buf.extend(line)
        if limit is not None and len(buf) > limit:
            raise ValueError("supervisor message too large")
        if end or not chunk:
            break
    if not buf:
        raise EOFError("empty supervisor message")
    return json.loads(buf.decode("utf-8"))
