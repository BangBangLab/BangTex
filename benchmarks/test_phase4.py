"""Regression tests for the filename database and the private preamble tool."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

try:
    from . import test_support
except ImportError:
    import test_support

test_support.ensure_paths()
import bangtex_preamble as pre
import oracle

ROOT = test_support.REPO_ROOT
LIB = ROOT / "build/bangtex-obj/texk/kpathsea/.libs/libkpathsea.a"
TOOL = test_support.TOOLS_DIR / "bangtex-multipass"


class Database(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "linux" and shutil.which("cc") and LIB.is_file(),
                         "requires the Linux daily build")
    def test_collisions_across_databases_and_failed_scratch_allocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-DMAKE_KPSE_DLL",
                            "-I", LIB.parents[2], "-I", ROOT / "source/texk",
                            ROOT / "benchmarks/profiling/lsr-test.c", "-Wl,--wrap=calloc",
                            LIB, "-o", "test"], check=True, cwd=job)
            (job / "texmf.cnf").write_text("TEXMFDBS = a:b\n")
            (job / "a").mkdir()
            (job / "b").mkdir()
            first = b"./first:\nac.tex\n./middle:\nba.tex\n./empty:\n"
            lines = b"./lines:\r\n" + "文档.tex".encode() + b"\rvisible\0hidden\rboundary.tex"
            # CR ends the first 32 KiB block. Split a second name across
            # three blocks and finish both databases without a newline.
            first += b"\n" * (32767 - len(first) - len(lines)) + lines
            first += b"\r\n" + b"x" * 70000 + b"\nlast.tex"
            # Keep two whole NUL-free refills before the fallback cases.
            # End a filename in every lane, including CRLF split across
            # vectors, then split a filename across the 32 KiB refill.
            prefix = b"./lines:\n"
            for lane in range(32):
                key = f"lane-{lane}.tex".encode()
                prefix += b"\n" * ((lane - len(prefix) - len(key)) % 32)
                prefix += key + (b"\r\n" if lane % 2 else b"\n")
            prefix += b"\n" * (32765 - len(prefix)) + b"split.tex\r"
            prefix += b"\n" * (65536 - len(prefix))
            (job / "a/ls-R").write_bytes(prefix + first)
            (job / "b/ls-R").write_bytes(b"./.hidden:\rignored.tex\r./last:\rac.tex")
            env = dict(os.environ, TEXMFCNF=tmp, TEXMFDBS="a:b", BANGTEX_FAST_LSR="1")
            for mode in ("off", "on", "fail"):
                subprocess.run(["./test", mode], cwd=job, env=env, timeout=10, check=True)


class ProjectFixture(test_support.PreambleProjectFixture):
    CONFIG_SPEC = {"preamble": "pre.tex", "static": True, "dependencies": ["local"]}

    def setUp(self):
        super().setUp()
        self.local = self.job / "local"
        self.local.write_text("v1")


class Project(ProjectFixture):
    def test_only_declared_static_inputs(self):
        self.assertEqual(pre.configuration(self.doc, self.config)[0], "pre.tex")
        initial = self.header.read_text()
        for line in (r"\input{other}", r"\input{main.aux}", r"\write18{cmd}", r"\openout1=x",
                     r"\message{hello}", r"\newcommand{\x}{\time}", r"\usepackage{unknown}",
                     r"\ifcase\uniformdeviate2", "^^5cinput{name}", r"\makeindex"):
            self.header.write_text(initial + line + "\n")
            with self.subTest(line=line), self.assertRaises(ValueError):
                pre.configuration(self.doc, self.config)
        self.header.write_text(initial[len(pre.GUARD):])
        with self.assertRaises(ValueError):
            pre.configuration(self.doc, self.config)
        self.header.write_text(initial)
        self.doc.write_text("\\def\\dynamic{true}\n\\input{pre.tex}\n")
        with self.assertRaises(ValueError):
            pre.configuration(self.doc, self.config)

    def test_reject_side_effects_and_unstable_inputs(self):
        fls = self.root / "test.fls"
        for line in ["OUTPUT result.txt", "INPUT main.aux", "INPUT project.sty", "UNKNOWN other"]:
            fls.write_text(line + "\n")
            with self.subTest(line=line), self.assertRaises(ValueError):
                pre.inputs(fls, self.job, self.cache, "pre.tex", "main")

    def test_search_shadow_and_body_edit(self):
        dirs = [(str(self.job), False)]
        state = pre.directory_state(dirs)
        self.doc.write_text("different body")
        (self.job / "main.aux").touch()
        self.assertEqual(pre.directory_state(dirs), state)
        (self.job / "article.cls").touch()
        self.assertNotEqual(pre.directory_state(dirs), state)

    def test_inputs_normalizes_dotdot_paths(self):
        (self.job / "sub").mkdir()
        (self.job / "main.aux").write_text("% aux\n")
        (self.job / "project.sty").write_text("% sty\n")
        fls = self.root / "dotdot.fls"
        for line in ("INPUT sub/../main.aux", "INPUT sub/../project.sty"):
            fls.write_text(line + "\n")
            with self.subTest(line=line), self.assertRaises(ValueError):
                pre.inputs(fls, self.job, self.cache, "pre.tex", "main")

    def test_is_auxiliary_compound_and_plain_extensions(self):
        for name in ("main.aux", "main.ilg", "main.blg", "main.run.xml",
                     "main.synctex.gz", "main.synctex(busy)"):
            with self.subTest(aux=name):
                self.assertTrue(pre.is_auxiliary(Path(name)))
        for name in ("data.xml", "archive.gz", "chapter.tex", "style.sty"):
            with self.subTest(user=name):
                self.assertFalse(pre.is_auxiliary(Path(name)))
        dirs = [(str(self.job), False)]
        state = pre.directory_state(dirs)
        for name in ("main.ilg", "main.run.xml", "main.synctex.gz"):
            (self.job / name).touch()
        self.assertEqual(pre.directory_state(dirs), state)
        (self.job / "data.xml").touch()
        self.assertNotEqual(pre.directory_state(dirs), state)
        (self.job / "data.xml").unlink()
        (self.job / "archive.gz").touch()
        self.assertNotEqual(pre.directory_state(dirs), state)

    def test_file_line_error_diagnostics_captured(self):
        line = "./main.tex:12: Undefined control sequence."
        self.assertIsNotNone(pre.DIAGNOSTIC_RE.search(line.encode()))
        self.assertIsNotNone(oracle.DIAGNOSTIC_RE.search(line))
        record = oracle.pass_record(self.job, line + "\n", 1, {})
        self.assertEqual(record["diagnostics"], [line])


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE") and os.environ.get("XETEX_TEST_FORMAT"),
                     "set BANGTEX_TEST_ENGINE and XETEX_TEST_FORMAT")
class LiveProject(ProjectFixture):
    def setUp(self):
        super().setUp()
        self.engine = str(test_support.resolve_engine(required=True))
        self.fmt = test_support.resolve_format()
        self.argv = [TOOL, "--engine", self.engine, "--format", self.fmt, "--passes", "1",
                     "--preamble-cache", self.cache, "--preamble-config", self.config, self.doc]

    def tool(self, expected, code=0):
        step = subprocess.run(self.argv, cwd=self.job, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              timeout=120, text=True)
        self.assertEqual(step.returncode, code, step.stdout)
        self.assertIn("preamble cache " + expected, step.stdout)
        return step.stdout

    def build(self):
        return pre.materialize(self.engine, self.fmt, self.doc, self.config, self.cache)

    def test_snapshot_uses_request_environment_and_validated_dependencies(self):
        request = {**os.environ, "BANGTEX_PREAMBLE_CHECK": "0"}
        # The supervisor may have started with a different TeX installation.
        with patch.dict(os.environ, TEXMFCNF=str(self.root / "absent")):
            def prepare():
                return pre.prepare(self.engine, self.fmt, self.doc, self.config,
                                   self.cache, env=request)

            built, hit = prepare()
            self.assertFalse(hit)
            cached, hit = prepare()
            self.assertTrue(hit)
            self.assertEqual(built, cached)
            self.assertEqual(os.environ["TEXMFCNF"], str(self.root / "absent"))
        self.assertIn(self.local, cached.files)
        self.assertIn(self.config, cached.files)
        self.assertIn(self.header, cached.files)
        self.assertTrue(any(path.name == "article.cls" for path in cached.files))
        self.doc.write_text("% comment\n\\input{pre.tex}\nEdited body with ^^ escapes\n")
        self.assertTrue(cached.matches(self.doc))
        self.doc.write_text("% ^^ escape before input\n\\input{pre.tex}\n")
        self.assertFalse(cached.matches(self.doc))

    def test_hits_dependency_rebuild_damage_and_first_error(self):
        self.tool("built")
        self.doc.write_text(self.doc.read_text().replace("Hello.", "New body."))
        self.tool("hit")
        self.assertIn(b"New body", subprocess.check_output(["pdftotext", self.job / "main.pdf", "-"]))
        stamp = self.local.stat().st_mtime_ns
        self.local.write_text("v2")
        os.utime(self.local, ns=(stamp, stamp))
        self.tool("built")
        self.header.write_text(self.header.read_text() + "\\newcommand{\\textword}{cache}\n")
        self.tool("built")
        for path in self.cache.glob("*/*.fmt"):
            path.chmod(0o600)
            path.write_bytes(b"damaged")
        self.tool("built")
        self.doc.write_text("\\input{pre.tex}\n\\begin{document}\n\\errUndefined\n")
        out = self.tool("hit", 1)
        self.assertIn("main.tex:3: Undefined control sequence", out)
        self.assertEqual(out.count("This is BangTex"), 1)
        self.header.write_text(self.header.read_text() + "\\message{Explicit-Message}\n")
        out = self.tool("unavailable", 1)
        self.assertEqual(out.count("Explicit-Message"), 1)

    def test_atomic_concurrent_publish_and_metadata_corruption(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            paths = list(pool.map(lambda _: self.build()[0], range(2)))
        self.assertTrue(all(p.is_file() for p in paths))
        path, hit = self.build()
        self.assertTrue(hit)
        manifest = path.parent / "current.json"
        manifest.write_text('{"record":{}}')
        self.assertFalse(self.build()[1])
        self.assertTrue(self.build()[1])

    def test_failed_restore_never_publishes(self):
        with patch.object(pre, "verify_load", side_effect=ValueError("restore failed")):
            with self.assertRaisesRegex(ValueError, "restore failed"):
                self.build()
        self.assertFalse(list(self.cache.glob("*/*.fmt")))
        self.assertFalse(list(self.cache.glob("*/current.json")))

    def test_changed_search_path_and_new_local_class(self):
        self.tool("built")
        with patch.dict(os.environ, TEXINPUTS=os.pathsep.join([".", str(self.root / "extra"), ""])):
            self.tool("built")
            self.tool("hit")
        self.tool("hit")
        installed = Path(subprocess.check_output(["kpsewhich", "article.cls"], text=True).strip())
        local = self.job / "article.cls"
        local.write_bytes(b"\\typeout{LOCAL-ARTICLE-CLASS}\n" + installed.read_bytes())
        self.assertEqual(self.tool("unavailable").count("LOCAL-ARTICLE-CLASS"), 1)
        local.unlink()
        self.tool("hit")

    def test_native_dependency_and_unchanged_output(self):
        font = self.job / "current.ttf"
        for name in ("DejaVuSans.ttf", "DejaVuSerif.ttf"):
            location = subprocess.check_output(["kpsewhich", name], text=True).strip()
            shutil.copyfile(location, font)
            self.header.write_text(pre.GUARD + "\n\\documentclass{article}\n"
                                   "\\usepackage{fontspec}\n\\setmainfont{current.ttf}\n")
            self.tool("built")
            self.tool("hit")
            actual = oracle.fingerprint(self.job / "main.pdf", {})
            subprocess.run([self.engine, "-progname=xelatex", "-halt-on-error", "-no-shell-escape",
                            f"-fmt={self.fmt}", "main.tex"], cwd=self.job, capture_output=True,
                           check=True, timeout=60)
            self.assertEqual(actual, oracle.fingerprint(self.job / "main.pdf", {}))
        font.unlink()
        self.tool("unavailable", 1)
