"""Verify Unix texmf_casefold_search behavior in BangTex's bundled Kpathsea."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def _minimal_pdf() -> bytes:
    """Build a valid single-page PDF with an exact xref table."""
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] /Resources << >> /Contents 4 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Length 0 >>\nstream\n\nendstream\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


@unittest.skipUnless(os.name == "posix", "texmf_casefold_search is Unix-specific")
@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class CasefoldSearchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.engine = Path(os.environ["BANGTEX_TEST_ENGINE"]).resolve(strict=True)
        self.cnf_dir = self.work / "cnf"
        self.cnf_dir.mkdir()
        (self.cnf_dir / "texmf.cnf").write_text(
            "TEXINPUTS = .\n"
            "openin_any = a\n"
            "texmf_casefold_search = 1\n",
            encoding="ascii",
        )

    def _run_ini(self, tex_source: str, env_overrides=None, cnf_dir=None):
        tex_path = self.work / "probe.tex"
        tex_path.write_text(tex_source, encoding="ascii")
        env = {
            **os.environ,
            "TEXMFCNF": str(cnf_dir or self.cnf_dir),
            "LC_ALL": "C",
        }
        env.pop("texmf_casefold_search", None)
        if env_overrides:
            env.update(env_overrides)
        return subprocess.run(
            [
                str(self.engine),
                "-ini",
                "-etex",
                "-no-pdf",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "probe.tex",
            ],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_relative_pdf_graphic_casefold(self):
        vi = self.work / "Materials" / "VI"
        vi.mkdir(parents=True)
        (vi / "xjtu.pdf").write_bytes(_minimal_pdf())

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\count0=\\XeTeXpdfpagecount\"Materials/VI/XJTU.pdf\" \n"
            "\\immediate\\write16{PAGES:\\the\\count0}\n"
            "\\setbox0=\\hbox{\\XeTeXpdffile \"Materials/VI/XJTU.pdf\" }\n"
            "\\immediate\\write16{WD:\\the\\wd0}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PAGES:1", proc.stdout)
        self.assertNotIn("WD:0.0pt", proc.stdout)

    def test_pdf_output_embeds_casefolded_graphic(self):
        if not (self.engine.parent / "xdvipdfmx").exists():
            self.skipTest("adjacent xdvipdfmx driver not present")
        vi = self.work / "Materials" / "VI"
        vi.mkdir(parents=True)
        (vi / "xjtu.pdf").write_bytes(_minimal_pdf())

        tex_path = self.work / "embed.tex"
        tex_path.write_text(
            "\\catcode123=1 \\catcode125=2\n"
            "\\shipout\\hbox{\\XeTeXpdffile \"Materials/VI/XJTU.pdf\" }\n"
            "\\end\n",
            encoding="ascii",
        )
        env = {
            **os.environ,
            "TEXMFCNF": f"{self.cnf_dir}:{os.environ.get('TEXMFCNF', '')}".rstrip(":"),
            "LC_ALL": "C",
        }
        env.pop("texmf_casefold_search", None)
        proc = subprocess.run(
            [
                str(self.engine),
                "-ini",
                "-etex",
                "-no-shell-escape",
                "-interaction=nonstopmode",
                "-halt-on-error",
                "embed.tex",
            ],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        pdf = self.work / "embed.pdf"
        self.assertTrue(pdf.is_file() and pdf.stat().st_size > 0)

    def test_explicit_relative_openin_and_input_casefold(self):
        codes = self.work / "Codes"
        codes.mkdir()
        (codes / "PSO.m").write_text("function y = pso()\n", encoding="ascii")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\openin0=./Codes/pso.m\n"
            "\\ifeof0 \\immediate\\write16{FOUND:NO}\\else\n"
            "  \\read0 to \\line\n"
            "  \\immediate\\write16{FOUND:YES:\\line}\n"
            "\\fi\n"
            "\\closein0\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("FOUND:YES:function y = pso()", proc.stdout)

    def test_absolute_path_casefold(self):
        vi = self.work / "Materials" / "VI"
        vi.mkdir(parents=True)
        (vi / "xjtu.pdf").write_bytes(_minimal_pdf())
        abs_wrong_case = str(vi / "XJTU.pdf")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            f"\\count0=\\XeTeXpdfpagecount\"{abs_wrong_case}\" \n"
            "\\immediate\\write16{PAGES:\\the\\count0}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PAGES:1", proc.stdout)

    def test_directory_component_is_not_casefolded(self):
        vi = self.work / "Materials" / "VI"
        vi.mkdir(parents=True)
        (vi / "xjtu.pdf").write_bytes(_minimal_pdf())

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\count0=\\XeTeXpdfpagecount\"materials/vi/xjtu.pdf\" \n"
            "\\immediate\\write16{PAGES:\\the\\count0}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PAGES:0", proc.stdout)

    def test_exact_case_beats_casefold(self):
        both = self.work / "Both"
        both.mkdir()
        (both / "Foo.tex").write_text("EXACT\n", encoding="ascii")
        (both / "foo.tex").write_text("LOWER\n", encoding="ascii")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\openin0=Both/Foo.tex \\read0 to \\a \\closein0\n"
            "\\openin1=./Both/Foo.tex \\read1 to \\b \\closein1\n"
            "\\immediate\\write16{REL:\\a|EXPL:\\b}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("REL:EXACT |EXPL:EXACT ", proc.stdout)

    def test_deterministic_tie_breaking_between_case_variants(self):
        alt = self.work / "Alt"
        alt.mkdir()
        (alt / "bar.tex").write_text("LOWER\n", encoding="ascii")
        (alt / "BAR.tex").write_text("UPPER\n", encoding="ascii")

        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\openin0=Alt/Bar.tex \\read0 to \\a \\closein0\n"
            "\\immediate\\write16{PICK:\\a}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PICK:UPPER ", proc.stdout)

    def test_disabled_by_env_or_compile_default(self):
        codes = self.work / "Codes"
        codes.mkdir()
        (codes / "PSO.m").write_text("ok\n", encoding="ascii")

        # Disabled explicitly via env var overriding texmf.cnf
        proc_off = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\openin0=./Codes/pso.m \\ifeof0 \\immediate\\write16{E:MISS}\\else\\immediate\\write16{E:HIT}\\fi \\closein0\n"
            "\\openin1=Codes/pso.m \\ifeof1 \\immediate\\write16{R:MISS}\\else\\immediate\\write16{R:HIT}\\fi \\closein1\n"
            "\\end\n",
            env_overrides={"texmf_casefold_search": "0"},
        )
        self.assertEqual(proc_off.returncode, 0, proc_off.stdout + proc_off.stderr)
        self.assertIn("E:MISS", proc_off.stdout)
        self.assertIn("R:MISS", proc_off.stdout)

        # Unset in texmf.cnf defaults to disabled (matching TeX Live compile-time default)
        default_cnf = self.work / "cnf_default"
        default_cnf.mkdir()
        (default_cnf / "texmf.cnf").write_text("TEXINPUTS = .\nopenin_any = a\n", encoding="ascii")
        proc_def = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            "\\openin0=Codes/pso.m \\ifeof0 \\immediate\\write16{D:MISS}\\else\\immediate\\write16{D:HIT}\\fi \\closein0\n"
            "\\end\n",
            cnf_dir=default_cnf,
        )
        self.assertEqual(proc_def.returncode, 0, proc_def.stdout + proc_def.stderr)
        self.assertIn("D:MISS", proc_def.stdout)

    def test_dir_cache_invalidates_after_openout_same_pass(self):
        sub = self.work / "Gen"
        sub.mkdir()
        proc = self._run_ini(
            "\\catcode123=1 \\catcode125=2\n"
            # Prime directory cache for both '.' and 'Gen' with misses first.
            "\\openin0=fresh.tex \\ifeof0 \\immediate\\write16{P0:MISS}\\fi \\closein0\n"
            "\\openin1=Gen/subfile.tex \\ifeof1 \\immediate\\write16{P1:MISS}\\fi \\closein1\n"
            # Write new files in the exact same pass (raw initex stream numbers).
            "\\immediate\\openout0=Fresh.tex\n"
            "\\immediate\\write0{ROOTOK}\\immediate\\closeout0\n"
            "\\immediate\\openout1=Gen/SubFile.tex\n"
            "\\immediate\\write1{SUBOK}\\immediate\\closeout1\n"
            # Both exact-case and casefold lookups must immediately see the new files.
            "\\openin0=Fresh.tex \\read0 to \\a \\closein0\n"
            "\\openin1=fresh.tex \\read1 to \\b \\closein1\n"
            "\\openin2=Gen/subfile.tex \\read2 to \\c \\closein2\n"
            "\\immediate\\write16{READ:\\a|\\b|\\c}\n"
            "\\end\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("P0:MISS", proc.stdout)
        self.assertIn("P1:MISS", proc.stdout)
        self.assertIn("READ:ROOTOK |ROOTOK |SUBOK ", proc.stdout)


if __name__ == "__main__":
    unittest.main()
