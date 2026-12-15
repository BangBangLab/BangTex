"""Offline accounting and negative controls for the diagnostic change file."""

import argparse
from collections import Counter
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "profiling"), *sys.path]):
    import phase6
    from phase6_model import analyze, barriers, decision, estimate, landmark
    from phase6_replay import audit


class Accounting(unittest.TestCase):
    def test_missing_landmark_never_becomes_a_cache_hit(self):
        with self.assertRaises(ValueError):
            landmark([dict(event="input", path="./pre/last.tex")], ("input", "last.tex"))
        self.assertIsNone(landmark([], None))
        with self.assertRaises(ValueError):
            phase6.decode(b'{"end_ns":1,"format_ns":1}\n')

    def test_shadow_labels_and_page_breaks(self):
        event = dict(parameters=0, input_depth=1, level=1, save_depth=0, condition=0,
                     nest=0, mode=1, page_contents=0, output_active=0, insertions=0,
                     streams=0, history=0, event="line")
        self.assertEqual(barriers(event, Counter(), False, False, False),
                         ["aux-changed", "xdv-prefix-changed", "external-inputs-changed"])
        for flag in ("output_active", "insertions", "page_contents", "nest"):
            self.assertIn("open-page", barriers({**event, flag: 1}, Counter(), True, True, True))
        # Even after closing the stream or seeing a clear page, an old
        # write still has to be reproduced exactly once.
        result = audit([dict(event="write"), event, event], 0, 2)
        self.assertEqual(result["locally_quiet"], 0)
        self.assertEqual(result["rejected_by"]["unreplayed-io"], 2)

    def test_charge_all_transfers_but_only_eligible_savings(self):
        costs = dict(table_bytes=100, xdv_bytes=20, median={
            "copy_s": .01, "save_s": .02, "load_s": .03, "xdv_s": .01})
        item = dict(upper_ns=500000000, retained_ns=0, deps=dict(hash_s=.02),
                    boundary=dict(table_bytes=100, xdv_bytes=20))
        row = dict(summary=dict(median_s=2), passes=[item, dict(item, retained_ns=500000000)])
        result = estimate(row, costs)
        self.assertAlmostEqual(result["hypothetical_net_s"], .8)
        self.assertAlmostEqual(result["safe_net_s"], .4)
        self.assertEqual(result["upper_pct"], 50)

    def test_gate_requires_real_project_and_resolved_state(self):
        def entry(net, upstream, blocked=False):
            return dict(upstream=upstream, edits={"last": dict(
                estimate=dict(safe_net_s=net), summary=dict(median_s=1, stdev_s=.01),
                passes=[dict(barriers=["scope"] if blocked else [])])})
        items = {"first": entry(.15, False), "second": entry(.2, False)}
        self.assertFalse(decision(items)["prototype"])
        for amount, blocked, ok in ((.1, False, False), (.2, True, False), (.2, False, True)):
            items["first"] = entry(amount, True, blocked)
            self.assertEqual(decision(items)["prototype"], ok)


@unittest.skipUnless(os.environ.get("BANGTEX_TEST_TRACE_ENGINE") and os.environ.get("XETEX_TEST_FORMAT"),
                     "set the Phase 6 probe and private test format")
class LiveTrace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = argparse.Namespace(format=Path(os.environ["XETEX_TEST_FORMAT"]).resolve(),
                                       timeout=120, mode="split")
        self.engine = str(Path(os.environ["BANGTEX_TEST_TRACE_ENGINE"]).resolve(strict=True))

    def fixture(self, key):
        job = self.root / key
        job.mkdir()
        case = phase6.bench.catalog("full")[key]
        phase6.bench.prepare(case, job)
        return case, job

    def run_trace(self, case, job, label):
        _, _, traces = phase6.capture(job, case, self.args, label, self.engine, self.root)
        return traces[0]

    def test_catcodes_dynamic_input_and_deferred_writes(self):
        for key, target, reason in (("active-nesting", ("input", "leveltwo.tex"), "scope"),
                                    ("rescan-tokens", ("line", 5), "dynamic-input"),
                                    ("copied-writes", ("line", 6), "unreplayed-io")):
            with self.subTest(case=key):
                case, job = self.fixture(key)
                trace = self.run_trace(case, job, key)
                data = analyze(trace, trace, 3, target)
                self.assertIn(reason, data["barriers"])
                self.assertEqual(data["retained_ns"], 0)
                if key == "copied-writes":
                    self.assertGreaterEqual(data["deferred_writes"], 2)

    def test_same_path_assets_invalidate_even_with_preserved_stat_time(self):
        for key in ("edit-font", "edit-image"):
            with self.subTest(case=key):
                case, job = self.fixture(key)
                before = self.run_trace(case, job, key + "-old")
                for path, update in case["edits"][0]["replace"].items():
                    stat = (job / path).stat()
                    shutil.copyfile(job / update["from"], job / path)
                    os.utime(job / path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                after = self.run_trace(case, job, key + "-new")
                end = phase6.marker((job / "main.tex").read_text(), r"\end{document}")
                data = analyze(after, before, end - 1, ("line", end))
                self.assertIn("external-inputs-changed", data["barriers"])

    def test_failure_stops_before_late_write_and_repair_matches_clean(self):
        case, job = self.fixture("recover-undefined")
        args = argparse.Namespace(warmups=0, repeats=1, check_convergence=True,
                                  mode="pdf", timeout=120)
        trace = self.root / "failure.jsonl"
        with patch.dict(os.environ, BT_EDIT_TRACE=str(trace)):
            result = phase6.bench.measure(case, args, self.engine, self.args.format)
        events = trace.read_text()
        self.assertEqual(events.count('"error",'), 1)
        self.assertEqual(result["oracle"]["rounds"][0]["exit"], 1)
        self.assertEqual(len(result["oracle"]["edits"]), 1)
