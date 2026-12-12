"""Verify native OpenType font \\dump/reload and BANGTEX_PLAIN_FMT=1."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class NativeFontFormatTest(unittest.TestCase):
    def setUp(self):
        self.engine = Path(os.environ["BANGTEX_TEST_ENGINE"]).resolve(strict=True)
        self.env = os.environ.copy()
        self.env.setdefault(
            "TEXMFCNF",
            "/etc/texmf/web2c:/usr/share/texmf/web2c:/usr/share/texlive/texmf-dist/web2c",
        )
        local_fmt = self.engine.parent / "formats" / "xelatex.fmt"
        if local_fmt.is_file():
            self.base_texformats = str(local_fmt.parent) + os.pathsep
        else:
            self.base_texformats = self.env.get("TEXFORMATS", "")

    def _env_with_cache(self, cache_dir: Path, *, plain: bool = False) -> dict[str, str]:
        env = dict(self.env)
        env["TEXFORMATS"] = f"{cache_dir}{os.pathsep}{self.base_texformats}"
        if plain:
            env["BANGTEX_PLAIN_FMT"] = "1"
        else:
            env.pop("BANGTEX_PLAIN_FMT", None)
        return env

    def test_plain_and_gzip_format_dump_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "seed.tex").write_text(
                "\\catcode123=1 \\catcode125=2\n\\def\\hello{world}\\dump\n",
                encoding="ascii",
            )
            (work / "run.tex").write_text(
                "\\immediate\\write16{GREETING:\\hello}\\end\n",
                encoding="ascii",
            )
            flags = [
                str(self.engine), "-no-shell-escape", "-no-pdf",
                "-halt-on-error", "-interaction=nonstopmode",
            ]
            for name, plain, expect_gzip in (
                ("gzfmt", False, True),
                ("plainfmt", True, False),
            ):
                with self.subTest(fmt=name):
                    env = self._env_with_cache(work, plain=plain)
                    subprocess.run(
                        [*flags, "-ini", f"-jobname={name}", "seed.tex"],
                        cwd=work, env=env, capture_output=True, text=True,
                        timeout=60, check=True,
                    )
                    magic = (work / f"{name}.fmt").read_bytes()[:2]
                    if expect_gzip:
                        self.assertEqual(magic, b"\x1f\x8b")
                    else:
                        self.assertNotEqual(magic, b"\x1f\x8b")
                    res = subprocess.run(
                        [*flags, f"-fmt={name}", "run.tex"],
                        cwd=work, env=env, capture_output=True, text=True,
                        timeout=60, check=True,
                    )
                    self.assertIn("GREETING:world", res.stdout)

    def test_native_opentype_cjk_math_dump_and_pixel_parity(self):
        preamble = r"""\documentclass{article}
\usepackage{fontspec}
\usepackage{unicode-math}
\usepackage{xeCJK}
\setmainfont{XITS}[
  Mapping=tex-text,
  LetterSpace=2.0,
]
\setmathfont{XITS Math}
\setCJKmainfont{FandolSong-Regular.otf}[
  BoldFont=FandolSong-Bold.otf,
  AutoFakeSlant=0.2,
]
\newfontfamily\accentfont{Liberation Mono}[Color=CC2200]
"""
        body = r"""\begin{document}
\section{Native Font Format Parity}
English ligatures: -- --- ``quoted'' fi fl.
中文测试：\textbf{加粗宋体}与\textit{伪斜体宋体}。
{\accentfont Colored mono text 0123.}
\[
  \int_{0}^{\infty} e^{-x^2}\,dx = \frac{\sqrt{\pi}}{2}
\]
\end{document}
"""
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            cache = work / "cache"
            cache.mkdir()
            (work / "full.tex").write_text(preamble + body, encoding="utf-8")
            (work / "dump.tex").write_text(preamble + "\n\\dump\n", encoding="utf-8")
            (work / "body.tex").write_text(
                ("\n" * preamble.count("\n")) + body, encoding="utf-8"
            )

            env_plain = self._env_with_cache(cache, plain=True)
            base_cmd = [
                str(self.engine), "-no-shell-escape",
                "-halt-on-error", "-interaction=nonstopmode",
            ]
            ref = subprocess.run(
                [*base_cmd, "-fmt=xelatex", "full.tex"],
                cwd=work, env=env_plain, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(ref.returncode, 0, ref.stdout + ref.stderr)

            dump = subprocess.run(
                [
                    *base_cmd, "-ini", "-jobname=pre",
                    f"-output-directory={cache}", "&xelatex", "dump.tex",
                ],
                cwd=work, env=env_plain, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(dump.returncode, 0, dump.stdout + dump.stderr)
            fmt_path = cache / "pre.fmt"
            self.assertTrue(fmt_path.is_file())
            self.assertNotEqual(fmt_path.read_bytes()[:2], b"\x1f\x8b")

            fast = subprocess.run(
                [*base_cmd, "-jobname=fromfmt", "-fmt=pre", "body.tex"],
                cwd=work, env=env_plain, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(fast.returncode, 0, fast.stdout + fast.stderr)

            ref_txt = subprocess.check_output(
                ["pdftotext", str(work / "full.pdf"), "-"], text=True
            )
            fmt_txt = subprocess.check_output(
                ["pdftotext", str(work / "fromfmt.pdf"), "-"], text=True
            )
            self.assertEqual(ref_txt, fmt_txt)

            ref_ppm = subprocess.check_output(
                ["pdftoppm", "-r", "96", str(work / "full.pdf")]
            )
            fmt_ppm = subprocess.check_output(
                ["pdftoppm", "-r", "96", str(work / "fromfmt.pdf")]
            )
            self.assertEqual(ref_ppm, fmt_ppm)

    def test_missing_native_font_rejects_stale_format_cleanly(self):
        kpse = subprocess.check_output(
            ["kpsewhich", "FandolSong-Regular.otf"], text=True
        ).strip()
        if not kpse:
            self.skipTest("FandolSong-Regular.otf not installed")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            local_font = work / "TempLocalFont.otf"
            shutil.copy2(kpse, local_font)
            (work / "dump.tex").write_text(
                "\\catcode123=1 \\catcode125=2\n"
                "\\font\\f=\"[TempLocalFont.otf]\" at 10pt\n"
                "\\dump\n",
                encoding="ascii",
            )
            (work / "use.tex").write_text("\\f hi\\end\n", encoding="ascii")
            env = self._env_with_cache(work, plain=True)
            flags = [
                str(self.engine), "-no-shell-escape", "-no-pdf",
                "-halt-on-error", "-interaction=nonstopmode",
            ]
            subprocess.run(
                [*flags, "-ini", "-jobname=localfont", "dump.tex"],
                cwd=work, env=env, capture_output=True, text=True,
                timeout=60, check=True,
            )
            local_font.unlink()
            res = subprocess.run(
                [*flags, "-fmt=localfont", "use.tex"],
                cwd=work, env=env, capture_output=True, text=True, timeout=60,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertGreater(res.returncode, 0)  # clean exit, not signal/crash
            self.assertIn("Fatal format file error", res.stdout + res.stderr)
