"""Check native advances against font-table metrics, outside the timed corpus."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class GlyphAdvanceTest(unittest.TestCase):
    def test_collisions_faces_sizes_and_directions(self):
        engine = os.environ.get("XETEX_TEST_ENGINE", "xetex")
        executable = shutil.which(engine)
        if not executable and "XETEX_TEST_ENGINE" not in os.environ:
            self.skipTest("xetex is required")
        self.assertIsNotNone(executable, engine)
        fmt = os.environ.get("XETEX_TEST_FORMAT")
        fixture = Path(__file__).resolve().parent / "fixtures" / "glyph-advances.tex"
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(
                [os.path.abspath(executable), "-progname=xelatex",
                 f"-fmt={Path(fmt).resolve() if fmt else 'xelatex'}",
                 "-no-shell-escape", "-no-pdf", "-interaction=nonstopmode",
                 "-file-line-error", "-halt-on-error", str(fixture)],
                cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", timeout=60)
        self.assertEqual(0, run.returncode, run.stdout)
        self.assertIn("ADVANCE-CHECKS-PASSED", run.stdout)
