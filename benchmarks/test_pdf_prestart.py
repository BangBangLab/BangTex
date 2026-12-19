"""Early PDF initialization, including failures before and during shipout."""

from contextlib import redirect_stderr
import io
from pathlib import Path
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support as ts

ts.ensure_paths()
import bangtex_pdf as pdf
import bangtex_zygote as bz

TOOL = ts.TOOLS_DIR / "bangtex-multipass"
LINUX = sys.platform.startswith("linux") and hasattr(os, "splice")


@unittest.skipUnless(LINUX, "requires Linux splice")
class RelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bt-pdf-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.doc = self.root / "main.tex"
        self.doc.touch()
        self.engine = self.root / "bangtex"
        self.driver = self.root / "xdvipdfmx"
        self.argv = [str(self.engine), "-output-driver=xdvipdfmx -q -E -z 1", self.doc.name]

    def script(self, path, source):
        path.write_text(f"#!{sys.executable}\nimport os, sys\n" + source)
        path.chmod(0o700)

    def relay(self, output="main.pdf"):
        with pdf.prestart(self.argv, self.doc, 1) as args:
            self.assertEqual(len(args), 3)
            cmd = shlex.split(args[1].removeprefix("-output-driver="))
            return subprocess.run([*cmd, "-o", output], input=b"0123456789" * 200000,
                                  cwd=self.root, timeout=10).returncode

    def test_stream_and_compression(self):
        self.script(self.driver, """
assert sys.argv[1:] == ["-q", "-E", "-z", "1", "-o", "main.pdf"]
open(sys.argv[-1], "wb").write(sys.stdin.buffer.read())
""")
        self.assertEqual(self.relay(), 0)
        self.assertEqual((self.root / "main.pdf").read_bytes(), b"0123456789" * 200000)

    def test_unexpected_output_uses_original_driver(self):
        self.script(self.driver, 'data = sys.stdin.buffer.read()\nopen(sys.argv[-1], "wb").write(data)\n')
        self.assertEqual(self.relay("actual.pdf"), 0)
        self.assertFalse((self.root / "main.pdf").exists())
        self.assertEqual((self.root / "actual.pdf").stat().st_size, 2000000)

    def test_driver_rejects_input_before_and_after_reading(self):
        for startup in ("", "sys.stdin.buffer.read()"):
            with self.subTest(startup=startup):
                self.script(self.driver, f"{startup}\nsys.exit(42)\n")
                with self.assertRaises(subprocess.CalledProcessError) as failure:
                    self.relay()
                self.assertEqual(failure.exception.returncode, 42)

    def test_setup_failure_uses_unchanged_command(self):
        with redirect_stderr(io.StringIO()) as errors, \
                patch.object(pdf.subprocess, "Popen", side_effect=OSError("mock setup failure")):
            with pdf.prestart(self.argv, self.doc, 1) as args:
                self.assertEqual(args, self.argv)
        self.assertIn("mock setup failure", errors.getvalue())

    def test_skip_for_single_core_and_wrapper(self):
        self.script(self.driver, 'open("main.pdf", "wb").close()\n')
        self.script(self.engine, "assert not any(a.startswith('-output-driver=') for a in sys.argv)\n")
        with patch.object(shutil, "which", return_value=str(self.driver)):
            self.assertFalse(pdf.supported(self.engine, self.doc))
        env = dict(os.environ, PATH=str(self.root) + os.pathsep + os.environ["PATH"])
        subprocess.run([str(TOOL), "--prestart-pdf", "--passes", "1",
                        "--engine", str(self.engine), str(self.doc)], check=True, env=env, timeout=5)
        self.assertFalse((self.root / "main.pdf").exists())
        self.driver.unlink()
        self.driver.symlink_to(sys.executable)
        with patch.object(shutil, "which", return_value=str(self.driver)), \
                patch.object(os, "sched_getaffinity", return_value={0}):
            self.assertFalse(pdf.supported(self.engine, self.doc))

    def test_sigterm_before_shipout_reaps_driver(self):
        installed = shutil.which("xdvipdfmx")
        if not installed:
            self.skipTest("no installed driver")
        self.driver.symlink_to(installed)
        if not pdf.supported(self.engine, self.doc):
            self.skipTest("no eligible installed driver or CPU pair")
        self.script(self.engine, """
import time
open("started", "w").write(next(s for s in sys.argv if s.startswith("-output-driver=")))
time.sleep(60)
""")
        proc = subprocess.Popen([str(TOOL), "--prestart-pdf", "--passes", "1",
                                 "--engine", str(self.engine), str(self.doc)])
        try:
            marker = self.root / "started"
            deadline = time.monotonic() + 5
            while not (marker.exists() and marker.stat().st_size) and time.monotonic() < deadline:
                time.sleep(0.01)
            relay = shlex.split(marker.read_text().removeprefix("-output-driver="))
            endpoint = Path(relay[4])
            self.assertTrue(endpoint.is_socket())
            pids = Path(f"/proc/{proc.pid}/task/{proc.pid}/children").read_text().split()
            self.assertEqual(len(pids), 2)
            proc.terminate()
            self.assertEqual(proc.wait(timeout=5), 128 + signal.SIGTERM)
            self.assertFalse(endpoint.exists())
            self.assertFalse(any(Path("/proc", pid).exists() for pid in pids))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


@unittest.skipUnless(LINUX, "requires Linux splice")
class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = ts.resolve_engine(default=str(ts.REPO_ROOT / "build/bangtex"))
        self.fmt = ts.resolve_format() or ts.REPO_ROOT / "build/formats/xelatex.fmt"
        if not self.engine or not self.fmt.is_file() or not pdf.supported(self.engine, Path("main.tex")):
            self.skipTest("requires BangTex, private format, stock xdvipdfmx and two CPUs")
        tmp = tempfile.TemporaryDirectory(prefix="bt-pdf-job-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, SOURCE_DATE_EPOCH="1700000000", FORCE_SOURCE_DATE="1", TZ="UTC")
        self.env.setdefault("TEXMFCNF", ts.DEFAULT_TEXMFCNF)
        self.env.pop("BANGTEX_ZYGOTE_SOCKET", None)

    def run_job(self, job, source, *extra, passes=1):
        job.mkdir(exist_ok=True)
        (job / "main.tex").write_text("\\documentclass{article}\n\\begin{document}\n"
                                      + source + "\n\\end{document}\n")
        return subprocess.run([str(TOOL), "--engine", str(self.engine), "--format", str(self.fmt),
                               "--passes", str(passes), *extra, str(job / "main.tex")],
                              env=self.env, capture_output=True, timeout=30)

    def test_no_page_and_first_error_preserve_previous_pdf(self):
        for source in ("", r"\undefinedMacro"):
            with self.subTest(source=source):
                for mode in ("stock", "early"):
                    job = self.root / mode
                    job.mkdir(exist_ok=True)
                    pdf_path = job / "main.pdf"
                    pdf_path.write_bytes(b"previous")
                    result = self.run_job(job, source, *(["--prestart-pdf"] if mode == "early" else []))
                    self.assertEqual(pdf_path.read_bytes(), b"previous")
                    self.assertEqual(bool(result.returncode), bool(source))
                    if mode == "stock":
                        reference = result
                    else:
                        self.assertEqual((result.returncode, result.stdout, result.stderr),
                                         (reference.returncode, reference.stdout, reference.stderr))

    def test_real_driver_error_reaches_tex(self):
        for mode in ("stock", "early"):
            job = self.root / mode
            (job / "main.pdf").mkdir(parents=True)
            result = self.run_job(job, "Fail to open output", *(["--prestart-pdf"] if mode == "early" else []))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"driver return code", result.stdout)
            if mode == "stock":
                reference = result
            else:
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (reference.returncode, reference.stdout, reference.stderr))

    def test_every_pass_and_missing_socket_fallback(self):
        for mode in ("stock", "early"):
            job = self.root / mode
            result = self.run_job(job, "Two PDFs", "--pdf-every-pass", "--zygote-socket",
                                  str(self.root / "missing.sock"),
                                  *(["--prestart-pdf"] if mode == "early" else []), passes=2)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.count(b"Output written on main.pdf"), 2)
            self.assertFalse((job / "main.xdv").exists())
            if mode == "stock":
                reference = (job / "main.pdf").read_bytes()
            else:
                self.assertEqual((job / "main.pdf").read_bytes(), reference)

    def test_cold_and_zygote_two_pass_outputs(self):
        server = self.root / "server"
        self.addCleanup(bz.stop_supervisor, server)
        for warm, level in ((False, "1"), (True, "0")):
            flags = ["--pdf-compression", level]
            if warm:
                flags += ["--zygote", str(server)]
            for mode in ("stock", "early"):
                job = self.root / (mode + level)
                result = self.run_job(job, r"Hello\newpage World", *flags,
                                      *(["--prestart-pdf"] if mode == "early" else []), passes=2)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn(b"warning:", result.stderr)
                files = [(job / ("main." + ext)).read_bytes() for ext in ("aux", "xdv", "pdf", "log")]
                if mode == "stock":
                    reference = files, result.stdout, result.stderr
                else:
                    self.assertEqual((files, result.stdout, result.stderr), reference)
