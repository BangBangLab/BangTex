"""Start stock xdvipdfmx before the first shipout on a trusted Linux job."""

import os
import socket
import sys


def _relay():
    # Invoked by BangTex's popen exactly where it would start xdvipdfmx.
    # TeX sees a regular pipe and waits for the actual driver via pclose.
    endpoint, expected, driver, *args = sys.argv[1:]
    if args[-2:] != ["-o", expected]:
        os.execv(driver, [driver, *args])
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.connect(endpoint)
        _, writers, _, _ = socket.recv_fds(conn, 1, 1)
        if not writers:
            return 1
        short_write = False
        with os.fdopen(writers[0], "wb", buffering=0) as out:
            try:
                while os.splice(0, out.fileno(), 1 << 20):
                    pass
            except BrokenPipeError:
                short_write = True
                # Collect the driver's exit status even after an early failure.
                while os.read(0, 65536):
                    pass
        status = conn.recv(1)
        return (status[0] if status else 1) or int(short_write)


if __name__ == "__main__":
    sys.exit(_relay())


import contextlib
from pathlib import Path
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import threading


def supported(engine, doc):
    """Avoid CPU contention, nonstandard drivers and ambiguous TeX job names."""
    if not (sys.platform.startswith("linux") and hasattr(os, "splice")
            and hasattr(socket, "send_fds") and os.path.isfile("/usr/bin/env")
            and re.fullmatch(r"[\w][\w.-]*", doc.stem)):
        return False
    try:
        if len(os.sched_getaffinity(0)) < 2:
            return False
        driver = Path(engine).resolve().with_name("xdvipdfmx")
        installed = shutil.which("xdvipdfmx")
        if not installed or not driver.is_file() or not driver.samefile(installed):
            return False
        # Stock TeX Live reads from stdin before opening its output. A wrapper
        # could truncate the old PDF even in a job that never ships a page.
        with driver.open("rb") as f:
            return f.read(4) == b"\x7fELF"
    except (OSError, ValueError):
        return False


def _interrupt(signum, frame):
    raise SystemExit(128 + signum)


@contextlib.contextmanager
def prestart(argv, doc, compression):
    """Replace the PDF command only after successful setup. Never retry TeX."""
    driver = Path(argv[0]).resolve().with_name("xdvipdfmx")
    output = doc.stem + ".pdf"
    flags = ["-q", "-E"]
    if compression is not None:
        flags.extend(["-z", str(compression)])

    with contextlib.ExitStack() as stack:
        proc = None
        worker = None
        status = None

        def handoff():
            nonlocal status
            try:
                conn, _ = server.accept()
            except OSError:  # shutdown without shipout
                return
            # There is only one driver per pass. Refuse a second connection
            # immediately instead of leaving it waiting on the listen queue.
            server.close()
            with conn:
                try:
                    socket.send_fds(conn, [b"\0"], [proc.stdin.fileno()])
                    proc.stdin.close()
                    code = proc.wait()
                    status = code if code >= 0 else 128 - code
                    for stream, target in ((stdout, sys.stdout), (stderr, sys.stderr)):
                        stream.seek(0)
                        shutil.copyfileobj(stream, target.buffer)
                        target.buffer.flush()
                    conn.sendall(bytes([status]))
                except OSError:
                    status = 1

        def cleanup():
            # Keep the driver's stdin open until it is dead on no-page jobs.
            # An EOF here would make it try to parse a nonexistent document.
            with contextlib.suppress(OSError):
                server.shutdown(socket.SHUT_RDWR)
            if proc is not None and proc.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            if worker is not None and worker.ident is not None:
                worker.join()
            if proc is not None:
                proc.stdin.close()

        try:
            tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix="bt-pdf-", dir="/tmp"))
            endpoint = os.path.join(tmp, "driver")
            server = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
            server.bind(endpoint)
            server.listen(1)
            stdout = stack.enter_context(tempfile.TemporaryFile())
            stderr = stack.enter_context(tempfile.TemporaryFile())
            for sig in (signal.SIGTERM, signal.SIGHUP):
                if signal.getsignal(sig) != signal.SIG_IGN:
                    previous = signal.signal(sig, _interrupt)
                    stack.callback(signal.signal, sig, previous)
            stack.callback(cleanup)
            proc = subprocess.Popen([str(driver), *flags, "-o", output], cwd=doc.parent,
                                    stdin=subprocess.PIPE, stdout=stdout, stderr=stderr,
                                    start_new_session=True)
            worker = threading.Thread(target=handoff)
            worker.start()
        except (OSError, RuntimeError) as error:
            stack.close()
            print(f"bangtex-multipass: warning: cannot prestart PDF driver ({error}), "
                  "using normal shipout", file=sys.stderr)
            yield argv
            return

        relay = shlex.join(["/usr/bin/env", sys.executable, "-IS", str(Path(__file__).resolve()),
                            endpoint, output, str(driver), *flags])
        args = [arg for arg in argv[:-1] if not arg.startswith("-output-driver=")]
        yield [*args, f"-output-driver={relay}", argv[-1]]
        if status:
            raise subprocess.CalledProcessError(status, proc.args)
