"""Verify -output-directory lookup in Web2C file-inspection primitives."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class OutputDirectoryPrimitivesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.engine = Path(os.environ["BANGTEX_TEST_ENGINE"]).resolve(strict=True)
        self.cnf_dir = self.work / "cnf"
        self.cnf_dir.mkdir()
        (self.cnf_dir / "texmf.cnf").write_text(
            "TEXINPUTS = .\nopenin_any = p\n",
            encoding="ascii",
        )

    def _run_ini(self, tex_source: str, outdir: Path):
        (self.work / "probe.tex").write_text(tex_source, encoding="ascii")
        env = {
            **os.environ,
            "TEXMFCNF": str(self.cnf_dir),
            "LC_ALL": "C",
        }
        return subprocess.run(
            [
                str(self.engine),
                "-ini",
                "-etex",
                "-no-pdf",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                f"-output-directory={outdir}",
                "probe.tex",
            ],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_filesize_moddate_dump_and_md5_find_files_in_output_directory(self):
        outdir = self.work / "build"
        outdir.mkdir()
        (outdir / "main.listing").write_text("hello\n", encoding="ascii")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\immediate\\write16{SIZE:\\filesize{main.listing}}\n"
            "\\immediate\\write16{MOD:\\filemoddate{main.listing}}\n"
            "\\immediate\\write16{DUMP:\\filedump offset 0 length 5 {main.listing}}\n"
            "\\immediate\\write16{MD5:\\mdfivesum file {main.listing}}\n"
            "\\end\n",
            outdir,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("SIZE:6", proc.stdout)
        self.assertRegex(proc.stdout, r"MOD:D:\d{14}")
        self.assertIn("DUMP:68656C6C6F", proc.stdout)
        self.assertIn("MD5:B1946AC92492D2347C6235B4D2611184", proc.stdout)

    def test_paranoid_openin_still_blocks_parent_traversal_and_dotfiles(self):
        outdir = self.work / "build"
        outdir.mkdir()
        (self.work / "secret.txt").write_text("top-secret\n", encoding="ascii")
        (outdir / ".hidden").write_text("dotfile\n", encoding="ascii")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\immediate\\write16{TRAV:[\\filesize{../secret.txt}]}\n"
            "\\immediate\\write16{DOT:[\\filesize{.hidden}]}\n"
            "\\end\n",
            outdir,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("TRAV:[]", proc.stdout)
        self.assertIn("DOT:[]", proc.stdout)


if __name__ == "__main__":
    unittest.main()
