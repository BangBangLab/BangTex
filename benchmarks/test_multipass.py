import io
from contextlib import redirect_stderr
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


TOOL = Path(__file__).resolve().parents[1] / "tools" / "bangtex-multipass"


class Multipass(unittest.TestCase):
    def invoke(self, doc, args, runner):
        with patch.object(sys, "argv", [str(TOOL), "--engine", sys.executable, *args, str(doc)]), \
             patch("subprocess.run", runner):
            runpy.run_path(str(TOOL), run_name="__main__")

    def test_bibtex_and_final_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "my paper.tex"
            doc.touch()
            calls = []
            def record(argv, cwd, check):
                self.assertEqual(cwd, doc.parent)
                self.assertTrue(check)
                if argv[0] == "bibtex":
                    self.assertEqual(argv[1:], [doc.stem])
                    calls.append("bibtex")
                else:
                    self.assertEqual(argv[-1], doc.name)
                    calls.append("xdv" if "-no-pdf" in argv else "pdf")
            self.invoke(doc, ["--passes", "3", "--bibtex-after", "1"], record)
            self.assertEqual(calls, ["xdv", "bibtex", "xdv", "pdf"])

    def test_stops_after_first_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "test.tex"
            doc.touch()
            def fail(argv, **kwargs):
                self.assertIn("-no-pdf", argv)
                raise subprocess.CalledProcessError(7, argv)
            with self.assertRaises(SystemExit) as cm:
                self.invoke(doc, ["--passes", "2"], fail)
            self.assertEqual(cm.exception.code, 7)

    def test_invalid_recipe(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            self.invoke(Path("test.tex"), ["--passes", "2", "--bibtex-after", "2"],
                        lambda *args, **kwargs: self.fail("should not execute an engine"))
        self.assertEqual(cm.exception.code, 2)
