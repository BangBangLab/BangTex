"""Check the parallel preflight, checkpoint isolation and the archived cost gate."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "benchmarks/profiling"
with patch.object(sys, "path", [str(SRC), str(ROOT / "tools"), *sys.path]):
    import bangtex_preamble as pre
    from phase5 import bench, load
    from phase8_checkpoint import experiment, files, fingerprint, ledger, prefix_bytes, restore
    from phase8_font import score
    from phase8_report import body_result, report
    from oracle import pass_record


class FontChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name)

    def test_concurrent_inventory_and_config_are_both_required(self):
        config = self.job / "test.conf"
        config.write_bytes(b"one")
        both = threading.Barrier(2, timeout=10)

        def query(cmd, *, cwd, timeout, stderr, env=None):
            self.assertEqual((cwd, timeout, stderr), (self.job, 30, subprocess.PIPE))
            both.wait()
            if cmd[0] == "fc-list":
                self.assertEqual(cmd[1], "--format=%{file}:%{index}:%{family}:%{style}\n")
                return b"/a:0:Font:normal\n"
            self.assertEqual(cmd, ["fc-conflist"])
            return b"- inactive: ignored\n+ test.conf: loaded\n"

        with patch.object(os, "sched_getaffinity", return_value={0, 1}, create=True), \
                patch.object(subprocess, "check_output", side_effect=query), ThreadPoolExecutor(1) as worker:
            state = pre.font_state(self.job, pre.start_check(worker, pre.font_inventory, self.job))
        self.assertEqual(state, (hashlib.sha256(b"/a:0:Font:normal\n").hexdigest(),
                                 [("test.conf", pre.digest(config))]))

    def test_font_state_is_order_independent(self):
        config = self.job / "test.conf"
        config.write_bytes(b"cfg")
        first = b"/b:0:Beta:Regular\n/a:0:Alpha:Regular\n"
        second = b"/a:0:Alpha:Regular\n/b:0:Beta:Regular\n"
        results = []
        for payload in (first, second):
            def query(cmd, *, cwd, timeout, stderr, env=None, payload=payload):
                return payload if cmd[0] == "fc-list" else b"+ test.conf: loaded\n"

            with patch.object(subprocess, "check_output", side_effect=query):
                results.append(pre.font_state(self.job))
        self.assertEqual(results[0], results[1])

    def test_single_core_and_resource_failure_are_serial(self):
        pool = Mock()
        pool.submit.side_effect = RuntimeError("no thread")
        for affinity in ({1}, {1, 2}):
            with patch.object(os, "sched_getaffinity", return_value=affinity, create=True):
                check = Mock(return_value=42)
                self.assertEqual(pre.start_check(pool, check, self.job)(), 42)
                check.assert_called_once_with(self.job)
        self.assertEqual(pool.submit.call_count, 1)

    def test_inventory_timeout_is_not_a_hit(self):
        with ThreadPoolExecutor(1) as worker, patch.object(os, "sched_getaffinity", return_value={0, 1},
                                                          create=True):
            def fail(path):
                raise subprocess.TimeoutExpired("fc-list", 30)

            pending = pre.start_check(worker, fail, self.job)
            with patch.object(subprocess, "check_output", return_value=b""), self.assertRaises(
                    subprocess.TimeoutExpired):
                pre.font_state(self.job, pending)

    @unittest.skipUnless(shutil.which("fc-conflist") and shutil.which("fc-list"),
                         "needs Fontconfig utilities")
    def test_live_fontconfig_same_stat_change_and_font_appearance(self):
        root = self.job
        config, fonts = root / "fonts.conf", root / "fonts"
        fonts.mkdir()
        source = subprocess.check_output(["fc-list", "--format=%{file}\\n"]).decode().splitlines()
        font = next((Path(p) for p in source if p.lower().endswith((".ttf", ".otf"))
                     and Path(p).is_file()), None)
        if font is None:
            self.skipTest("no local OpenType or TrueType fonts")
        shutil.copyfile(font, fonts / ("first" + font.suffix))
        config.write_text(f"<fontconfig><dir>{fonts}</dir><cachedir>{root}/cache</cachedir>"
                          "<!-- A --></fontconfig>")
        with patch.dict(os.environ, FONTCONFIG_FILE=str(config)), ThreadPoolExecutor(1) as worker:
            def query():
                return pre.font_state(root, pre.start_check(worker, pre.font_inventory, root))

            first = query()
            self.assertEqual(first, pre.font_state(root))
            stamp = config.stat().st_mtime_ns
            config.write_bytes(config.read_bytes().replace(b" A ", b" B "))
            os.utime(config, ns=(stamp, stamp))
            second = query()
            self.assertEqual(first[0], second[0])
            self.assertNotEqual(first[1], second[1])
            shutil.copyfile(font, fonts / ("previously-missing" + font.suffix))
            self.assertNotEqual(second[0], query()[0])

    def test_snapshot_hash_never_overrides_stale_dependency(self):
        entry, source = self.job / "cache", self.job / "source"
        entry.mkdir()
        source.write_bytes(b"format")
        dep = self.job / "font.otf"
        dep.write_bytes(b"old")
        record = dict(format=pre.digest(source), inputs={str(dep): pre.digest(dep)},
                      roots=[], names=pre.directory_state([]))
        path = pre.publish(entry, "key", record, source)
        with ThreadPoolExecutor(1) as worker:
            self.assertEqual(pre.cached(entry, "key", worker), path)
            stamp = dep.stat().st_mtime_ns
            dep.write_bytes(b"new")
            os.utime(dep, ns=(stamp, stamp))
            self.assertIsNone(pre.cached(entry, "key", worker))
            dep.write_bytes(b"old")
            path.chmod(0o600)
            path.write_bytes(b"damage")
            self.assertIsNone(pre.cached(entry, "key", worker))


class Reproduction(unittest.TestCase):
    def test_saved_reports_and_reference(self):
        measurements = list((SRC / "phase8-data").glob("*.json"))
        result = report(measurements, SRC / "phase6-data")
        self.assertEqual(result, load(SRC / "phase8-report.json"))
        self.assertFalse(result["meets_project_count"])
        self.assertEqual(result["tools"]["before"], load(SRC / "phase7-report.json")["tools"])
        with ZipFile(SRC / "phase8-reference.zip") as z:
            for name, expected in result["tools"]["before"].items():
                self.assertEqual(hashlib.sha256(z.read("reference/" + name)).hexdigest(), expected)
        incomplete = [path for path in measurements if path.name != "body-indexed-handbook.json"]
        for bad in (incomplete, measurements + [measurements[0]]):
            with self.assertRaises(ValueError):
                report(bad, SRC / "phase6-data")

    def test_reject_bad_measurement_or_incomplete_replay(self):
        samples = load(SRC / "phase8-data/font.json")["cases"]["exam-table"]["stages"]["body"]["samples"]
        for k, value in (("cache", "built"), ("total_s", float("nan")), ("oracle_sha256", "bad")):
            changed = deepcopy(samples)
            changed["candidate"][1][k] = value
            with self.assertRaises(ValueError):
                score(changed)
        key = "thu-dissertation"
        row = load(SRC / "phase8-data/body-thu-dissertation.json")["cases"][key]
        ref = load(SRC / "phase6-data/thu-dissertation.json")["cases"][key]
        for i, field, value in ((0, "action", "checked"), (1, "output_sha256", "bad"),
                                (1, "verified", {}), (2, "costs_ns", {})):
            changed = deepcopy(row)
            changed["passes"][i][field] = value
            with self.assertRaises(ValueError):
                body_result(changed, ref)

    def test_font_score_exact_two_percent_boundary(self):
        def make_samples(candidate_s):
            return {
                "before": [dict(total_s=1.0, cache="hit", oracle_sha256="x") for _ in range(6)],
                "candidate": [dict(total_s=candidate_s, cache="hit", oracle_sha256="x") for _ in range(6)],
            }
        # 1.0 -> 1.02 has gain_pct == -2.0000000000000018 in IEEE-754 float; must not trigger recheck.
        self.assertFalse(score(make_samples(1.02))["recheck"])
        self.assertTrue(score(make_samples(1.021))["recheck"])

    def test_changed_prefix_and_incomplete_journal(self):
        prefix_bytes(b"abcd", b"abce", 3)
        for change, offset in ((b"xbcd", 0), (b"abce", 4), (b"abcd", 9)):
            with self.assertRaises(ValueError):
                prefix_bytes(b"abcd", change, offset)
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            (job / "main.tex").write_bytes(b"old")
            (job / "main.aux").write_bytes(b"prefix")
            before = fingerprint(files(job))
            (job / "main.aux").write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                restore(job, {}, {"main.aux"}, before, "main.tex", b"new")
            self.assertEqual((job / "main.tex").read_bytes(), b"old")
            fls = job / "main.fls"
            fls.write_text("OUTPUT ../escaped.txt\n")
            with self.assertRaises(ValueError):
                ledger(fls, job)


@unittest.skipUnless(all(os.environ.get(name) for name in
                         ("BANGTEX_TEST_CHECKPOINT", "BANGTEX_TEST_ENGINE", "XETEX_TEST_FORMAT")),
                     "set the Phase 8 diagnostic interpreter, release engine and matching format")
class LiveCheckpoint(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.job = Path(tmp.name) / "sample"
        self.job.mkdir()
        self.probe = os.environ["BANGTEX_TEST_CHECKPOINT"]
        self.argv = [os.environ["BANGTEX_TEST_ENGINE"], "-progname=xelatex",
                     "-fmt=" + os.environ["XETEX_TEST_FORMAT"], "-interaction=nonstopmode",
                     "-file-line-error", "-halt-on-error", "-no-shell-escape", "-no-pdf", "main.tex"]
        self.source = rb"""\documentclass{article}
\newwrite\probe
\begin{document}
\immediate\openout\probe=state.probe
\immediate\write\probe{one}
\typeout{BT:START}
\write\probe{two}
A first page.\newpage
Body.\write\probe{three}
\typeout{BT:DONE}
\end{document}
"""
        (self.job / "main.tex").write_bytes(self.source)
        control = self.job.parent / "original"
        shutil.copytree(self.job, control)
        result = bench.execute(self.argv, control, 60)
        self.old = dict(pass_record(control, result.output, result.code, {}), xdv=bench.digest(control / "main.xdv"))

    def test_live_pending_write_page_and_read_ahead(self):
        edited = self.source.replace(b"Body.", b"Revised body.")
        result = experiment(self.probe, self.argv, self.job, "main.tex", 9, edited, 60, self.old)
        self.assertEqual(result["prefix_events"][5], 1)
        self.assertEqual((self.job / "state.probe").read_bytes(), b"one\ntwo\nthree\n")
        self.assertNotEqual(bench.digest(self.job / "main.xdv"), self.old["xdv"])

    def test_live_error_does_not_repeat_prior_effects(self):
        edited = self.source.replace(b"Body.", rb"\undefinedAfterCheckpoint")
        experiment(self.probe, self.argv, self.job, "main.tex", 9, edited, 60, self.old, new_code=1)
        log = (self.job / "main.log").read_text()
        self.assertIn("main.tex:9: Undefined control sequence", log)
        self.assertEqual(log.count("BT:START"), 1)
        self.assertNotIn("BT:DONE", log)
        self.assertEqual((self.job / "state.probe").read_bytes(), b"one\ntwo\n")


if __name__ == "__main__":
    unittest.main()
