"""Preflight and release gates for the format reader."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "profiling"), *sys.path]):
    from phase3 import PROJECTS, gate
    from phase3_replay import replay, summarize


class Replay(unittest.TestCase):
    def test_crossing_reads_copy_every_byte_and_wait_only_once(self):
        # The first two blocks are ready at 10 and 20. The third waits
        # until the first has been consumed at t=36 before starting.
        result = replay([(0, 0, 0, 1), (0, 1, 0, 29), (1, 5, 20, 30)],
                        [(0, 2, 10, 6), (2, 2, 10, 4), (4, 2, 10, 2)], 2, 2)
        self.assertEqual(result["sync_ns"], 80)
        self.assertEqual(result["producer_blocked_ns"], 16)
        self.assertEqual(result["copy_ns"], 12)
        self.assertEqual(result["wait_ns"], 16)
        self.assertEqual(result["model_ns"], 48)
        self.assertEqual(result["gain_ns"], 32)

    def test_invalid_trace_or_capacity(self):
        reads = [(0, 2, 0, 1)]
        chunks = [(0, 2, 1, 1)]
        for bad in ([], [(1, 2, 0, 1)], [(0, 3, 0, 1)], [(0, 2, -1, 1)]):
            with self.assertRaises(ValueError):
                replay(bad, chunks, 2, 2)
        with self.assertRaises(ValueError):
            replay(reads, chunks, 1 << 20, 9)
        with self.assertRaises(ValueError):
            replay(reads, [(0, 1, 1, 1), (2, 1, 1, 1)], 2, 2)

    def test_use_median_for_each_configuration(self):
        for median in (14_999_999, 15_000_000):
            trials = [{"models": {"a": {"gain_ns": value}, "b": {"gain_ns": 1}}}
                      for value in [0, median, 100_000_000]]
            self.assertEqual(summarize(trials)["prototype"], median == 15_000_000)


class PrefetchGate(unittest.TestCase):
    @staticmethod
    def case(times):
        return {"samples": {"before": [{"total_s": 1.0}] * 6,
                            "candidate": [{"total_s": t} for t in times]}}

    def test_only_real_projects_qualify_and_every_project_can_regress(self):
        cases = {k: self.case([1] * 6) for k in PROJECTS}
        for name in ("startup-page", "macro-expansion", "indexed-handbook", "ams-guide"):
            cases[name] = self.case([0.97] * 6)
        self.assertFalse(gate(cases)["timing_passed"])
        cases["ieee-paper"] = self.case([0.97] * 4 + [1.01] * 2)
        self.assertFalse(gate(cases)["timing_passed"])
        cases["ieee-paper"] = self.case([0.98] * 5 + [1.01])
        self.assertTrue(gate(cases)["timing_passed"])
        cases["macro-expansion"] = self.case([1.021] * 6)
        self.assertFalse(gate(cases)["timing_passed"])
        del cases["macro-expansion"]
        self.assertFalse(gate(cases)["timing_passed"])

ROOT = Path(__file__).resolve().parents[1]
ZLIB = ROOT / "build/bangtex-obj/libs/zlib"
XE = ROOT / "source/texk/web2c/xetexdir"


@unittest.skipUnless(sys.platform == "linux" and shutil.which("cc") and (ZLIB / "libz.a").is_file(),
                     "requires Linux and the daily build's bundled zlib")
class PrefetchTransport(unittest.TestCase):
    def test_queue_and_fallback(self):
        with tempfile.TemporaryDirectory() as job:
            subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O1", "-pthread",
                            "-DBANGTEX_HAVE_PREFETCH=1", "-I", XE, "-I", ZLIB / "include",
                            XE / "bangtex-format.c", XE / "format-prefetch.c",
                            ROOT / "benchmarks/profiling/prefetch-test.c",
                            *["-Wl,--wrap=" + s for s in ("pthread_create", "pthread_cond_wait",
                                                         "read", "calloc")],
                            ZLIB / "libz.a", "-o", "test"], cwd=job, check=True)
            subprocess.run(["./test"], cwd=job, check=True, timeout=60)
