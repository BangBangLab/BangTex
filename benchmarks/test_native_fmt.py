"""Verify native OpenType font \\dump/reload and BANGTEX_PLAIN_FMT=1."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    from . import oracle, test_support
except ImportError:
    import oracle
    import test_support


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE"), "set BANGTEX_TEST_ENGINE")
class NativeFontFormatTest(unittest.TestCase):
    def setUp(self):
        self.engine = test_support.resolve_engine(required=True)
        self.env = os.environ.copy()
        self.env.setdefault("TEXMFCNF", test_support.DEFAULT_TEXMFCNF)
        self.base_texformats = test_support.local_texformats(self.engine, self.env)

    def _env_with_cache(self, cache_dir: Path, *, plain: bool = False) -> dict[str, str]:
        env = dict(self.env)
        env["TEXFORMATS"] = f"{cache_dir}{os.pathsep}{self.base_texformats}"
        if plain:
            env["BANGTEX_PLAIN_FMT"] = "1"
        else:
            env.pop("BANGTEX_PLAIN_FMT", None)
        return env

    def test_invalid_format_rejected_before_reading_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "damaged.fmt").write_bytes(b"not a format")
            (work / "read.tex").write_text("\\message{SHOULD-NOT-RUN}\\end\n")
            result = subprocess.run(
                [str(self.engine), "-no-pdf", "-no-shell-escape", "-halt-on-error",
                 "-interaction=nonstopmode", "-fmt=damaged", "read.tex"],
                cwd=work, env=self._env_with_cache(work), capture_output=True, timeout=60)
            self.assertGreater(result.returncode, 0)
            self.assertIn(b"Fatal format file error", result.stdout + result.stderr)
            self.assertNotIn(b"SHOULD-NOT-RUN", result.stdout)
            self.assertFalse((work / "read.xdv").exists())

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

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("kpsewhich"),
                         "needs Fontconfig and a TeX installation")
    def test_file_font_defers_discovery_until_named_lookup(self):
        source = subprocess.run(["kpsewhich", "lmroman10-regular.otf"], env=self.env,
                                capture_output=True, text=True, timeout=30)
        if source.returncode or not source.stdout.strip():
            self.skipTest("Latin Modern Roman not installed")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            fonts, cache = work / "fonts", work / "cache"
            fonts.mkdir()
            shutil.copyfile(source.stdout.strip(), fonts / "Local.otf")
            config = work / "fonts.conf"
            config.write_text(f"<fontconfig><dir>{fonts}</dir><cachedir>{cache}</cachedir>"
                              "</fontconfig>")
            env = dict(self.env, FONTCONFIG_FILE=str(config))
            flags = [self.engine, "-ini", "-etex", "-no-shell-escape", "-no-pdf",
                     "-interaction=nonstopmode", "-halt-on-error", "probe.tex"]
            file_font = r"""\catcode123=1 \catcode125=2
\font\local="[fonts/Local.otf]/OT" scaled 1000
\setbox0=\hbox{\local office}
\ifdim\wd0>0pt \else\errmessage{empty local font}\fi
"""
            named_font = r"""\font\named="Latin Modern Roman" scaled 1000
\setbox1=\hbox{\named office}
\ifdim\wd0=\wd1 \else\errmessage{font metrics changed}\fi
"""
            for extra in ("", named_font):
                (work / "probe.tex").write_text(file_font + extra + "\\end\n")
                result = subprocess.run(flags, cwd=work, env=env, capture_output=True,
                                        text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                # This unique directory can only have been indexed by this job.
                self.assertEqual(any(cache.glob("*")), bool(extra))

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

            ref_fp = oracle.fingerprint(work / "full.pdf", {})
            fmt_fp = oracle.fingerprint(work / "fromfmt.pdf", {})
            self.assertEqual(ref_fp["pages"], fmt_fp["pages"])
            self.assertEqual(ref_fp["page_fingerprints"], fmt_fp["page_fingerprints"])

    def test_missing_native_font_rejects_stale_format_cleanly(self):
        proc = subprocess.run(
            ["kpsewhich", "FandolSong-Regular.otf"],
            capture_output=True, text=True, timeout=30,
        )
        kpse = proc.stdout.strip() if proc.returncode == 0 else ""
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

    def test_corrupt_format_never_runs_body_then_same_path_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            env = self._env_with_cache(work)
            flags = [str(self.engine), "-no-pdf", "-no-shell-escape", "-halt-on-error",
                     "-interaction=nonstopmode"]
            fmt = test_support.seed_minimal_format(
                self.engine, work, env, "private", "\\def\\marker{loaded}", timeout=30
            )
            (work / "body.tex").write_text("\\message{BODY-\\marker}\\end\n")
            good = fmt.read_bytes()
            variants = test_support.corrupt_format_variants(good)
            for name, data, error in (
                    ("short plain", variants["short-plain"], b"Could not undump 8 1-byte item(s)"),
                    ("short gzip", variants["short-gzip"], b"Could not undump"),
                    ("bad crc", variants["crc"], b"Could not undump"),
                    ("trailer", variants["trailer"], b"Could not close format file"),
                    ("version", variants["bad-version-plain"], b"Fatal format file error"),
                    ("invalid header and trailer", variants["bad-header-and-trailer"],
                     b"Fatal format file error")):
                with self.subTest(name=name):
                    (work / "body.log").unlink(missing_ok=True)
                    (work / "body.xdv").unlink(missing_ok=True)
                    fmt.write_bytes(data)
                    result = subprocess.run([*flags, "-fmt=private", "body.tex"], cwd=work,
                                            env=env, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(error, result.stderr + result.stdout)
                    if error != b"Could not close format file":
                        self.assertNotIn(b"Could not close format file", result.stderr)
                    self.assertNotIn(b"BODY-", result.stdout)
                    self.assertFalse((work / "body.log").exists())
                    self.assertFalse((work / "body.xdv").exists())
            fmt.write_bytes(good)
            result = subprocess.run([*flags, "-fmt=private", "-recorder", "body.tex"],
                                    cwd=work, env=env, capture_output=True, check=True, timeout=30)
            self.assertIn(b"BODY-loaded", result.stdout)
            files = (work / "body.fls").read_text().splitlines()
            self.assertEqual(sum(line.startswith("INPUT ") and line.endswith("private.fmt")
                                 for line in files), 1)

    def test_outer_command_in_argument_preserves_first_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "outer.tex").write_text(
                "\\catcode123=1 \\catcode125=2 \\catcode35=6\n"
                "\\outer\\def\\forbidden{bad}\\def\\pass#1{#1}\n"
                "\\pass{\\forbidden}\\message{SHOULD-NOT-RUN}\\end\n")
            result = subprocess.run([str(self.engine), "-ini", "-etex", "-halt-on-error",
                                     "-no-pdf", "-interaction=nonstopmode", "outer.tex"],
                                    cwd=work, env=self.env, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"Forbidden control sequence found while scanning use of \\pass",
                          result.stdout)
            self.assertIn(b"l.3 \\pass{\\forbidden", result.stdout)
