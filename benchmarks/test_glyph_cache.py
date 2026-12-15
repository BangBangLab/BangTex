"""Check native advances against font-table metrics, outside the timed corpus."""

import subprocess
import tempfile
import unittest

try:
    from . import execution, test_support
except ImportError:
    import execution
    import test_support


class GlyphAdvanceTest(unittest.TestCase):
    def test_collisions_faces_sizes_and_directions(self):
        engine = test_support.resolve_engine("XETEX_TEST_ENGINE", "xetex")
        if engine is None:
            self.skipTest("xetex is required")
        fmt = test_support.resolve_format()
        fixture = test_support.BENCH_DIR / "fixtures" / "glyph-advances.tex"
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(
                execution.xelatex_cmd(engine, fixture, fmt or "xelatex", no_pdf=True),
                cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, errors="replace", timeout=60,
            )
        self.assertEqual(0, run.returncode, run.stdout)
        self.assertIn("ADVANCE-CHECKS-PASSED", run.stdout)
