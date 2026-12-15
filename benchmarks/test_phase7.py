"""Safety, replay and live checks for the two reviewed class prefixes."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

try:
    from . import test_support
except ImportError:
    import test_support

test_support.ensure_paths()
import bangtex_preamble as pre
from phase7 import PROFILES, STAGES, bench, score, split_header
from phase7_audit import analyze
from phase7_controls import score as control_score
from phase7_report import report
from oracle import pass_record

ROOT = test_support.REPO_ROOT


class Accounting(unittest.TestCase):
    def test_replay_saved_measurements(self):
        from zipfile import ZipFile
        directory = ROOT / "benchmarks/profiling"
        paths = list((directory / "phase7-data").glob("*.json"))
        with ZipFile(directory / "phase7-traces.zip") as archive:
            result = report(paths, archive.read)
            with self.assertRaises(ValueError):
                report(paths, lambda name: b"corrupt trace")
            with self.assertRaises(ValueError):
                report(paths + [paths[0]], archive.read)
        self.assertEqual(result, json.loads((directory / "phase7-report.json").read_bytes()))
        self.assertEqual(set(result["qualified"]), set(pre.PROFILES))

    def test_nested_costs_and_dynamic_sites(self):
        rows = [[0, "format", 1, 0, 0, ""], [10, "format", 0, 0, 0, ""],
                [12, "input", 0, 1, 1, "main.tex"], [14, "input", 0, 2, 1, "test.cls"],
                [18, "font", 1, 2, 2, ""], [19, "lookup", 1, 2, 2, ""],
                [22, "lookup", -1, 2, 2, ""], [23, "font", 0, 2, 2, ""],
                [24, "calendar", 0, 2, 7, ""], [25, "leave", 0, 2, 8, ""],
                [27, "line", 0, 1, 3, ""]]
        data = analyze(rows, 3)
        self.assertEqual(data["exclusive_ns"], {"main.tex": 4, "test.cls": 6, "font": 2, "lookup": 3})
        self.assertEqual(data["inclusive_ns"]["test.cls"], 11)
        self.assertEqual(data["events"]["lookup_failed"], 1)
        self.assertEqual(data["sites"], {"test.cls:7 calendar 0": 1})
        for bad in (rows[:-1], rows[:6] + rows[7:], rows[:6] + rows[5:3:-1] + rows[6:]):
            with self.assertRaises(ValueError):
                analyze(bad, 3)

    def test_hit_gate_and_negative_controls(self):
        def row(variant, value):
            return {s: dict(total_s=value, peak_kib=1024, cpu_s=value, oracle_sha256=s,
                            cache="plain" if variant == "plain" else
                            "built" if s in ("initial", "rebuild") else "hit") for s in STAGES}
        data = {v: [row(v, t) for _ in range(6)] for v, t in (("plain", 2), ("profile", 1.8))}
        self.assertTrue(score(data)["hit_gate"])
        for value, count in ((1.81, 6), (2.1, 2)):
            bad = deepcopy(data)
            for r in bad["profile"][:count]:
                r["body"]["total_s"] = value
            self.assertFalse(score(bad)["hit_gate"])
        for key, value in (("cache", "built"), ("oracle_sha256", "other"), ("total_s", float("nan"))):
            bad = deepcopy(data)
            bad["profile"][0]["body"][key] = value
            with self.assertRaises(ValueError):
                score(bad)
        data["plain"].pop()
        with self.assertRaises(ValueError):
            score(data)

    def test_control_score_exact_two_percent_boundary(self):
        def make_runs(candidate_s):
            return {
                "before": [{s: dict(total_s=1.0, cpu_s=1.0, peak_kib=1024)
                            for s in ("initial", "unchanged")} for _ in range(6)],
                "candidate": [{s: dict(total_s=candidate_s, cpu_s=candidate_s, peak_kib=1024)
                               for s in ("initial", "unchanged")} for _ in range(6)],
            }
        # 1.0 -> 1.02 has gain_pct == -2.0000000000000018 in IEEE-754 float; must not trigger recheck.
        boundary = control_score(make_runs(1.02))
        self.assertFalse(boundary["initial"]["recheck"])
        self.assertFalse(boundary["unchanged"]["recheck"])
        slower = control_score(make_runs(1.021))
        self.assertTrue(slower["initial"]["recheck"])


class Profile(test_support.PreambleProjectFixture):
    DOC_TEXT = "\\input{pre.tex}\n\\begin{document}Example.\\end{document}\n"
    HEADER_BODY = "\\documentclass{scrartcl}\n"
    CONFIG_SPEC = {"static": True, "preamble": "pre.tex", "profile": "scrartcl"}

    def test_profile_is_an_exact_sequence(self):
        for label, profile in pre.PROFILES.items():
            self.config.write_text(json.dumps(dict(self.spec, profile=label)))
            lines = list(profile.statements)
            self.header.write_text("\n".join([pre.GUARD, *lines]))
            self.assertEqual(pre.configuration(self.doc, self.config)[2], label)
            for changed in ([], [lines[-1] + "%"], [*lines, r"\usepackage{exsheets}"],
                            [*lines, r"\newcount\ok"], [r"\documentclass[11pt]{scrartcl}"],
                            [*lines, r"\input{thusetup}"], [*lines, r"\AtBeginDocument{\time}"]):
                self.header.write_text("\n".join([pre.GUARD, *changed]))
                with self.assertRaises(ValueError):
                    pre.configuration(self.doc, self.config)

    def test_unknown_profile_and_no_implicit_expansion(self):
        for spec in (dict(self.spec, profile=None), dict(self.spec, profile="beamer"),
                     dict(self.spec, profile=["x"]), dict(self.spec, packages=["exsheets"]),
                     dict(static=True, preamble="pre.tex")):
            self.config.write_text(json.dumps(spec))
            with self.assertRaises(ValueError):
                pre.configuration(self.doc, self.config)

    def test_pinned_search_misses_and_replaced_packages(self):
        missing = self.root / "missing.tex"
        search = f"kdebug:search([{missing}]) =>\n".encode()
        files = {"test.cls": "v1"}
        profile = pre.Profile((), pre.profile_inputs(files, self.header), pre.checksum([str(missing)]))
        self.assertEqual(pre.check_profile(profile, files, self.header, search), [str(missing)])
        for deps, trace in (({"test.cls": "v2"}, search), (files, b"")):
            with self.assertRaises(ValueError):
                pre.check_profile(profile, deps, self.header, trace)
        missing.touch()
        with self.assertRaises(ValueError):
            pre.check_profile(profile, files, self.header, search)

    def test_new_absolute_input_invalidates_hit(self):
        cache = self.root / "entry"
        cache.mkdir()
        missing = self.root / "previously-missing.cfg"
        blob = self.root / "plain.fmt"
        blob.write_bytes(b"format")
        record = dict(format=pre.digest(blob), inputs={}, roots=[], names=pre.directory_state([]),
                      missing=[str(missing)])
        fmt = pre.publish(cache, "key", record, blob)
        self.assertEqual(pre.cached(cache, "key"), fmt)
        missing.touch()
        self.assertIsNone(pre.cached(cache, "key"))


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_ENGINE") and os.environ.get("XETEX_TEST_FORMAT"),
                     "set the BangTex engine and matching private format")
class Live(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.engine = str(test_support.resolve_engine(required=True))
        self.base = test_support.resolve_format()
        env = patch.dict(os.environ, bench.FIXED_ENV)
        env.start()
        self.addCleanup(env.stop)

    def fixture(self, key):
        case = bench.catalog("full")[key]
        job = self.root / key
        job.mkdir()
        bench.prepare(case, job)
        split_header(case, job)
        return job / case["main"]

    def build(self, doc):
        return pre.materialize(self.engine, self.base, doc, doc.parent / "pre.json", self.root / "cache")

    def xdv(self, doc, fmt, epoch):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            job = Path(tmp) / "copy"
            shutil.copytree(doc.parent, job)
            cmd = [self.engine, "-progname=xelatex", "-no-pdf", "-no-shell-escape",
                   "-file-line-error", "-interaction=nonstopmode", "-halt-on-error", f"-fmt={fmt}", doc.name]
            proc = subprocess.run(cmd, cwd=job, env=dict(os.environ, SOURCE_DATE_EPOCH=epoch),
                                  capture_output=True, text=True, timeout=90)
            self.assertEqual(proc.returncode, 0, proc.stdout[-1200:])
            return ((job / doc.name).with_suffix(".xdv").read_bytes(),
                    pass_record(job, proc.stdout, proc.returncode, {}))

    def test_snapshot_across_dates_and_dynamic_hooks(self):
        # Deliberately bypass the environment key when *testing* a snapshot.
        # A cache miss would conceal a frozen clock or a lost initial special.
        for key in PROFILES:
            doc = self.fixture(key)
            extra = (r"\makeatletter\typeout{BT:Thesis date=\thu@date}\makeatother"
                     if key == "thu-dissertation" else
                     r"\makeatletter\typeout{BT:PGF seed=\pgfmath@rnd@z}\makeatother")
            doc.write_text(doc.read_text().replace(
                r"\begin{document}", r"\AtBeginDocument{\typeout{BT:Year=\the\year}}" +
                "\n" + extra + "\n" + r"\begin{document}"))
            fmt, hit = self.build(doc)
            self.assertFalse(hit)
            self.assertEqual(self.build(doc), (fmt, True))
            dates = []
            for epoch, year in (("1609459200", 2021), ("1735819740", 2025)):
                with self.subTest(key=key, epoch=epoch):
                    control, expected = self.xdv(doc, self.base, epoch)
                    observed, actual = self.xdv(doc, fmt, epoch)
                    self.assertIn(f"BT:Year={year}", expected["diagnostics"])
                    dates.append(next(msg for msg in expected["diagnostics"]
                                      if msg.startswith(("BT:Thesis date=", "BT:PGF seed="))))
                    self.assertEqual(actual, expected)
                    self.assertEqual(hashlib.sha256(observed).digest(), hashlib.sha256(control).digest())
            self.assertNotEqual(*dates)

    @unittest.skipUnless(os.environ.get("BANGTEX_TEST_PREAMBLE_PROBE"), "set the Phase 7 probe")
    def test_executed_operations_and_deferred_hook(self):
        doc = self.root / "main.tex"
        doc.write_text(r"""\documentclass{article}
\def\unused{\randomseed\time}
\setrandomseed 10
\edef\sample{\uniformdeviate 8}
\openin1=not-present.tex
\closein1
\AtBeginDocument{\typeout{BT:Deferred \the\year}}
\begin{document}
Test.
\end{document}
""")
        trace = self.root / "events"
        proc = subprocess.run([os.environ["BANGTEX_TEST_PREAMBLE_PROBE"], "-progname=xelatex",
                               "-no-shell-escape", "-no-pdf", "-halt-on-error", f"-fmt={self.base}",
                               doc.name], cwd=self.root, env=dict(os.environ, BT_PREAMBLE_TRACE=str(trace)),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stdout[-500:])
        self.assertIn("BT:Deferred 2021", proc.stdout)
        rows = [json.loads(line) for line in trace.read_text().splitlines()]
        self.assertEqual([r[2] for r in rows if r[1] == "format"], [1, 0])
        data = analyze(rows, 9)
        self.assertEqual(data["events"]["random"], 2)
        self.assertGreaterEqual(data["events"]["openin"], 1)
        self.assertIn("main.tex:8 calendar 3", data["sites"])
        self.assertNotIn("main.tex:2 calendar 0", data["sites"])
        # -ini writes a format without opening one for read: format close must not emit an unpaired 0.
        ini_doc = self.root / "seed.tex"
        ini_doc.write_text("\\catcode123=1 \\catcode125=2 \\dump\n")
        ini_trace = self.root / "ini-events"
        ini_proc = subprocess.run(
            [os.environ["BANGTEX_TEST_PREAMBLE_PROBE"], "-ini", "-no-shell-escape",
             "-no-pdf", "-halt-on-error", "-interaction=nonstopmode", ini_doc.name],
            cwd=self.root, env=dict(os.environ, BT_PREAMBLE_TRACE=str(ini_trace)),
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(ini_proc.returncode, 0, ini_proc.stdout[-500:])
        ini_rows = [json.loads(line) for line in ini_trace.read_text().splitlines()]
        self.assertEqual([r[2] for r in ini_rows if r[1] == "format"], [])

    def test_shadow_and_profile_damage(self):
        doc = self.fixture("exam-table")
        fmt, hit = self.build(doc)
        self.assertFalse(hit)
        fmt.chmod(0o600)
        fmt.write_bytes(b"damaged")
        self.assertFalse(self.build(doc)[1])
        shadow = doc.parent / "typearea.cfg"
        shadow.write_text("\\typeout{BT:LOCAL}\n")
        with self.assertRaises(ValueError):
            self.build(doc)
        shadow.unlink()
        self.assertTrue(self.build(doc)[1])
        with (doc.parent / "pre.tex").open("a") as f:
            f.write("\\usepackage{exsheets}\n")
        with self.assertRaises(ValueError):
            self.build(doc)

    def test_profile_fallback_and_body_error_do_not_retry(self):
        doc = self.fixture("exam-table")
        argv = [Path(pre.__file__).with_name("bangtex-multipass"), "--engine", self.engine,
                "--format", self.base, "--passes", "2", "--pdf-every-pass", "--format-cache",
                self.root / "plain", "--preamble-cache", self.root / "cache", "--preamble-config",
                doc.parent / "pre.json", doc]
        doc.write_text("\\input{pre.tex}\n\\begin{document}\n\\badCommand\n\\end{document}\n")
        for label in ("built", "hit", "unavailable"):
            if label == "unavailable":
                header = doc.parent / "pre.tex"
                header.write_text(header.read_text().replace("{scrartcl}", "[12pt]{scrartcl}"))
            proc = subprocess.run(argv, cwd=doc.parent, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, timeout=60)
            self.assertEqual(proc.returncode, 1, proc.stdout[-700:])
            self.assertIn("preamble cache " + label, proc.stdout)
            self.assertEqual(proc.stdout.count("This is BangTex"), 1)
            self.assertIn(doc.name + ":3: Undefined control sequence", proc.stdout)
        self.assertTrue(list((self.root / "plain").glob("*/*.fmt")))


if __name__ == "__main__":
    unittest.main()
