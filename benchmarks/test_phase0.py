"""Controls for the extended harness, including visually indistinguishable errors."""

from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parent), *sys.path]):
    import bench
    import execution
    import oracle
    import stress
    import workflow


class Profiles(unittest.TestCase):
    def test_legacy_has_unchanged_inputs_and_new_profiles_are_selective(self):
        legacy = bench.catalog()
        old = json.loads((bench.ROOT / "baselines/repo-bc89c789-linux.json").read_text())
        self.assertEqual(legacy.keys(), old["cases"].keys())
        full = bench.catalog("full")
        self.assertGreaterEqual(len(full), 70)
        self.assertGreaterEqual(sum(c["suite"] == "regression" for c in full.values()), 30)
        self.assertTrue(bench.catalog("quick").keys() < full.keys())
        self.assertFalse(bench.catalog("stress").keys() & full.keys())
        for key, case in legacy.items():
            self.assertEqual(full[key], case)
            if case["suite"] == "synthetic":
                with tempfile.TemporaryDirectory() as tmp:
                    sha = bench.prepare(case, Path(tmp))
                    self.assertEqual(old["cases"][key]["inputs_sha256"], sha)

    def test_seeded_inputs_and_reducer(self):
        hashes = []
        for seed in (7, 7, 8):
            with tempfile.TemporaryDirectory() as tmp:
                case = bench.catalog("stress", seed)["font-switches"]
                hashes.append(bench.prepare(case, Path(tmp)))
        self.assertEqual(hashes[0], hashes[1])
        self.assertNotEqual(hashes[1], hashes[2])
        self.assertEqual(stress.minimize(list(range(64)), lambda xs: 12 in xs and 42 in xs),
                         [12, 42])

    def test_missing_dependency_is_visible_and_fails_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "missing.json"
            args = SimpleNamespace(warmups=0, repeats=1, seed=2, profile="full",
                                   check_convergence=False, timeout=2, mode="pdf", output=output,
                                   artifacts=None, suite="all", case=["section-bibliographies"],
                                   engine=sys.executable, format=Path(__file__))
            which = shutil.which
            with patch.object(bench, "environment", return_value={}), \
                    patch.object(shutil, "which", side_effect=lambda k: None if k == "biber" else which(k)), \
                    redirect_stderr(io.StringIO()):
                self.assertEqual(1, bench.run(args))
            report = json.loads(output.read_text())
            self.assertEqual(report["status"][args.case[0]], "missing_dependency")
            self.assertNotIn(args.case[0], report["cases"])
            self.assertTrue((output.with_suffix(".failures") / args.case[0] / "reproduce.json").is_file())


class ProcessAndPasses(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.args = SimpleNamespace(timeout=5, mode="pdf", check_convergence=False)

    def test_signal_timeout_and_nonzero_are_distinct(self):
        for command, category in [("import time; time.sleep(10)", "timeout"),
                                  ("import os,signal; os.kill(os.getpid(),signal.SIGTERM)", "crash"),
                                  ("raise SystemExit(23)", "unexpected_exit")]:
            with self.subTest(category=category), self.assertRaises(execution.Failure) as caught:
                execution.execute([sys.executable, "-c", command], self.work,
                                  0.1 if category == "timeout" else 5)
            self.assertEqual(caught.exception.category, category)

    def test_expected_failure_has_no_pdf_and_cannot_mask_another_error(self):
        case = dict(suite="regression", main="input.tex", passes=1,
                    rounds={"1": {"exit": 1, "messages": ["broken.tex:3:"],
                                   "absent": ["input.pdf"]}})

        def fail(argv, cwd, timeout, expected=0):
            self.assertEqual(expected, 1)
            return execution.Step(0.1, 0.02, 0, 20, 1, "./broken.tex:3: Forced error.")

        sample, pdf = workflow.recipe(case, self.work, self.args, "engine", "fmt", fail)
        self.assertIsNone(pdf)
        self.assertEqual(workflow.observe(case, sample, pdf)["pages"], 0)
        (self.work / "input.pdf").touch()
        with self.assertRaisesRegex(oracle.OracleError, "pass 1: stale"):
            workflow.recipe(case, self.work, self.args, "engine", "fmt", fail)

    def test_all_three_external_tools_preserve_order_and_pass_state(self):
        calls = []
        case = dict(suite="complex", main="input.tex", passes=3,
                    tools=[dict(after=1, name="bibtex", stem="chapter"),
                           dict(after=1, name="makeindex"), dict(after=2, name="biber")],
                    rounds={"1": {"files": {"input.aux": ["v1"]}}})

        def fake(argv, cwd, timeout):
            calls.append(argv)
            if argv[0] == "engine":
                (cwd / "input.aux").write_text(f"v{len(calls)}")
            return execution.Step(1, 0.4, 0.1, len(calls), 0, "")

        sample, _ = workflow.recipe(case, self.work, self.args, "engine", "fmt", fake)
        self.assertEqual([cmd[0] for cmd in calls], ["engine", "bibtex", "makeindex", "engine",
                                                   "biber", "engine"])
        self.assertEqual(calls[1], ["bibtex", "chapter"])
        self.assertEqual(calls[2], ["makeindex", "input.idx"])
        self.assertEqual(sample["total_s"], 6)
        self.assertEqual(sample["peak_kib"], 6)
        self.assertNotEqual(sample["rounds"][0]["files"], sample["rounds"][2]["files"])

    def test_convergence_checks_do_not_modify_or_time_the_fixed_pass_output(self):
        self.args.check_convergence = True
        case = dict(main="main.tex", suite="complex", passes=2)
        for values, category in [("abb", None), ("aba", "oscillation"), ("abcdefgh", "nonconvergence")]:
            states = iter(values)

            def fake(argv, cwd, timeout):
                (cwd / "main.aux").write_text(next(states))
                return execution.Step(2, 1, 0, 10, 0, "")

            with self.subTest(values=values):
                if category:
                    with self.assertRaises(execution.Failure) as caught:
                        workflow.recipe(case, self.work, self.args, "engine", "format", fake)
                    self.assertEqual(caught.exception.category, category)
                else:
                    sample, _ = workflow.recipe(case, self.work, self.args, "engine", "format", fake)
                    self.assertEqual(sample["converged_at"], 3)
                    self.assertEqual(sample["total_s"], 4)
                self.assertEqual((self.work / "main.aux").read_text(), "b")

    def test_swapped_writes_dropped_warning_dimension_drift_and_stale_file(self):
        def record(text, messages):
            (self.work / "events.probe").write_text(text)
            return workflow.observe({}, {"rounds": [
                oracle.pass_record(self.work, messages, 1, {})]}, None)

        log = "Package Probe Warning: retained\nBT:width=65536"
        good = record("early\nlate\n", log)
        for text, altered, field in (("late\nearly\n", log, "events.probe"),
                                     ("early\nlate\n", "BT:width=65536", "diagnostics"),
                                     ("early\nlate\n", log.replace("65536", "65537"), "diagnostics")):
            self.assertIn(field, " ".join(bench.differences(good, record(text, altered))))
        (self.work / "obsolete.aux").touch()
        self.assertIn("obsolete.aux", " ".join(bench.differences(good, record("early\nlate\n", log))))


@unittest.skipUnless(all(shutil.which(name) for name in ("xelatex", "pdftohtml", "pdftotext",
                                                         "pdftoppm", "pdfinfo")), "TeX and Poppler required")
class LinkMutation(unittest.TestCase):
    def test_invisible_link_mutation(self):
        engine = os.environ.get("XETEX_TEST_ENGINE", "xelatex")
        fmt = os.environ.get("XETEX_TEST_FORMAT")
        args = [engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error"]
        if fmt:
            args += ["-progname=xelatex", f"-fmt={fmt}"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for target in ("good", "wrong"):
                tex = r"""\documentclass{article}
\usepackage[hidelinks]{hyperref}
\begin{document}
\hyperlink{DEST}{Jump}
\newpage\hypertarget{wrong}{Second}
\newpage\hypertarget{good}{Third}
\end{document}""".replace("DEST", target)
                (root / "main.tex").write_text(tex)
                for _ in range(2):
                    subprocess.run([*args, "main.tex"], cwd=root, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, timeout=60, check=True)
                pdf = root / "main.pdf"
                current = oracle.fingerprint(pdf, {"links": []})
                if target == "good":
                    baseline = current
                    self.assertIn([1, "Jump", 3], baseline["links"])
            self.assertEqual(baseline["page_fingerprints"], current["page_fingerprints"])
            self.assertEqual(baseline["sidecars"], current["sidecars"])
            with self.assertRaisesRegex(oracle.OracleError, r"page 1.*Jump.*3.*\[2\]"):
                oracle.check_links(pdf, [[1, "Jump", 3]])
            self.assertIn("Jump", " ".join(bench.differences(baseline, current)))
