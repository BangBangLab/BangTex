"""Measure one process tree at a time. The benchmark runner targets Unix."""

from dataclasses import dataclass
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time

FIXED_ENV = {"SOURCE_DATE_EPOCH": "1609459200", "FORCE_SOURCE_DATE": "1",
             "TZ": "UTC", "LC_ALL": "C"}
BANGTEX_ENV_VARS = (
    "BANGTEX_FAST_LSR",
    "BANGTEX_EQTB_COW",
    "BANGTEX_FMT_PREFETCH",
    "BANGTEX_PLAIN_FMT",
    "BANGTEX_PREAMBLE_RECORD",
    "BANGTEX_PREAMBLE_AUDIT",
    "XETEX_CACHE_FAILED_TFM",
    "BANGTEX_PROBE_INSTALLED_TFM_ONLY",
    "BANGTEX_ZYGOTE_SOCKET",
    "BANGTEX_ZYGOTE_REQUIRE",
)


def clean_env(overrides=None, *, fixed=False):
    """Return a copy of os.environ with BangTex/XeTeX toggles cleared."""
    env = dict(os.environ)
    for key in BANGTEX_ENV_VARS:
        env.pop(key, None)
    if fixed:
        env.update(FIXED_ENV)
    if overrides:
        for key, value in overrides.items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = str(value)
    return env


def xelatex_cmd(engine, main=None, fmt=None, *, no_pdf=False, ini=False,
                progname="xelatex", extra=()):
    """Build a canonical non-interactive XeLaTeX/BangTex command line."""
    cmd = [str(engine)]
    if ini:
        cmd.append("-ini")
    if progname:
        cmd.append(f"-progname={progname}")
    if fmt is not None:
        cmd.append(f"-fmt={fmt}")
    cmd.extend(["-interaction=nonstopmode", "-file-line-error",
                "-halt-on-error", "-no-shell-escape"])
    if no_pdf:
        cmd.append("-no-pdf")
    cmd.extend(str(arg) for arg in extra)
    if main is not None:
        cmd.append(str(main))
    return cmd


def driver_cmd(stem):
    """Build the canonical xdvipdfmx command for split-mode compilation."""
    return ["xdvipdfmx", "-q", "-E", "-o", f"{stem}.pdf", f"{stem}.xdv"]


class Failure(ValueError):
    def __init__(self, category, message):
        self.category = category
        super().__init__(message)


@dataclass
class Step:
    seconds: float
    user: float
    system: float
    peak_kib: int
    code: int
    output: str


def execute(argv, cwd, timeout, *, expected=0):
    """wait4 gives this job's high-water mark, unlike cumulative RUSAGE_CHILDREN."""
    expired = threading.Event()
    with tempfile.TemporaryFile() as log:
        started = time.perf_counter()
        with subprocess.Popen(argv, cwd=cwd, env={**os.environ, **FIXED_ENV},
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                              start_new_session=True) as proc:
            def stop():
                expired.set()
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            alarm = threading.Timer(timeout, stop)
            alarm.start()
            try:
                _, status, usage = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(status)
                elapsed = time.perf_counter() - started
            finally:
                alarm.cancel()
                alarm.join()
        log.seek(0)
        output = log.read().decode(errors="replace")
    code = proc.returncode
    name = Path(argv[0]).name
    if expired.is_set():
        raise Failure("timeout", f"{name} exceeded {timeout}s\n{output[-1500:]}")
    if code < 0:
        raise Failure("crash", f"{name} died from signal {-code}\n{output[-1500:]}")
    if code != expected:
        raise Failure("unexpected_exit", f"{name} exited {code}, expected {expected}\n{output[-3600:]}")
    peak = usage.ru_maxrss // (1024 if sys.platform == "darwin" else 1)
    return Step(elapsed, usage.ru_utime, usage.ru_stime, peak, code, output)
