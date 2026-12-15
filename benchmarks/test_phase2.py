"""The macro gate applies to paired end-to-end timings after correctness checks."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "profiling"), *sys.path]):
    from phase2 import gate, PROJECTS


def result(values, base=1.0):
    return {"samples": {"before": [{"total_s": base} for _ in values],
                        "macro": [{"total_s": value} for value in values]}}


class MacroGate(unittest.TestCase):
    def setUp(self):
        self.cases = {key: result([1.0] * 6) for key in PROJECTS}
        for key in ("thu-dissertation", "beamer-conference"):
            self.cases[key] = result([0.97] * 5 + [1.05])

    def test_wins_and_gain_must_both_hold_on_real_documents(self):
        self.assertTrue(gate(self.cases)["timing_passed"])
        self.cases["macro-expansion"] = result([0.50] * 6)
        for times in ([0.99] * 6, [0.95] * 4 + [1.01] * 2):
            self.cases["thu-dissertation"] = result(times)
            self.assertFalse(gate(self.cases)["timing_passed"])

    def test_watch_for_regression_above_both_thresholds(self):
        for base, duration, passed in ((0.1, 0.11, True), (10, 10.1, True), (1, 1.02, True),
                                       (0.5, 0.515, True), (1, 1.03, False)):
            self.cases["exam-table"] = result([duration] * 6, base)
            self.assertEqual(gate(self.cases)["timing_passed"], passed)

    def test_incomplete_experiment_cannot_pass(self):
        del self.cases["ieee-paper"]
        self.assertFalse(gate(self.cases)["timing_passed"])
        self.cases["exam-table"] = result([1] * 4)
        with self.assertRaises(ValueError):
            gate(self.cases)
