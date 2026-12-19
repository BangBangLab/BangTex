"""Start a BangTex supervisor or worker and wait for its readiness pipe."""

import os
from pathlib import Path
import selectors
import subprocess
import tempfile
import time


def stop_process(proc):
    """Reap the child even if it needs to be killed during shutdown."""
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1)


def _wait_ready(fd, pid, timeout):
    expected = f"READY {pid}\n".encode()
    received = bytearray()
    deadline = time.monotonic() + timeout
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while len(received) < len(expected):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                return False
            chunk = os.read(fd, 64)
            if not chunk:
                return False
            received.extend(chunk)
            if not expected.startswith(received):
                return False
    return True


def start_ready_process(argv, ready_option, *, name, timeout, **options):
    """Transfer a live process to the caller only after a complete READY line."""
    # A pipe for stderr could fill before READY or block forever on a timeout.
    with tempfile.TemporaryFile() as errors:
        read_fd, write_fd = os.pipe()
        try:
            try:
                proc = subprocess.Popen(
                    [*argv, f"{ready_option}={write_fd}"], pass_fds=(write_fd,),
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                    **options,
                )
            finally:
                os.close(write_fd)
            try:
                if _wait_ready(read_fd, proc.pid, timeout):
                    return proc
            except BaseException:
                stop_process(proc)
                raise
            stop_process(proc)
            errors.seek(0)
            detail = errors.read(65536).decode(errors="replace").strip()
            raise RuntimeError(f"{name} failed to start: {detail or 'no READY message'}")
        finally:
            os.close(read_fd)


def start_zygote(engine, fmt, sock_path, env, *, progname="xelatex", max_jobs=None, idle_timeout=0):
    """Start the native server in the private directory containing its socket."""
    cmd = [str(engine), f"-progname={progname}", f"-fmt={fmt}", f"-zygote-serve={sock_path}"]
    if max_jobs is not None:
        cmd.append(f"-zygote-max-jobs={max_jobs}")
    if idle_timeout:
        cmd.append(f"-zygote-idle-timeout={idle_timeout}")
    return start_ready_process(cmd, "-zygote-ready-fd", name="zygote", timeout=30,
                               env=env, cwd=Path(sock_path).parent)
