"""Regression and isolation tests for the BangTex fork() CoW Zygote daemon."""

import array
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support as ts

ts.ensure_paths()
import bangtex_zygote as bz
from bangtex_process import start_zygote


def _default_engine():
    candidate = ts.REPO_ROOT / "build" / "bangtex"
    return ts.resolve_engine(default=str(candidate) if candidate.is_file() else None)


def _default_fmt():
    env_fmt = ts.resolve_format()
    if env_fmt is not None:
        return env_fmt
    candidate = ts.REPO_ROOT / "build" / "formats" / "xelatex.fmt"
    return candidate.resolve() if candidate.is_file() else None


def _base_env():
    env = os.environ.copy()
    env.setdefault("TEXMFCNF", ts.DEFAULT_TEXMFCNF)
    env.pop("BANGTEX_ZYGOTE_SOCKET", None)
    env.pop("BANGTEX_ZYGOTE_REQUIRE", None)
    return env


@unittest.skipUnless(sys.platform.startswith("linux"), "BangTex Zygote is Linux-only")
class BangTexZygoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = _default_engine()
        cls.fmt = _default_fmt()
        if cls.engine is None or cls.fmt is None:
            raise unittest.SkipTest("build/bangtex or private xelatex.fmt not available")
        cls.env = _base_env()
        cls.tmp = tempfile.TemporaryDirectory(prefix="bt-zygote-test-")
        cls.root = Path(cls.tmp.name)
        cls.sock = cls.root / "shared.sock"
        cls.srv = start_zygote(cls.engine, cls.fmt, cls.sock, cls.env)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "srv", None) is not None:
            bz.shutdown_socket(cls.sock, timeout=2.0)
            try:
                cls.srv.wait(timeout=5)
            except subprocess.TimeoutExpired:
                cls.srv.kill()
                cls.srv.wait(timeout=5)
        if getattr(cls, "tmp", None) is not None:
            cls.tmp.cleanup()

    def _run_pair(self, tex_src, extra_flags=(), env_extra=None, filename="main.tex",
                  use_env_var=False):
        env = self.env.copy()
        env["SOURCE_DATE_EPOCH"] = "1700000000"
        env["FORCE_SOURCE_DATE"] = "1"
        env["TZ"] = "UTC"
        if env_extra:
            env.update(env_extra)

        td = Path(tempfile.mkdtemp(dir=self.root))
        d_cold = td / "cold"
        d_zyg = td / "zyg"
        d_cold.mkdir()
        d_zyg.mkdir()
        (d_cold / filename).write_text(tex_src, encoding="utf-8")
        (d_zyg / filename).write_text(tex_src, encoding="utf-8")

        common = [
            "-progname=xelatex",
            f"-fmt={self.fmt}",
            "-interaction=nonstopmode",
            "-file-line-error",
            "-halt-on-error",
            "-no-shell-escape",
            *extra_flags,
            filename,
        ]
        c_res = subprocess.run(
            [str(self.engine), *common],
            cwd=d_cold, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        )
        z_env = env.copy()
        if use_env_var:
            z_env["BANGTEX_ZYGOTE_SOCKET"] = str(self.sock)
            z_env["BANGTEX_ZYGOTE_REQUIRE"] = "1"
            z_cmd = [str(self.engine), *common]
        else:
            z_cmd = [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require", *common]
        z_res = subprocess.run(
            z_cmd, cwd=d_zyg, env=z_env, stdin=subprocess.DEVNULL, capture_output=True,
        )
        return d_cold, d_zyg, c_res, z_res

    def test_byte_identical_xdv_fls_stdout_stderr(self):
        src = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "Parity test $E=mc^2$ and Unicode: \\LaTeX.\n"
            "\\end{document}\n"
        )
        d_cold, d_zyg, c_res, z_res = self._run_pair(
            src, extra_flags=("-recorder", "-no-pdf"),
        )
        self.assertEqual(c_res.returncode, 0)
        self.assertEqual(z_res.returncode, 0)
        self.assertEqual(c_res.stdout, z_res.stdout)
        self.assertEqual(c_res.stderr, z_res.stderr)
        self.assertEqual((d_cold / "main.xdv").read_bytes(), (d_zyg / "main.xdv").read_bytes())
        c_fls = (d_cold / "main.fls").read_text().replace(str(d_cold), "<DIR>")
        z_fls = (d_zyg / "main.fls").read_text().replace(str(d_zyg), "<DIR>")
        self.assertEqual(c_fls, z_fls)

    def test_byte_identical_pdf_synctex_output_dir_jobname(self):
        src = "\\documentclass{article}\\begin{document}PDF + SyncTeX\\end{document}\n"
        td = Path(tempfile.mkdtemp(dir=self.root))
        # Equal-length directory names so SyncTeX byte-offset headers (!N) match byte-for-byte.
        d_cold, d_zyg = td / "run0", td / "run1"
        (d_cold / "out").mkdir(parents=True)
        (d_zyg / "out").mkdir(parents=True)
        (d_cold / "doc.tex").write_text(src)
        (d_zyg / "doc.tex").write_text(src)

        env = {**self.env, "SOURCE_DATE_EPOCH": "1700000000", "FORCE_SOURCE_DATE": "1", "TZ": "UTC"}
        common = [
            "-progname=xelatex", f"-fmt={self.fmt}",
            "-interaction=nonstopmode", "-no-shell-escape",
            "-output-directory=out", "-jobname=customjob",
            "-synctex=1", "-recorder",
            "-output-driver=xdvipdfmx -q -E -z 1",
            "doc.tex",
        ]
        c_res = subprocess.run([str(self.engine), *common], cwd=d_cold, env=env,
                               stdin=subprocess.DEVNULL, capture_output=True)
        z_res = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require", *common],
            cwd=d_zyg, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        )
        self.assertEqual(c_res.returncode, 0)
        self.assertEqual(z_res.returncode, 0)
        self.assertEqual(c_res.stdout, z_res.stdout)
        self.assertEqual(c_res.stderr, z_res.stderr)
        self.assertEqual((d_cold / "out" / "customjob.pdf").read_bytes(),
                         (d_zyg / "out" / "customjob.pdf").read_bytes())
        c_sync = gzip.decompress((d_cold / "out" / "customjob.synctex.gz").read_bytes()).replace(
            str(d_cold).encode(), b"<DIR>"
        )
        z_sync = gzip.decompress((d_zyg / "out" / "customjob.synctex.gz").read_bytes()).replace(
            str(d_zyg).encode(), b"<DIR>"
        )
        self.assertEqual(c_sync, z_sync)
        c_fls = (d_cold / "out" / "customjob.fls").read_text().replace(str(d_cold), "<DIR>")
        z_fls = (d_zyg / "out" / "customjob.fls").read_text().replace(str(d_zyg), "<DIR>")
        self.assertEqual(c_fls, z_fls)

    def test_env_var_client_and_spaces_in_filename_and_batchmode(self):
        src = "\\documentclass{article}\\begin{document}Spaces ok\\end{document}\n"
        d_cold, d_zyg, c_res, z_res = self._run_pair(
            src,
            extra_flags=("-interaction=batchmode", "-no-pdf"),
            filename="my paper.tex",
            use_env_var=True,
        )
        self.assertEqual(c_res.returncode, 0)
        self.assertEqual(z_res.returncode, 0)
        self.assertEqual(c_res.stdout, z_res.stdout)
        self.assertEqual((d_cold / "my paper.xdv").read_bytes(),
                         (d_zyg / "my paper.xdv").read_bytes())

    def test_client_option_values_and_end_of_options(self):
        job = Path(tempfile.mkdtemp(dir=self.root))
        (job / "main.tex").write_text("\\documentclass{article}\\begin{document}ok\\end{document}\n")
        args = [str(self.engine), "-progname", "xelatex", "-fmt", str(self.fmt),
                "-jobname", "separate", "-no-pdf", "-interaction=batchmode"]
        missing = str(job / "missing.sock")

        def run(*extra):
            return subprocess.run([*args, *extra], env=self.env, cwd=job, timeout=10,
                                  stdin=subprocess.DEVNULL, capture_output=True)

        failed = run("--zygote-socket", missing, "--zygote-require", "main.tex")
        self.assertIn(b"failed to connect to zygote", failed.stderr)
        self.assertFalse((job / "separate.log").exists())
        warm = run("--zygote-socket", str(self.sock), "--zygote-require", "main.tex")
        self.assertEqual(warm.returncode, 0, warm.stderr)
        self.assertTrue((job / "separate.xdv").is_file())
        # Text after the input belongs to TeX, even when it looks like an option.
        cold = run("main.tex", "--zygote-socket", missing, "--zygote-require")
        self.assertEqual(cold.returncode, 0, cold.stderr)

    def test_isolation_dates_tz_elapsedtime_randomseed(self):
        src = (
            "\\documentclass{article}\n"
            "\\begin{document}\n"
            "\\typeout{DATE=\\the\\year-\\the\\month-\\the\\day-\\the\\time}\n"
            "\\typeout{CREATION=\\creationdate}\n"
            "\\typeout{ELAPSED=\\the\\elapsedtime}\n"
            "\\typeout{RAND=\\uniformdeviate 1000000}\n"
            "ok\n"
            "\\end{document}\n"
        )
        td = Path(tempfile.mkdtemp(dir=self.root))
        (td / "t.tex").write_text(src)

        def run_with(epoch, force_date, tz):
            env = self.env.copy()
            env.pop("SOURCE_DATE_EPOCH", None)
            env.pop("FORCE_SOURCE_DATE", None)
            if epoch is not None:
                env["SOURCE_DATE_EPOCH"] = str(epoch)
            if force_date:
                env["FORCE_SOURCE_DATE"] = "1"
            env["TZ"] = tz
            res = subprocess.run(
                [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
                 "-progname=xelatex", f"-fmt={self.fmt}",
                 "-interaction=nonstopmode", "-no-pdf", "t.tex"],
                cwd=td, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            vals = {}
            for line in res.stdout.splitlines():
                for key in ("DATE=", "CREATION=", "ELAPSED=", "RAND="):
                    if line.startswith(key):
                        vals[key[:-1]] = line[len(key):]
            return vals

        r1 = run_with(1700000000, True, "UTC")
        time.sleep(0.05)
        r2 = run_with(1600000000, True, "UTC")
        self.assertEqual(r1["DATE"], "2023-11-14-1333")
        self.assertEqual(r2["DATE"], "2020-9-13-746")
        self.assertLess(int(r2["ELAPSED"]), 65536 * 5)
        self.assertNotEqual(r1["RAND"], r2["RAND"])

        # Without FORCE_SOURCE_DATE, \creationdate honors SOURCE_DATE_EPOCH and TZ.
        r3 = run_with(1700000000, False, "UTC")
        r4 = run_with(1600000000, False, "UTC")
        r5 = run_with(None, False, "Asia/Shanghai")
        r6 = run_with(None, False, "UTC")
        self.assertTrue(r3["CREATION"].startswith("D:20231114221320Z"), r3)
        self.assertTrue(r4["CREATION"].startswith("D:20200913122640Z"), r4)
        self.assertIn("+08'00'", r5["CREATION"][:24])
        self.assertEqual(r6["CREATION"][16:17], "Z", r6)

    def test_isolation_texinputs_and_miss_then_create(self):
        td = Path(tempfile.mkdtemp(dir=self.root))
        (td / "v1").mkdir()
        (td / "v2").mkdir()
        (td / "v1" / "inc.tex").write_text("\\typeout{INC=VERSION-ONE}\n")
        (td / "v2" / "inc.tex").write_text("\\typeout{INC=VERSION-TWO}\n")
        (td / "main.tex").write_text(
            "\\documentclass{article}\\begin{document}"
            "\\input{inc.tex}"
            "\\IfFileExists{later.tex}{\\typeout{LATER=YES}}{\\typeout{LATER=NO}}"
            "ok\\end{document}\n"
        )

        def run_once(texinputs):
            env = {**self.env, "TEXINPUTS": f"{texinputs}:"}
            res = subprocess.run(
                [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
                 "-progname=xelatex", f"-fmt={self.fmt}",
                 "-interaction=nonstopmode", "-no-pdf", "main.tex"],
                cwd=td, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            return res.stdout

        out1 = run_once(td / "v1")
        self.assertIn("INC=VERSION-ONE", out1)
        self.assertIn("LATER=NO", out1)

        (td / "later.tex").write_text("arrived\n")
        out2 = run_once(td / "v2")
        self.assertIn("INC=VERSION-TWO", out2)
        self.assertIn("LATER=YES", out2)

    def test_fatal_error_recovery_and_unknown_option_warning(self):
        td = Path(tempfile.mkdtemp(dir=self.root))
        (td / "bad.tex").write_text(
            "\\documentclass{article}\\begin{document}\\nonexistentcmdxyz\\end{document}\n"
        )
        (td / "good.tex").write_text(
            "\\documentclass{article}\\begin{document}Recovered!\\end{document}\n"
        )
        bad = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", f"-fmt={self.fmt}",
             "-interaction=nonstopmode", "-halt-on-error", "-no-pdf", "bad.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("Undefined control sequence", bad.stdout)

        good = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", f"-fmt={self.fmt}",
             "-interaction=nonstopmode", "-halt-on-error", "-no-pdf", "good.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual(good.returncode, 0, good.stdout)

        # Unknown CLI flag warning must appear identically once on stderr.
        c_warn = subprocess.run(
            [str(self.engine), "-progname=xelatex", f"-fmt={self.fmt}",
             "-interaction=nonstopmode", "-nonexistent-xyz-flag", "-no-pdf", "good.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
        )
        z_warn = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", f"-fmt={self.fmt}",
             "-interaction=nonstopmode", "-nonexistent-xyz-flag", "-no-pdf", "good.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
        )
        self.assertEqual(c_warn.returncode, 0)
        self.assertEqual(z_warn.returncode, 0)
        self.assertEqual(c_warn.stderr, z_warn.stderr)
        self.assertIn(b"unrecognized option", z_warn.stderr)

    def test_parse_first_line_different_format_rejected(self):
        td = Path(tempfile.mkdtemp(dir=self.root))
        other_fmt = ts.seed_minimal_format(self.engine, td, self.env, "otherfmt", "\\def\\hello{hi}")
        (td / "doc.tex").write_text(
            f"%&{other_fmt.with_suffix('')}\n\\hello\\bye\n", encoding="ascii"
        )
        strict = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", "-parse-first-line",
             "-interaction=nonstopmode", "-no-pdf", "doc.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertNotEqual(strict.returncode, 0)
        self.assertIn("did not execute job", strict.stderr)

    def test_bad_frames_release_received_descriptors(self):
        # Send the rights on the second fragment. EOF on the pipe verifies
        # that the server closed *every* duplicate, including excess rights.
        prefix = struct.pack("<II", 0o022, 1) + b"/"
        arg = struct.pack("<II", 1, 3) + b"tex"
        empty_env = struct.pack("<I", 0)
        for count, payload in (
            (2, b""), (3, b"\0"), (3, prefix + struct.pack("<I", 0)),
            (3, prefix + arg[:-1]), (3, prefix + arg + struct.pack("<I", 16385)),
            (3, prefix + arg + empty_env + b"x"), (12, b""),
        ):
            with self.subTest(count=count, payload=payload):
                header = struct.pack("<4sIII", b"BTZG", 1, 1, len(payload))
                rfd, wfd = os.pipe()
                with os.fdopen(rfd, "rb", buffering=0) as reader:
                    with os.fdopen(wfd, "wb") as writer, socket.socket(socket.AF_UNIX) as sock:
                        sock.settimeout(3)
                        sock.connect(str(self.sock))
                        sock.sendall(header[:4])
                        rights = array.array("i", [writer.fileno()] * count)
                        sock.sendmsg([header[4:]], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, rights)])
                        sock.sendall(payload)
                        with sock.makefile("rb") as reply:
                            response = reply.read()
                    if count > 3:
                        self.assertEqual(response, b"")
                    else:
                        self.assertEqual(response, struct.pack("<4sII", b"BTZR", 3, 6))
                    os.set_blocking(rfd, False)
                    self.assertEqual(reader.read(1), b"")
        self.assertEqual(bz.ping_socket(self.sock), self.srv.pid)

    def test_worker_key_and_native_environment_agree(self):
        # An absent cwd distinguishes a rejection before fork from one
        # during child setup, without opening a TeX input or output file.
        cwd = self.root / "absent-directory"
        argv = [str(self.engine)]
        for key in bz.IMMUTABLE_ENV_KEYS:
            with self.subTest(key=key):
                env = {**self.env, key: self.env.get(key, "") + "-different"}
                kind, code = bz.run_over_socket(self.sock, argv, cwd=cwd, env=env)
                self.assertEqual((kind, bz.REJECT_REASONS[code]), (bz.RESP_REJECT, "env_mismatch"))
        dynamic = {**self.env, "TEXINPUTS": "./other:"}
        self.assertEqual(bz.immutable_env_subset(dynamic), bz.immutable_env_subset(self.env))
        kind, code = bz.run_over_socket(self.sock, argv, cwd=cwd, env=dynamic)
        self.assertEqual((kind, bz.REJECT_REASONS[code]), (bz.RESP_REJECT, "cwd_error"))

    def test_concurrent_preamble_zygote_with_native_fonts(self):
        example = ts.PROFILING_DIR / "preamble-example"
        if not example.is_dir():
            self.skipTest("preamble-example fixture missing")
        td = Path(tempfile.mkdtemp(dir=self.root))
        proj = td / "proj"
        shutil.copytree(example, proj)
        state_dir = td / "state"
        pcache = td / "pcache"
        try:
            info = bz.ensure_zygote(
                state_dir,
                engine=self.engine,
                fmt=self.fmt,
                env=self.env,
                preamble_cache=pcache,
                preamble_config=proj / "bangtex.json",
                doc=proj / "main.tex",
            )
            pre_sock = info["socket"]
            pre_fmt = info["fmt"]

            def worker(idx):
                wdir = td / f"nf{idx}"
                shutil.copytree(example, wdir)
                txt = (wdir / "main.tex").read_text()
                (wdir / "main.tex").write_text(
                    txt.replace("\\end{document}", f"Concurrent CJK 测试 {idx}.\n\\end{{document}}")
                )
                env = {**self.env, "SOURCE_DATE_EPOCH": "1700000000", "FORCE_SOURCE_DATE": "1"}
                res = subprocess.run(
                    [str(self.engine), f"-zygote-socket={pre_sock}", "-zygote-require",
                     "-progname=xelatex", f"-fmt={pre_fmt}",
                     "-interaction=nonstopmode", "-no-pdf", "main.tex"],
                    cwd=wdir, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                )
                return res.returncode, (wdir / "main.xdv").read_bytes()

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(worker, range(8)))
            for rc, xdv in results:
                self.assertEqual(rc, 0)
                self.assertGreater(len(xdv), 200)
            self.assertEqual(len({xdv for _, xdv in results}), 8)
        finally:
            bz.stop_supervisor(state_dir)

    def test_rejections_and_transparent_cold_fallback(self):
        td = Path(tempfile.mkdtemp(dir=self.root))
        (td / "m.tex").write_text("\\documentclass{article}\\begin{document}fb\\end{document}\n")

        # 1. Immutable env override (max_print_line) must be rejected by server
        env_imm = {**self.env, "max_print_line": "120"}
        strict = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", f"-fmt={self.fmt}", "-interaction=nonstopmode",
             "-no-pdf", "m.tex"],
            cwd=td, env=env_imm, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertNotEqual(strict.returncode, 0)
        self.assertIn("did not execute job", strict.stderr)

        # Without -zygote-require, transparently falls back to cold execution and succeeds!
        fallback = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}",
             "-progname=xelatex", f"-fmt={self.fmt}", "-interaction=nonstopmode",
             "-no-pdf", "m.tex"],
            cwd=td, env=env_imm, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual(fallback.returncode, 0, fallback.stdout + fallback.stderr)

        # 2. Mismatched -progname rejected under -zygote-require
        bad_prog = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xetex", f"-fmt={self.fmt}", "-interaction=nonstopmode",
             "-no-pdf", "m.tex"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertNotEqual(bad_prog.returncode, 0)

        # 3. --version bypasses Zygote cleanly even with BANGTEX_ZYGOTE_REQUIRE=1
        ver = subprocess.run(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require", "--version"],
            cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        )
        self.assertEqual(ver.returncode, 0)
        self.assertIn("BangTex", ver.stdout)

        # 4. Stale .fmt file on disk is rejected by stat verification in the Zygote
        copy_fmt = td / "mutable.fmt"
        shutil.copyfile(self.fmt, copy_fmt)
        mut_sock = td / "mut.sock"
        mut_srv = start_zygote(self.engine, copy_fmt, mut_sock, self.env)
        try:
            ok1 = subprocess.run(
                [str(self.engine), f"-zygote-socket={mut_sock}", "-zygote-require",
                 "-progname=xelatex", f"-fmt={copy_fmt}", "-interaction=nonstopmode",
                 "-no-pdf", "m.tex"],
                cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True,
            )
            self.assertEqual(ok1.returncode, 0)
            # Replace copy_fmt with a fresh copy (new inode / mtime)
            tmp_copy = td / "mutable2.fmt"
            shutil.copyfile(self.fmt, tmp_copy)
            os.replace(tmp_copy, copy_fmt)
            stale = subprocess.run(
                [str(self.engine), f"-zygote-socket={mut_sock}", "-zygote-require",
                 "-progname=xelatex", f"-fmt={copy_fmt}", "-interaction=nonstopmode",
                 "-no-pdf", "m.tex"],
                cwd=td, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            )
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("did not execute job", stale.stderr)
        finally:
            bz.shutdown_socket(mut_sock, timeout=2.0)
            mut_srv.wait(timeout=5)

    def test_concurrent_workers_and_client_disconnect_cancellation(self):
        # 8 concurrent workers compiling distinct documents simultaneously
        td = Path(tempfile.mkdtemp(dir=self.root))
        ref_xdvs = {}

        def compile_worker(idx):
            wdir = td / f"w{idx}"
            wdir.mkdir()
            (wdir / "doc.tex").write_text(
                f"\\documentclass{{article}}\\begin{{document}}Worker {idx} $x^{idx}$\\end{{document}}\n"
            )
            env = {**self.env, "SOURCE_DATE_EPOCH": "1700000000", "FORCE_SOURCE_DATE": "1"}
            res = subprocess.run(
                [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
                 "-progname=xelatex", f"-fmt={self.fmt}",
                 "-interaction=nonstopmode", "-no-pdf", "doc.tex"],
                cwd=wdir, env=env, stdin=subprocess.DEVNULL, capture_output=True,
            )
            return idx, res.returncode, (wdir / "doc.xdv").read_bytes()

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(compile_worker, range(8)))
        for idx, rc, xdv in results:
            self.assertEqual(rc, 0)
            self.assertGreater(len(xdv), 100)
            ref_xdvs[idx] = xdv
        # All 8 outputs are distinct (worker number differs)
        self.assertEqual(len(set(ref_xdvs.values())), 8)

        # Client-disconnect cancellation of an infinite TeX loop
        loop_dir = td / "loop"
        loop_dir.mkdir()
        (loop_dir / "inf.tex").write_text("\\loop\\iftrue\\repeat\\bye\n")
        proc = subprocess.Popen(
            [str(self.engine), f"-zygote-socket={self.sock}", "-zygote-require",
             "-progname=xelatex", f"-fmt={self.fmt}",
             "-interaction=nonstopmode", "-no-pdf", "inf.tex"],
            cwd=loop_dir, env=self.env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(0.15)
        proc.kill()
        proc.wait(timeout=5)
        # Zygote must remain healthy and serve a new job immediately
        self.assertIsNotNone(bz.ping_socket(self.sock))
        _, rc, _ = compile_worker(99)
        self.assertEqual(rc, 0)

    def test_supervisor_preamble_uses_the_disk_cache_environment(self):
        import bangtex_preamble as pre

        td = Path(tempfile.mkdtemp(dir=self.root))
        project = td / "project"
        project.mkdir()
        doc = project / "main.tex"
        doc.write_text("\\input{pre.tex}\n\\begin{document}OK\\end{document}\n")
        (project / "pre.tex").write_text(pre.GUARD + "\n\\documentclass{article}\n")
        config = project / "pre.json"
        config.write_text(json.dumps({"static": True, "preamble": "pre.tex"}))
        state = td / "state"
        self.addCleanup(bz.stop_supervisor, state)

        def ensure(**overrides):
            return bz.ensure_zygote(state, self.engine, self.fmt, doc=doc,
                                    preamble_cache=td / "cache", preamble_config=config,
                                    env={**self.env, **overrides})

        first = ensure()
        self.assertFalse(first["preamble_hit"])
        self.assertTrue(ensure(PWD=str(td))["preamble_hit"])
        self.assertEqual(bz.supervisor_status(state)["cached_preambles"], 1)
        # A program-specific search path affects preamble lookup even though
        # it does not belong to the engine's immutable startup environment.
        other = ensure(TEXINPUTS_xelatex=f"{project}:")
        self.assertFalse(other["preamble_hit"])
        self.assertNotEqual(first["fmt"], other["fmt"])

    def test_supervisor_inotify_invalidation_and_multipass_preamble(self):
        td = Path(tempfile.mkdtemp(dir=self.root))
        state_dir = td / "zygote-state"
        fmt_copy = td / "local.fmt"
        shutil.copyfile(self.fmt, fmt_copy)

        try:
            info1 = bz.ensure_zygote(state_dir, self.engine, fmt_copy, env=self.env)
            self.assertFalse(info1["hit"])
            info2 = bz.ensure_zygote(state_dir, self.engine, fmt_copy, env=self.env)
            self.assertTrue(info2["hit"])
            self.assertEqual(info1["worker_pid"], info2["worker_pid"])

            # Atomically replace local.fmt -> inotify invalidates worker!
            fmt_new = td / "local-new.fmt"
            shutil.copyfile(self.fmt, fmt_new)
            os.replace(fmt_new, fmt_copy)
            time.sleep(0.05)

            info3 = bz.ensure_zygote(state_dir, self.engine, fmt_copy, env=self.env)
            self.assertFalse(info3["hit"])
            self.assertNotEqual(info1["worker_pid"], info3["worker_pid"])

            # Test tools/bangtex-multipass --zygote + --preamble-cache end-to-end
            example = ts.PROFILING_DIR / "preamble-example"
            if example.is_dir():
                proj_cold = td / "proj-cold"
                proj_zyg = td / "proj-zyg"
                shutil.copytree(example, proj_cold)
                shutil.copytree(example, proj_zyg)
                pcache = td / "pcache"
                env = {**self.env, "SOURCE_DATE_EPOCH": "1700000000", "FORCE_SOURCE_DATE": "1"}
                mp = str(ts.TOOLS_DIR / "bangtex-multipass")

                c_run = subprocess.run(
                    [mp, "--engine", str(self.engine), "--format", str(self.fmt),
                     "--passes", "2", str(proj_cold / "main.tex")],
                    env=env, capture_output=True, text=True,
                )
                self.assertEqual(c_run.returncode, 0, c_run.stderr)

                z_run1 = subprocess.run(
                    [mp, "--engine", str(self.engine), "--format", str(self.fmt),
                     "--passes", "2", "--zygote", str(state_dir),
                     "--preamble-cache", str(pcache),
                     "--preamble-config", str(proj_zyg / "bangtex.json"),
                     str(proj_zyg / "main.tex")],
                    env=env, capture_output=True, text=True,
                )
                self.assertEqual(z_run1.returncode, 0, z_run1.stderr)
                self.assertIn("preamble cache built", z_run1.stderr)
                self.assertEqual((proj_cold / "main.pdf").read_bytes(),
                                 (proj_zyg / "main.pdf").read_bytes())

                # Edit body of main.tex -> must STILL hit warm preamble Zygote!
                main_text = (proj_zyg / "main.tex").read_text()
                (proj_zyg / "main.tex").write_text(main_text.replace("\\end{document}", "Extra line.\n\\end{document}"))
                z_run2 = subprocess.run(
                    [mp, "--engine", str(self.engine), "--format", str(self.fmt),
                     "--passes", "2", "--zygote", str(state_dir),
                     "--preamble-cache", str(pcache),
                     "--preamble-config", str(proj_zyg / "bangtex.json"),
                     str(proj_zyg / "main.tex")],
                    env=env, capture_output=True, text=True,
                )
                self.assertEqual(z_run2.returncode, 0, z_run2.stderr)
                self.assertIn("preamble cache hit", z_run2.stderr)

                # Edit preamble.tex -> inotify invalidates cached preamble and rebuilds!
                pre_path = proj_zyg / "preamble.tex"
                pre_path.write_text(pre_path.read_text() + "\\newcommand{\\ZygoteTestCmd}{OK}\n")
                time.sleep(0.05)
                z_run3 = subprocess.run(
                    [mp, "--engine", str(self.engine), "--format", str(self.fmt),
                     "--passes", "2", "--zygote", str(state_dir),
                     "--preamble-cache", str(pcache),
                     "--preamble-config", str(proj_zyg / "bangtex.json"),
                     str(proj_zyg / "main.tex")],
                    env=env, capture_output=True, text=True,
                )
                self.assertEqual(z_run3.returncode, 0, z_run3.stderr)
                self.assertIn("preamble cache built", z_run3.stderr)

            # Verify tools/bangtex-zygote CLI status & stop
            cli = str(ts.TOOLS_DIR / "bangtex-zygote")
            st = subprocess.run([cli, "status", "--state-dir", str(state_dir)],
                                env=self.env, capture_output=True, text=True, check=True)
            data = json.loads(st.stdout)
            self.assertTrue(data["ok"])
            self.assertGreaterEqual(len(data["workers"]), 1)
        finally:
            bz.stop_supervisor(state_dir)


if __name__ == "__main__":
    unittest.main()
