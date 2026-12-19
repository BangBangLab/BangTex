import gzip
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

    def test_ordered_bibtex_jobs_and_pdf_every_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "thesis.tex"
            doc.touch()
            calls = []

            def record(argv, cwd, check):
                self.assertEqual(cwd, doc.parent)
                self.assertTrue(check)
                if argv[0] == "bibtex":
                    calls.append(argv[1])
                else:
                    self.assertNotIn("-no-pdf", argv)
                    self.assertIn("-no-shell-escape", argv)
                    calls.append("pdf")

            self.invoke(doc, ["--passes", "4", "--pdf-every-pass", "--bibtex-after", "2:appendix",
                              "--bibtex-after", "1", "--bibtex-after", "1:appendix"], record)
            self.assertEqual(calls, ["pdf", "thesis", "appendix", "pdf", "appendix", "pdf", "pdf"])

    def test_bad_or_duplicate_jobs_do_not_start_tex(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "main.tex"
            doc.touch()
            for spec in ("1", "1:main", "1:", "1:../other", "1:/etc", "1:-help", "1:a.aux",
                         "1:x:y", "0:a", "3:a", "bad"):
                with self.subTest(spec=spec), redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as error:
                    self.invoke(doc, ["--passes", "3", "--bibtex-after", "1", "--bibtex-after", spec],
                                lambda *a, **kw: self.fail("unexpected process"))
                self.assertEqual(error.exception.code, 2)

    def test_failed_second_bibliography_stops_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "main.tex"
            doc.touch()
            calls = []

            def fail(argv, **kwargs):
                calls.append(argv[-1])
                if argv == ["bibtex", "appendix"]:
                    raise subprocess.CalledProcessError(5, argv)

            with self.assertRaises(SystemExit) as error:
                self.invoke(doc, ["--passes", "4", "--bibtex-after", "1",
                                  "--bibtex-after", "1:appendix"], fail)
            self.assertEqual(error.exception.code, 5)
            self.assertEqual(calls, ["main.tex", "main", "appendix"])

    def test_invalid_recipe(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            self.invoke(Path("test.tex"), ["--passes", "2", "--bibtex-after", "2"],
                        lambda *args, **kwargs: self.fail("should not execute an engine"))
        self.assertEqual(cm.exception.code, 2)

    def test_cache_requires_explicit_format(self):
        with redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as cm:
            self.invoke(Path("test.tex"), ["--passes", "2", "--format-cache", "cache"],
                        lambda *args, **kwargs: self.fail("unexpected engine invocation"))
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("requires an explicit trusted --format", errors.getvalue())

    def test_preamble_options_require_a_private_format_and_a_config(self):
        for args in (["--preamble-cache", "cache"], ["--preamble-config", "pre.json"],
                     ["--preamble-cache", "cache", "--preamble-config", "pre.json"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                self.invoke(Path("main.tex"), ["--passes", "1", *args],
                            lambda *args, **kwargs: self.fail("unexpected engine invocation"))
            self.assertEqual(error.exception.code, 2)

    def test_preamble_fallback_keeps_format_cache_and_bibtex_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = root / "main.tex"
            doc.write_text("unreviewed document")
            fmt = root / "source.fmt"
            fmt.write_bytes(gzip.compress(b"base"))
            calls = []

            def record(argv, **kwargs):
                if argv[0] == "bibtex":
                    calls.append("bibtex")
                else:
                    cached = Path(next(o[5:] for o in argv if o.startswith("-fmt=")))
                    self.assertEqual(cached.read_bytes(), b"base")
                    self.assertEqual(argv[-1], doc.name)
                    calls.append("xdv" if "-no-pdf" in argv else "pdf")

            with redirect_stderr(io.StringIO()) as errors:
                self.invoke(doc, ["--passes", "2", "--bibtex-after", "1", "--format", str(fmt),
                                  "--format-cache", str(root / "plain"), "--preamble-cache",
                                  str(root / "cache"), "--preamble-config", str(root / "absent")], record)
            self.assertEqual(errors.getvalue().count("warning:"), 1)
            self.assertEqual(calls, ["xdv", "bibtex", "pdf"])

    def test_prepares_once_and_rechecks_on_next_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc, fmt, cache = root / "doc.tex", root / "test.fmt", root / "formats"
            doc.touch()
            fmt.write_bytes(gzip.compress(b"first"))
            args = ["--passes", "3", "--format", str(fmt), "--format-cache", str(cache)]
            seen = []

            def record(argv, **kwargs):
                path = Path(next(x[5:] for x in argv if x.startswith("-fmt=")))
                self.assertIn(cache, path.parents)
                seen.append(path.read_bytes())
                if len(seen) == 1:
                    fmt.write_bytes(gzip.compress(b"second"))

            self.invoke(doc, args, record)
            self.invoke(doc, args, record)
            self.assertEqual(seen, [b"first"] * 3 + [b"second"] * 3)

    def test_cache_warning_before_first_pass_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc, fmt, cache = root / "doc.tex", root / "test.fmt", root / "formats"
            doc.touch()
            for blocked in (False, True):
                with self.subTest(blocked=blocked), redirect_stderr(io.StringIO()) as errors:
                    if blocked:
                        cache.mkdir(exist_ok=True)
                        blocked_path = cache / "file"
                        blocked_path.touch()
                        directory = blocked_path
                        fmt.write_bytes(gzip.compress(b"test"))
                    else:
                        directory = cache
                        fmt.write_bytes(gzip.compress(b"test")[:-2])
                    calls = []

                    def record(argv, **kwargs):
                        self.assertEqual(errors.getvalue().count("warning:"), 1)
                        self.assertIn(f"-fmt={fmt}", argv)
                        calls.append(argv)

                    self.invoke(doc, ["--passes", "2", "--format", str(fmt),
                                      "--format-cache", str(directory)], record)
                    self.assertEqual(len(calls), 2)

    def test_failed_cached_pass_is_not_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, fmt = Path(tmp) / "main.tex", Path(tmp) / "test.fmt"
            doc.touch()
            fmt.write_bytes(gzip.compress(b"test"))
            calls = []

            def fail(argv, **kwargs):
                self.assertNotIn(f"-fmt={fmt}", argv)
                calls.append(argv)
                raise subprocess.CalledProcessError(9, argv)

            with self.assertRaises(SystemExit) as cm:
                self.invoke(doc, ["--passes", "3", "--format", str(fmt),
                                  "--format-cache", tmp, "--bibtex-after", "1"], fail)
            self.assertEqual(cm.exception.code, 9)
            self.assertEqual(len(calls), 1)

    def test_preamble_rejection_uses_warm_base_for_all_passes(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "path", [str(TOOL.parent), *sys.path]):
            import bangtex_zygote as bz

            root = Path(tmp)
            doc, fmt = root / "main.tex", root / "base.fmt"
            doc.touch()
            fmt.touch()
            info = {"fmt": str(root / "cached.fmt"), "socket": "worker.sock"}
            args = ["--passes", "2", "--format", str(fmt), "--zygote", tmp,
                    "--format-cache", "plain", "--preamble-cache", "cache",
                    "--preamble-config", "pre.json"]
            with patch.object(bz, "ensure_zygote", side_effect=[ValueError("unsupported"), info]) as ensure, \
                    patch.object(bz, "run_over_socket", return_value=(bz.RESP_EXITED, 0)) as run, \
                    redirect_stderr(io.StringIO()) as errors:
                self.invoke(doc, args, lambda *a, **kw: self.fail("unexpected cold pass"))
            self.assertEqual(ensure.call_count, 2)
            self.assertIn("preamble_cache", ensure.call_args_list[0].kwargs)
            self.assertEqual(ensure.call_args_list[1].kwargs["format_cache"], Path("plain"))
            self.assertEqual(errors.getvalue().count("warning:"), 1)
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertEqual(call.args[0], info["socket"])
                self.assertIn(f"-fmt={info['fmt']}", call.args[1])

    def test_warm_exit_and_signal_never_retry_cold(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, "path", [str(TOOL.parent), *sys.path]):
            import bangtex_zygote as bz

            doc = Path(tmp) / "main.tex"
            doc.touch()
            for kind, code, expected in ((bz.RESP_EXITED, 7, 7), (bz.RESP_SIGNALED, 15, 143)):
                with self.subTest(kind=kind), patch.object(bz, "run_over_socket", return_value=(kind, code)) as run, \
                        self.assertRaises(SystemExit) as error:
                    self.invoke(doc, ["--passes", "2", "--zygote-socket", "worker.sock"],
                                lambda *a, **kw: self.fail("unexpected cold pass"))
                self.assertEqual(error.exception.code, expected)
                run.assert_called_once()

    def test_pdf_compression_option_passes_output_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "preview.tex"
            doc.touch()
            for level in (None, "0", "1", "9"):
                calls = []

                def record(argv, cwd, check):
                    calls.append(argv)

                extra = [] if level is None else ["--pdf-compression", level]
                with self.subTest(level=level):
                    self.invoke(doc, ["--passes", "2", *extra], record)
                    self.assertEqual(len(calls), 2)
                    if level is None:
                        self.assertFalse(any(a.startswith("-output-driver=") for a in calls[-1]))
                    else:
                        flag = f"-output-driver=xdvipdfmx -q -E -z {level}"
                        self.assertIn(flag, calls[0])
                        self.assertIn(flag, calls[1])

    def test_invalid_pdf_compression_is_rejected_before_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "preview.tex"
            doc.touch()
            for bad in ("-1", "10", "33", "fast", "1.5", ""):
                with self.subTest(bad=bad), redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as error:
                    self.invoke(doc, ["--passes", "1", "--pdf-compression", bad],
                                lambda *a, **kw: self.fail("unexpected engine invocation"))
                self.assertEqual(error.exception.code, 2)
