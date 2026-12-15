"""Check the benchmark protocol without invoking TeX or Poppler."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
    import bench


def oracle(pixel="a"):
    return {"schema": 1, "raster_dpi": 96, "pages": 1,
            "page_fingerprints": [{"pixel_sha256": pixel}], "sidecars": {}}


class CompileProtocol(unittest.TestCase):
    def test_each_pass_and_bibliography_are_timed_in_order(self):
        case = {"main": "report.tex", "passes": 3, "bibtex_after_pass": 1}
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for mode, expected in [
                ("pdf", ["engine", "bibtex", "engine", "engine"]),
                ("split", ["engine", "xdvipdfmx", "bibtex", "engine", "xdvipdfmx",
                           "engine", "xdvipdfmx"]),
            ]:
                args = SimpleNamespace(mode=mode, timeout=17)
                times = {"engine": 2, "bibtex": 3, "xdvipdfmx": 5}
                with self.subTest(mode=mode), patch.object(
                    bench, "execute", side_effect=lambda argv, cwd, timeout: SimpleNamespace(
                        seconds=times[argv[0]], user=1, system=0.1, peak_kib=120, code=0, output="")
                ) as timed:
                    sample, pdf = bench.compile_once(case, work, args, "engine", work / "x.fmt")
                    commands = [c.args[0] for c in timed.call_args_list]
                    self.assertEqual(expected, [cmd[0] for cmd in commands])
                    for call, cmd in zip(timed.call_args_list, commands):
                        self.assertEqual((work, 17), call.args[1:])
                        if cmd[0] == "engine":
                            self.assertIn("-no-shell-escape", cmd)
                            self.assertEqual(mode == "split", "-no-pdf" in cmd)
                        elif cmd[0] == "bibtex":
                            self.assertEqual(["bibtex", "report"], cmd)
                    self.assertEqual([2, 2, 2], sample["tex_s"])
                    self.assertEqual([3], sample["bibtex_s"])
                    self.assertEqual([5] * expected.count("xdvipdfmx"), sample["driver_s"])
                    self.assertEqual(sum(times[name] for name in expected), sample["total_s"])
                    self.assertEqual(work / "report.pdf", pdf)

    def test_fresh_work_directory_and_exclusion_of_warmup(self):
        elapsed = iter([1000, 2, 6])

        def prepare(case, source):
            (source / "main.tex").touch()
            return "input-hash"

        def compile_once(case, work, args, engine, fmt):
            self.assertEqual([work / "main.tex"], list(work.iterdir()))
            (work / "main.aux").touch()
            return {"total_s": next(elapsed)}, work / "main.pdf"

        case = {"id": "test", "suite": "synthetic", "passes": 1}
        with patch.object(bench, "prepare", prepare), patch.object(bench, "compile_once", compile_once), \
                patch.object(bench, "fingerprint", return_value=oracle()) as fp:
            result = bench.measure(case, SimpleNamespace(warmups=1, repeats=2), "", None)
        self.assertEqual(3, fp.call_count)
        self.assertEqual([2, 6], [s["total_s"] for s in result["samples"]])
        self.assertEqual(4, result["median_s"])
        self.assertEqual("input-hash", result["inputs_sha256"])

    def test_nondeterministic_runs_cannot_produce_a_baseline(self):
        case = {"suite": "synthetic", "passes": 1}
        with patch.object(bench, "prepare", return_value="hash"), \
                patch.object(bench, "compile_once", return_value=({"total_s": 1}, None)), \
                patch.object(bench, "fingerprint", side_effect=[oracle("a"), oracle("b")]):
            with self.assertRaisesRegex(ValueError, "nondeterministic.*page 1"):
                bench.measure(case, SimpleNamespace(warmups=0, repeats=2), "", None)


class CompareReports(unittest.TestCase):
    def compare(self, candidate, *, base=None, subset=None):
        original = {"one": {"inputs_sha256": "hash", "median_s": 2, "oracle": oracle()}}
        environment = dict.fromkeys(("cpu", "platform", "font_inventory_sha256", "format_sha256"))
        environment["tools"] = {}
        header = {"schema": 1, "errors": {}, "mode": "pdf", "environment": environment}
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()) as log:
            paths = [Path(tmp) / name for name in ("base.json", "new.json")]
            for path, cases in zip(paths, [base or original, candidate]):
                path.write_text(json.dumps({**header, "cases": cases}), encoding="utf-8")
            status = bench.compare(SimpleNamespace(baseline=paths[0], candidate=paths[1], case=subset))
            return status, log.getvalue()

    def test_changed_inputs_cannot_be_compared(self):
        with self.assertRaisesRegex(ValueError, "source or recipe changed"):
            self.compare({"one": {"inputs_sha256": "different", "median_s": 1, "oracle": oracle()}})

    def test_faster_but_visually_different_fails(self):
        status, log = self.compare({"one": {"inputs_sha256": "hash", "median_s": 1, "oracle": oracle("b")}})
        self.assertNotEqual(0, status)
        self.assertIn("page 1", log)
        self.assertIn("pixel_sha256", log)

    def test_different_case_sets_require_explicit_subset(self):
        entry = {"inputs_sha256": "hash", "median_s": 2, "oracle": oracle()}
        base, candidate = {"one": entry, "two": entry}, {"one": entry}
        with self.assertRaisesRegex(ValueError, "case sets differ"):
            self.compare(candidate, base=base)
        status, log = self.compare(candidate, base=base, subset=["one"])
        self.assertEqual(0, status)
        self.assertIn("MATCH", log)


if __name__ == "__main__":
    unittest.main()
