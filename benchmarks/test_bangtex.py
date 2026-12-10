"""Check the public fork identity without relying on the installed system XeTeX."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class BangTexIdentity(unittest.TestCase):
    def setUp(self):
        self.engine = Path(os.environ["BANGTEX_TEST_ENGINE"]).resolve(strict=True)

    def test_version_and_help(self):
        version = subprocess.check_output([self.engine, "--version"], text=True)
        self.assertIn("BangTex 0.1.0", version)
        self.assertIn("XeTeX", version)
        self.assertIn("0.999992", version)
        help_text = subprocess.check_output([self.engine, "--help"], text=True)
        self.assertIn("bangtex", help_text.lower())

    def test_default_format_banner_and_primitives(self):
        env = os.environ.copy()
        local_fmt = self.engine.parent / "formats" / "xelatex.fmt"
        if local_fmt.is_file():
            env["TEXFORMATS"] = str(local_fmt.parent) + os.pathsep
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "main.tex").write_text(r"""\documentclass{article}
\begin{document}
\typeout{UPSTREAM-COMPAT:\number\XeTeXversion\XeTeXrevision}
BangTex test.
\end{document}
""", encoding="ascii")
            result = subprocess.run([self.engine, "-interaction=nonstopmode", "-halt-on-error",
                                     "-no-shell-escape", "main.tex"], cwd=work,
                                    env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("BangTex 0.1.0", result.stdout)
            log = (work / "main.log").read_text(errors="replace")
            self.assertIn("BangTex 0.1.0", log)
            self.assertIn("UPSTREAM-COMPAT:0.999992", log)
            self.assertTrue((work / "main.pdf").is_file())

    def test_explicit_format_and_progname_override_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            env = {**os.environ, "TEXFORMATS": str(work)}
            flags = [self.engine, "-no-shell-escape", "-no-pdf", "-halt-on-error",
                     "-interaction=nonstopmode"]
            (work / "seed.tex").write_text(
                "\\catcode123=1 \\catcode125=2\n\\def\\identity{custom-format}\\dump\n",
                encoding="ascii")
            subprocess.run([*flags, "-ini", "-jobname=custom", "seed.tex"], cwd=work,
                           env=env, stdout=subprocess.PIPE, timeout=60, check=True)
            (work / "read.tex").write_text(
                "\\immediate\\write16{BANGTEX-CHECK:\\identity}\\end\n", encoding="ascii")
            for option in ("-fmt=custom", "-progname=custom"):
                with self.subTest(option=option):
                    proc = subprocess.run([*flags, option, "read.tex"], cwd=work, env=env,
                                          capture_output=True, timeout=60, text=True)
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertIn("BANGTEX-CHECK:custom-format", proc.stdout)
