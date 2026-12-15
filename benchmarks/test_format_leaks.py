"""Linux leak regression for startup and early exits of the real engine."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    from . import test_support
except ImportError:
    import test_support


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "requires GNU libasan")
@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class FormatLeaks(unittest.TestCase):
    def setUp(self):
        lib = subprocess.check_output(["gcc", "-print-file-name=libasan.so"], text=True).strip()
        if not Path(lib).is_file():
            self.skipTest("libasan unavailable")
        self.engine = test_support.resolve_engine(required=True)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.env = dict(os.environ, TEXFORMATS=".", LD_PRELOAD=lib,
                        ASAN_OPTIONS="detect_leaks=1:halt_on_error=1:exitcode=86",
                        LSAN_OPTIONS="exitcode=86", LC_ALL="C")
        self.env.setdefault("TEXMFCNF", str(test_support.REPO_ROOT / "source/texk/kpathsea"))
        (self.work / "seed.tex").write_text("\\catcode123=1 \\catcode125=2\n\\def\\hello{works}\\dump\n")
        (self.work / "run.tex").write_text("\\message{READING-BODY-\\hello}\\end\n")

    def invoke(self, *args, status=0):
        proc = subprocess.run([self.engine, "-no-pdf", "-halt-on-error", "-interaction=nonstopmode",
                               *args], cwd=self.work, env=self.env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(proc.returncode, status, proc.stdout.decode(errors="replace"))
        self.assertNotIn(b"Sanitizer:", proc.stdout)
        return proc.stdout

    def test_load_and_failure_exits(self):
        self.invoke("-ini", "-jobname=current", "seed.tex")
        self.assertIn(b"READING-BODY-works", self.invoke("-fmt=current", "run.tex"))
        (self.work / "broken.fmt").write_bytes(b"wrong header")
        out = self.invoke("-fmt=broken", "run.tex", status=1)
        self.assertIn(b"Fatal format file error", out)
        self.assertNotIn(b"READING-BODY", out)
        (self.work / "missing.tex").write_text("\\input definitely-absent-bangtex.tex\n")
        out = self.invoke("-fmt=current", "missing.tex", status=1)
        self.assertLess(out.index(b"I can't find file"), out.index(b"Emergency stop"))

    def test_continuations_braces_and_lookup(self):
        self.env["TEXMFCNF"] = "."
        self.env.pop("TEXINPUTS", None)
        self.env.pop("TEXMFDBS", None)
        (self.work / "texmf.cnf").write_text(
            "openin_any = a\nTEXINPUTS = .:{first,\\\n{second,first}}//\n"
            "TEXMFDBS = !!.\nBT_FINAL = last\\")
        for name in ("first", "second", "empty"):
            (self.work / name).mkdir()
        (self.work / "ls-R").write_text("./empty:\n./first:\nchosen.tex\n./second:\nchosen.tex\n./empty:\n")
        (self.work / "first/chosen.tex").write_text("\\message{FIRST}\\end\n")
        (self.work / "second/chosen.tex").write_text("\\message{SECOND}\\end\n")
        self.invoke("-ini", "-jobname=current", "seed.tex")
        out = self.invoke("-fmt=current", "chosen.tex")
        self.assertEqual(out.count(b"Last line of file ends with"), 1)
        self.assertIn(b"FIRST", out)
        self.assertNotIn(b"SECOND", out)
