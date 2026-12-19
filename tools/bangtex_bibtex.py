"""Overlap stock TeX Live's filename index with the preceding TeX pass.

Only optimize a single literal style and exact, local database names. The
real BibTeX reads its aux tree and runs in the project directory every time.
"""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


NAME = rb"[a-z0-9_][a-z0-9_-]*"
LOCAL = re.compile(rb"(?:" + NAME + rb"/)*" + NAME)
COMMAND = re.compile(rb"\\(bibstyle|bibdata|@input)\{([^{}]+)\}")
OVERRIDES = ("BIBINPUTS", "TEXBIB", "BSTINPUTS", "TEXMFDBS", "TEXMFDOTDIR",
             "KPATHSEA_", "TEXMFLOG", "TEXMFOUTPUT", "KPSE_DOT", "LD_PRELOAD", "LD_AUDIT")


def _tools():
    if (not sys.platform.startswith("linux") or not hasattr(os, "sched_getaffinity")
            or len(os.sched_getaffinity(0)) < 2
            or any(key.startswith(OVERRIDES) for key in os.environ)
            or any(not os.path.isabs(p) for p in os.get_exec_path())):
        return None
    bibtex, kpse = shutil.which("bibtex"), shutil.which("kpsewhich")
    if not bibtex or not kpse:
        return None
    # Wrappers, bibtex8, bibtexu and mixed installations may search differently.
    binary, lookup = Path(bibtex).resolve(), Path(kpse).resolve()
    if (binary.name not in ("bibtex", "bibtex.original") or lookup.name != "kpsewhich"
            or binary.parent != lookup.parent):
        return None
    identity = []
    for path in (binary, lookup):
        if not path.is_file():
            return None
        with path.open("rb") as f:
            if f.read(4) != b"\x7fELF":
                return None
            st = os.fstat(f.fileno())
            identity.append((path, st.st_dev, st.st_ino, st.st_ctime_ns))
    if "TEXMFCNF" in os.environ:
        for folder in os.environ["TEXMFCNF"].split(os.pathsep):
            if not re.fullmatch(r"/[A-Za-z0-9_./+-]+", folder) or "//" in folder:
                return None
            config = Path(folder) / "texmf.cnf"
            try:
                st = config.stat()
            except FileNotFoundError:
                continue
            identity.append((config, st.st_dev, st.st_ino, st.st_ctime_ns))
    return str(lookup), identity, dict(os.environ)


def _style(job, stem):
    """Read only the three file-selecting BibTeX aux commands, recursively."""
    if not re.fullmatch(NAME, os.fsencode(stem)):
        return None
    for ext in (".bbl", ".blg"):
        path = job / (stem + ext)
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink > 1)):
            return None
    files = [job / (stem + ".aux")]
    visited = set()
    style = None
    databases = None
    while files:
        path = files.pop()
        if path in visited or len(visited) >= 64 or not path.is_file() or path.is_symlink():
            return None
        visited.add(path)
        if path.stat().st_size > 8 * 1024 * 1024:
            return None
        data = path.read_bytes()
        if b"\x00" in data:
            return None
        for line in data.splitlines():
            if not line.lstrip().startswith((b"\\bibstyle", b"\\bibdata", b"\\@input")):
                continue
            command = COMMAND.fullmatch(line)
            if not command:
                return None
            kind, value = command.groups()
            if kind == b"@input":
                if not value.endswith(b".aux") or not LOCAL.fullmatch(value[:-4]):
                    return None
                files.append(job / os.fsdecode(value))
            elif kind == b"bibstyle":
                if style or not re.fullmatch(NAME, value) or value in (b"q", b"quit"):
                    return None
                style = value
            else:
                if databases:
                    return None
                databases = value.split(b",")
    if not databases or len(databases) != len(set(databases)):
        return None
    for name in databases:
        if not LOCAL.fullmatch(name):
            return None
        source = job / os.fsdecode(name + b".bib")
        if not source.is_file() or source.is_symlink() or not os.access(source, os.R_OK):
            return None
    return style


def _resolve(proc, job, stems):
    styles = {_style(job, stem) for stem in stems}
    if len(styles) != 1 or None in styles:
        return {}
    # Query the same unadorned name as BibTeX. Extensionless or case-folded
    # hits must keep the normal search. Only narrow to a single directory.
    style = styles.pop()
    lines, errors = proc.communicate(style + b"\n", timeout=10)
    paths = lines.splitlines()
    if proc.returncode or errors or len(paths) != 2 or paths[0].split(b":", 1)[0] != b".":
        return {}
    directory, filename = os.path.split(paths[1])
    if (filename != style + b".bst" or not re.fullmatch(rb"[A-Za-z0-9_./+-]+", directory)
            or b"//" in directory or b".." in directory.split(b"/")):
        return {}
    path = job / os.fsdecode(paths[1])
    if (not path.is_file() or path.is_symlink() or not os.access(path, os.R_OK)
            or path.with_suffix("").exists()):
        return {}
    # The style and all databases can now be read directly. Do not touch
    # the environment of TeX, its driver or any later pass.
    return dict(TEXMFDBS=os.devnull, BSTINPUTS=os.fsdecode(directory), BIBINPUTS=".")


@contextmanager
def preload(job, stems):
    """Build ls-R asynchronously, query the style only after TeX has closed its files."""
    overrides = {}
    proc = None
    try:
        try:
            tools = _tools()
            if tools:
                proc = subprocess.Popen(
                    [tools[0], "-progname=bibtex", "-must-exist", "-interactive",
                     "-format=bst", "-var-value=BIBINPUTS"],
                    cwd=job, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except (OSError, RuntimeError):
            pass
        yield overrides
        if proc:
            try:
                if _tools() == tools:
                    overrides.update(_resolve(proc, job, stems))
            except (OSError, RuntimeError, subprocess.SubprocessError):
                pass
    finally:
        if proc:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
