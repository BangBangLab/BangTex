"""Exercise the optional early BibTeX index and the conservative fallback."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_support as ts

ts.ensure_paths()
import bangtex_bibtex as index


AUX = b"\\citation{atlas}\n\\bibstyle{unsrt}\n\\bibdata{readings}\n"
SAMPLE = ts.BENCH_DIR / "synthetic" / "bibtex-citations"


class EligibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="bt-bib-test-")
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        self.aux = self.job / "main.aux"
        self.aux.write_bytes(AUX)
        self.database = self.job / "readings.bib"
        shutil.copyfile(SAMPLE / "readings.bib", self.database)

    def test_recursive_aux_and_multiple_local_databases(self):
        self.aux.write_bytes(b"\\@input{chapter.aux}\n")
        (self.job / "db").mkdir()
        (self.job / "db" / "extra.bib").touch()
        (self.job / "chapter.aux").write_bytes(AUX.replace(b"readings", b"readings,db/extra"))
        self.assertEqual(index._style(self.job, "main"), b"unsrt")
        (self.job / "db" / "extra.bib").unlink()
        self.assertIsNone(index._style(self.job, "main"))

    def test_uncertain_commands_and_nonlocal_paths(self):
        for data in (AUX * 2, AUX + b"\\@input{main.aux}", AUX + b"\\@input{missing.aux}",
                     AUX + b"\\@input{../other.aux}", AUX.replace(b"unsrt", b"quit"),
                     AUX.replace(b"unsrt", b"plain.bst"), AUX.replace(b"unsrt", b"Unsrt"),
                     AUX.replace(b"readings", b"../readings"), AUX.replace(b"readings", b"Readings"),
                     AUX.replace(b"readings", b"readings,readings"), AUX + b"\0",
                     AUX.replace(b"{unsrt}", b"{unsrt} junk")):
            with self.subTest(data=data):
                self.aux.write_bytes(data)
                self.assertIsNone(index._style(self.job, "main"))

    def test_aliased_outputs_and_inputs(self):
        bbl = self.job / "main.bbl"
        os.link(self.database, bbl)
        self.assertIsNone(index._style(self.job, "main"))
        bbl.unlink()
        bbl.symlink_to(self.job / "missing")
        self.assertIsNone(index._style(self.job, "main"))
        bbl.unlink()
        self.database.unlink()
        self.database.symlink_to(SAMPLE / "readings.bib")
        self.assertIsNone(index._style(self.job, "main"))

    def test_mixed_styles_and_ambiguous_lookup(self):
        (self.job / "unsrt.bst").touch()
        (self.job / "appendix.aux").write_bytes(AUX.replace(b"unsrt", b"plain"))
        proc = Mock(returncode=0)
        self.assertFalse(index._resolve(proc, self.job, ["main", "appendix"]))
        proc.communicate.assert_not_called()
        for paths, error in ((b".:extra\n./unsrt.bst\n", b"warning"),
                             (b"extra:.\n./unsrt.bst\n", b""),
                             (b".:extra\n./unsrt\n", b""),
                             (b".:extra\n./UNSRT.BST\n", b""),
                             (b".:extra\n./unsrt.bst\n./unsrt.bst\n", b"")):
            proc.communicate.return_value = paths, error
            self.assertFalse(index._resolve(proc, self.job, ["main"]))
        proc.communicate.return_value = b".:extra\n./unsrt.bst\n", b""
        self.assertEqual(index._resolve(proc, self.job, ["main"])["BSTINPUTS"], ".")
        proc.communicate.assert_called_with(b"unsrt\n", timeout=10)
        (self.job / "unsrt").touch()
        self.assertFalse(index._resolve(proc, self.job, ["main"]))

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux CPU affinity")
    def test_single_cpu_wrappers_and_environment(self):
        with patch.object(os, "sched_getaffinity", return_value={0}):
            self.assertIsNone(index._tools())
        for key in ("BSTINPUTS", "BIBINPUTS_bibtex", "KPATHSEA_DEBUG", "TEXMFDBS"):
            with patch.dict(os.environ, {key: "custom"}):
                self.assertIsNone(index._tools())
        for program in ("bibtex", "kpsewhich"):
            path = self.job / program
            path.write_text("#!/bin/sh\nexit 1\n")
            path.chmod(0o700)
        with patch.dict(os.environ, {"PATH": str(self.job)}):
            self.assertIsNone(index._tools())

    def test_helper_failure_and_tex_failure(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.communicate.side_effect = [subprocess.TimeoutExpired("kpsewhich", 10), (b"", b"")]
        with patch.object(index, "_tools", return_value=("kpsewhich",)), \
                patch.object(index.subprocess, "Popen", return_value=proc):
            with index.preload(self.job, ["main"]) as env:
                pass
        self.assertEqual(env, {})
        proc.kill.assert_called_once()
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(index, "_tools", return_value=("kpsewhich",)), \
                patch.object(index.subprocess, "Popen", return_value=proc), \
                self.assertRaises(subprocess.CalledProcessError):
            with index.preload(self.job, ["main"]):
                raise subprocess.CalledProcessError(7, "tex")
        proc.kill.assert_called_once()


@unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux CPU affinity")
class StockBibtexTests(unittest.TestCase):
    def setUp(self):
        if not index._tools():
            self.skipTest("needs stock TeX Live, two CPUs and standard input paths")
        tmp = tempfile.TemporaryDirectory(prefix="bt-bib-real-")
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)
        (self.job / "main.aux").write_bytes(b"\\@input{chapter.aux}\n")
        (self.job / "chapter.aux").write_bytes(AUX)
        shutil.copyfile(SAMPLE / "readings.bib", self.job / "readings.bib")

    def run_tool(self, **overrides):
        result = subprocess.run(["bibtex", "main"], cwd=self.job, capture_output=True,
                                env={**os.environ, **overrides}, timeout=10)
        return (result.returncode, result.stdout, result.stderr,
                (self.job / "main.bbl").read_bytes(), (self.job / "main.blg").read_bytes())

    def test_changed_inputs_warnings_and_errors(self):
        for citation, broken in ((b"atlas", False), (b"unknown", False), (b"atlas", True)):
            with self.subTest(citation=citation, broken=broken):
                with index.preload(self.job, ["main"]) as overrides:
                    (self.job / "chapter.aux").write_bytes(AUX.replace(b"atlas", citation))
                    if broken:
                        (self.job / "readings.bib").write_bytes(b"@book{atlas, author={unfinished")
                self.assertTrue(overrides)
                expected = self.run_tool()
                self.assertEqual(self.run_tool(**overrides), expected)
                self.assertEqual(bool(expected[0]), broken)
                if citation == b"unknown":
                    self.assertIn(b"Warning", expected[1])

    def test_new_local_style_shadows_installed_style(self):
        with index.preload(self.job, ["main"]) as first:
            pass
        self.assertNotEqual(first["BSTINPUTS"], ".")
        style = subprocess.check_output(["kpsewhich", "alpha.bst"], text=True).strip()
        with index.preload(self.job, ["main"]) as overrides:
            shutil.copyfile(style, self.job / "unsrt.bst")
        self.assertEqual(overrides["BSTINPUTS"], ".")
        self.assertEqual(self.run_tool(**overrides), self.run_tool())

    def test_changed_extra_config_disables_shortcut(self):
        with patch.dict(os.environ, {"TEXMFCNF": ts.DEFAULT_TEXMFCNF + ":" + str(self.job)}):
            with index.preload(self.job, ["main"]) as overrides:
                (self.job / "texmf.cnf").write_text("BIBINPUTS = /other\n")
        self.assertEqual(overrides, {})

    def test_environment_change_during_tex_disables_shortcut(self):
        with patch.dict(os.environ), index.preload(self.job, ["main"]) as overrides:
            os.environ["BSTINPUTS"] = "/unrelated"
        self.assertEqual(overrides, {})

    def test_full_cli_with_pdf_prestart(self):
        engine = ts.resolve_engine(default=str(ts.REPO_ROOT / "build/bangtex"))
        fmt = ts.resolve_format() or ts.REPO_ROOT / "build/formats/xelatex.fmt"
        if not engine or not fmt.is_file():
            self.skipTest("requires BangTex and private format")
        env = dict(os.environ, SOURCE_DATE_EPOCH="1700000000", FORCE_SOURCE_DATE="1", TZ="UTC")
        env.setdefault("TEXMFCNF", ts.DEFAULT_TEXMFCNF)
        for mode in ("stock", "early"):
            job = self.job / mode
            shutil.copytree(SAMPLE, job)
            flags = ["--preload-bibtex-index", "--prestart-pdf"] if mode == "early" else []
            result = subprocess.run(
                [str(ts.TOOLS_DIR / "bangtex-multipass"), "--engine", str(engine), "--format", str(fmt),
                 "--passes", "3", "--bibtex-after", "1", *flags, str(job / "main.tex")],
                env=env, capture_output=True, timeout=30, check=True)
            files = [(job / ("main." + ext)).read_bytes() for ext in ("aux", "log", "bbl", "blg", "xdv", "pdf")]
            if mode == "stock":
                reference = files, result.stdout, result.stderr
            else:
                self.assertEqual((files, result.stdout, result.stderr), reference)
