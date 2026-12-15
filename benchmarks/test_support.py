"""Shared helpers and fixtures for the BangTex Python test suite."""

import gzip
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

BENCH_DIR = Path(__file__).resolve().parent
REPO_ROOT = BENCH_DIR.parent
PROFILING_DIR = BENCH_DIR / "profiling"
TOOLS_DIR = REPO_ROOT / "tools"
DEFAULT_TEXMFCNF = "/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c"


def ensure_paths(*extra):
    for path in (BENCH_DIR, PROFILING_DIR, TOOLS_DIR, *extra):
        text = str(path)
        if text not in sys.path:
            sys.path.insert(0, text)


def resolve_engine(env_var="BANGTEX_TEST_ENGINE", default=None, *, required=False):
    """Locate an engine executable while preserving symlink basenames."""
    value = os.environ.get(env_var, default)
    if not value:
        return None
    found = shutil.which(value)
    if not found:
        if env_var in os.environ or required:
            raise FileNotFoundError(value)
        return None
    return Path(os.path.abspath(found))


def resolve_format(env_var="XETEX_TEST_FORMAT", *, fallback_kpsewhich=False):
    fmt = os.environ.get(env_var)
    if not fmt and fallback_kpsewhich:
        proc = subprocess.run(
            ["kpsewhich", "-engine=xetex", "-progname=xelatex", "xelatex.fmt"],
            capture_output=True, text=True, timeout=30,
        )
        fmt = proc.stdout.strip() if proc.returncode == 0 else ""
    return Path(fmt).resolve(strict=True) if fmt else None


def local_texformats(engine, env=None):
    local_fmt = Path(engine).parent / "formats" / "xelatex.fmt"
    if local_fmt.is_file():
        return str(local_fmt.parent) + os.pathsep
    source = os.environ if env is None else env
    return source.get("TEXFORMATS", "")


def run_ini_probe(engine, work, tex_source, cnf_dir=None, *, filename="probe.tex",
                  extra_flags=(), env_overrides=None, clear_env=(), no_pdf=True, timeout=30):
    work = Path(work)
    (work / filename).write_text(tex_source, encoding="ascii")
    env = {**os.environ, "LC_ALL": "C"}
    if cnf_dir is not None:
        env["TEXMFCNF"] = str(cnf_dir)
    for key in clear_env:
        env.pop(key, None)
    if env_overrides:
        env.update(env_overrides)
    cmd = [str(engine), "-ini", "-etex"]
    if no_pdf:
        cmd.append("-no-pdf")
    cmd.extend(["-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error",
                *extra_flags, filename])
    return subprocess.run(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=timeout)


def seed_minimal_format(engine, work, env, jobname, macro_body, *, timeout=60):
    work = Path(work)
    (work / "seed.tex").write_text(
        "\\catcode123=1 \\catcode125=2\n" + macro_body + "\n\\dump\n",
        encoding="ascii",
    )
    subprocess.run(
        [str(engine), "-no-shell-escape", "-no-pdf", "-halt-on-error",
         "-interaction=nonstopmode", "-ini", f"-jobname={jobname}", "seed.tex"],
        cwd=work, env=env, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=timeout, check=True,
    )
    return work / f"{jobname}.fmt"


def corrupt_gzip_crc(data):
    return data[:-8] + bytes([data[-8] ^ 1]) + data[-7:]


def pack_gzip_format(raw):
    return gzip.compress(raw, compresslevel=1, mtime=0)


def corrupt_format_variants(good_gzip_bytes):
    """Build standard corrupted and multi-member format byte variants from a valid gzip .fmt."""
    raw = gzip.decompress(good_gzip_bytes)
    bad_version_raw = raw[:16] + bytes([raw[16] ^ 1]) + raw[17:]
    return {
        "plain": raw,
        "short-plain": raw[:8],
        "short-gzip": good_gzip_bytes[:len(good_gzip_bytes) // 2],
        "bad-header": pack_gzip_format(b"BAD!" + raw[4:]),
        "bad-header-and-crc": corrupt_gzip_crc(pack_gzip_format(b"BAD!" + raw[4:])),
        "bad-header-and-trailer": gzip.compress(b"X2TX-unsupported")[:-4],
        "bad-version-plain": bad_version_raw,
        "bad-version": pack_gzip_format(bad_version_raw),
        "deflate-header": good_gzip_bytes[:2] + b"\0" + good_gzip_bytes[3:],
        "crc": corrupt_gzip_crc(good_gzip_bytes),
        "trailer": good_gzip_bytes[:-6],
        "empty": pack_gzip_format(b""),
        "members": pack_gzip_format(raw[:37]) + pack_gzip_format(b"") + pack_gzip_format(raw[37:]),
        "unused-bad-member": good_gzip_bytes + corrupt_gzip_crc(pack_gzip_format(b"extra")),
    }


class PreambleProjectFixture(unittest.TestCase):
    DOC_TEXT = "\\input{pre.tex}\n\\begin{document}Hello.\\end{document}\n"
    HEADER_BODY = "\\documentclass{article}\n"
    CONFIG_SPEC = {"preamble": "pre.tex", "static": True}

    def setUp(self):
        ensure_paths()
        import bangtex_preamble as pre

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "project"
        self.job.mkdir()
        self.doc = self.job / "main.tex"
        self.doc.write_text(self.DOC_TEXT)
        self.header = self.job / "pre.tex"
        self.header.write_text(pre.GUARD + "\n" + self.HEADER_BODY)
        self.spec = dict(self.CONFIG_SPEC)
        self.config = self.job / "project.json"
        self.config.write_text(json.dumps(self.spec))
        self.cache = self.root / "cache"
