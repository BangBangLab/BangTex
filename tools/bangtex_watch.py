"""Linux inotify watches shared by warm engines and preamble snapshots."""

import ctypes
import os
from pathlib import Path
import struct
import subprocess

# Linux inotify constants.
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
IN_ONLYDIR = 0x01000000
IN_ISDIR = 0x40000000

FILE_EVENT_MASK = (
    IN_MODIFY | IN_ATTRIB | IN_CLOSE_WRITE | IN_MOVED_FROM | IN_MOVED_TO
    | IN_CREATE | IN_DELETE | IN_DELETE_SELF | IN_MOVE_SELF
)
DIR_MEMBERSHIP_MASK = (
    IN_MOVED_FROM | IN_MOVED_TO | IN_CREATE | IN_DELETE
    | IN_DELETE_SELF | IN_MOVE_SELF
)


_EVENT = struct.Struct("iIII")


def _events(buf):
    """Decode the records from one inotify read, including padded names."""
    offset = 0
    while offset < len(buf):
        wd, mask, _cookie, length = _EVENT.unpack_from(buf, offset)
        offset += _EVENT.size
        name = buf[offset:offset + length].rstrip(b"\x00")
        offset += length
        yield wd, mask, os.fsdecode(name)


def _matches(mode, target, mask, name, is_auxiliary):
    if mask & (IN_DELETE_SELF | IN_MOVE_SELF | IN_IGNORED):
        return True
    if mode == "file":
        return name == target
    if mode == "dir_all":
        return True
    if not mask & DIR_MEMBERSHIP_MASK:
        return False
    return bool(mask & IN_ISDIR) or not (name and is_auxiliary and is_auxiliary(name))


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

        fd = self._libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if fd < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err))
        self.fd = fd
        # Each watched directory can serve multiple files and owners.
        # mode: "file" (match exact basename), "dir_all" (any file), "dir_nonaux" (membership non-aux)
        self._wd_rules = {}
        self._owner_wds = {}

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        self._wd_rules.clear()
        self._owner_wds.clear()

    def _watch(self, directory, rule):
        # The kernel returns the same descriptor for aliases of one directory.
        # Use its identity directly so a retargeted symlink cannot hit a path cache.
        wd = self._libc.inotify_add_watch(self.fd, os.fsencode(directory),
                                          FILE_EVENT_MASK | IN_ONLYDIR)
        if wd < 0:
            return None
        self._wd_rules.setdefault(wd, set()).add(rule)
        owner, _, _ = rule
        self._owner_wds.setdefault(owner, set()).add((wd, rule))
        return wd

    def watch_file(self, path, owner):
        path = Path(os.path.normpath(path))
        return self._watch(path.parent, (owner, "file", path.name)) is not None

    def watch_dir(self, path, owner, ignore_auxiliary=False):
        mode = "dir_nonaux" if ignore_auxiliary else "dir_all"
        return self._watch(path, (owner, mode, "")) is not None

    def _watch_search_root(self, path, recursive, owner):
        if not os.path.isdir(path):
            # Watch the first missing path component for newly created inputs.
            missing = Path(path)
            while missing.parent != missing and not missing.parent.is_dir():
                missing = missing.parent
            return self.watch_file(missing, owner)
        # Follow directory symlinks as directory_state() does. Walk each inode
        # once, even when several search paths lead back to the same directory.
        pending = [path]
        visited = set()
        while pending:
            directory = pending.pop()
            wd = self._watch(directory, (owner, "dir_nonaux", ""))
            if wd is None:
                return False
            if recursive and wd not in visited:
                visited.add(wd)
                with os.scandir(directory) as entries:
                    pending.extend(entry.path for entry in entries if entry.is_dir())
        return True

    def watch_inputs(self, owner, files, roots=(), directories=()):
        """Install one complete set of watches or roll back this owner."""
        complete = False
        try:
            for path in files:
                if not self.watch_file(path, owner):
                    return False
                # Fontconfig and TeX trees often link to files in another
                # directory. Watch both link replacement and target edits.
                if os.path.islink(path) and not self.watch_file(os.path.realpath(path), owner):
                    return False
            for path, recursive in roots:
                if not self._watch_search_root(path, recursive, owner):
                    return False
            for path in directories:
                if not self.watch_dir(path, owner):
                    return False
            complete = True
            return True
        except OSError:
            return False
        finally:
            if not complete:
                self.remove_owner(owner)

    def remove_owner(self, owner):
        items = self._owner_wds.pop(owner, set())
        for wd, rule in items:
            rules = self._wd_rules.get(wd)
            if rules is not None:
                rules.discard(rule)
                if not rules:
                    self._wd_rules.pop(wd, None)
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
            if not buf:
                break
            for wd, mask, name in _events(buf):
                if mask & IN_Q_OVERFLOW:
                    overflow = True
                    continue
                for owner, mode, target in self._wd_rules.get(wd, ()):
                    if _matches(mode, target, mask, name, is_auxiliary_fn):
                        invalidated.add(owner)
        if overflow:
            invalidated.update(self._owner_wds.keys())
        return invalidated


def fontconfig_watch_dirs(env):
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


def texmf_watch_files(env):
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
