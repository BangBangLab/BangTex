"""Behavioral checks outside timed runs; select a binary/format with XETEX_TEST_*."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree as ET


class EngineChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        engine = os.environ.get("XETEX_TEST_ENGINE", "xetex")
        path = shutil.which(engine)
        if not path:
            if "XETEX_TEST_ENGINE" in os.environ:
                raise FileNotFoundError(engine)
            raise unittest.SkipTest("xetex is required")
        cls.engine = os.path.abspath(path)
        fmt = os.environ.get("XETEX_TEST_FORMAT") or subprocess.check_output(
            ["kpsewhich", "-engine=xetex", "-progname=xelatex", "xelatex.fmt"], text=True).strip()
        cls.fmt = Path(fmt).resolve(strict=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)

    def tex(self, name, source, *flags, expect_error=False):
        (self.work / name).write_text(source, encoding="utf-8")
        run = subprocess.run([self.engine, "-no-shell-escape", "-interaction=nonstopmode",
                              "-halt-on-error", "-file-line-error", *flags, name],
                             cwd=self.work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=60, encoding="utf-8", errors="replace")
        if expect_error:
            self.assertGreater(run.returncode, 0, run.stdout)
        else:
            self.assertEqual(run.returncode, 0, run.stdout)
        return run.stdout

    def test_initex_format_roundtrip(self):
        self.tex("seed.tex", r"""\catcode123=1 \catcode125=2
\def\saved{value-before-dump}
\chardef\savednumber=73
\dump
""", "-ini", "-jobname=seed")
        fmt = self.work / "seed.fmt"
        self.assertTrue(fmt.is_file())
        log = self.tex("reload.tex", r"""\immediate\write16{CHECK:\saved:\number\savednumber}
\end
""", f"-fmt={fmt}")
        self.assertIn("CHECK:value-before-dump:73", log)

    def test_first_error_stops_input(self):
        log = self.tex("bad.tex", r"""\documentclass{article}
\begin{document}
\UnknownBenchmarkControl
\typeout{SHOULD-NOT-EXECUTE}
\end{document}
""", "-progname=xelatex", f"-fmt={self.fmt}", expect_error=True)
        self.assertRegex(log, r"bad\.tex:3: Undefined control sequence")
        self.assertNotIn("SHOULD-NOT-EXECUTE", log)
        self.assertFalse((self.work / "bad.pdf").exists())

    def test_missing_input_is_diagnosed(self):
        log = self.tex("missing.tex", r"""\documentclass{article}
\input{no-such-benchmark-input-714.tex}
\begin{document}Unreachable\end{document}
""", "-progname=xelatex", f"-fmt={self.fmt}", expect_error=True)
        self.assertRegex(log, r"(?s)File .no-such-benchmark-input-714\.tex. not found")
        self.assertFalse((self.work / "missing.pdf").exists())

    def test_pdf_internal_links_resolve_to_the_intended_pages(self):
        if not shutil.which("pdftohtml"):
            self.skipTest("pdftohtml is required to resolve PDF links")
        source = r"""\documentclass{article}
\usepackage{hyperref}
\begin{document}
\hypertarget{alpha}{First page.} \hyperlink{omega}{ForwardLink}
\newpage Middle page.
\newpage \hypertarget{omega}{Last page.} \hyperlink{alpha}{BackLink}
\end{document}
"""
        for _ in range(2):
            self.tex("links.tex", source, "-progname=xelatex", f"-fmt={self.fmt}")
        xml = subprocess.check_output(["pdftohtml", "-q", "-i", "-xml", "-stdout", "links.pdf"],
                                      cwd=self.work, timeout=30)
        links = {(p.get("number"), "".join(a.itertext()).strip(), a.get("href").split("#")[-1])
                 for p in ET.fromstring(xml).findall("page") for a in p.iter("a")}
        self.assertIn(("1", "ForwardLink", "3"), links)
        self.assertIn(("3", "BackLink", "1"), links)


if __name__ == "__main__":
    unittest.main()
