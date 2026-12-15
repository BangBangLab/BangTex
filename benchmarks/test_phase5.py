"""Configuration, scoring and cross-host isolation tests for Phase 5."""

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).parent / "profiling"), *sys.path]):
    from phase5 import HOLDOUT, LIMITED, pages, score
    from phase5_checks import merge, variants


def times(*values):
    return [dict(total_s=x, pages_before=dict(pages=7, resident=7)) for x in values]


def examples(host):
    return dict(schema=1, complete=True, command="timing", host=host, driver_sha256="driver",
                baseline_sha256="control", build=dict(config_sha256="config", CC_version="gcc"),
                environment=dict(engine_sha256="engine", cpu="x86", platform="Linux"),
                warmups=1, pairs=6, order="forward/reverse", cpu_affinity=[0, 1], residency="warm",
                variants=["original", "default"], factor="index", recheck=False,
                cases={key: dict(samples=dict(original=times(*([1] * 6)),
                                              default=times(*([.95] * 6)))) for key in LIMITED})


class Measurement(unittest.TestCase):
    def test_cartesian_product(self):
        rows = list(variants())
        self.assertEqual(len({name for name, _, _ in rows}), 8)
        self.assertEqual(len({(*flags.values(), plain) for _, flags, plain in rows}), 8)

    def test_scoring_and_invalid_measurements(self):
        for values, fast, slow in (([.98] * 5 + [1], True, False),
                                  ([.97] * 4 + [1.01] * 2, False, False),
                                  ([1.02] * 6, False, False),
                                  ([1.03] * 6, False, True)):
            trial = score(dict(original=times(*([1] * 6)), default=times(*values)))["index"]
            self.assertEqual((trial["faster"], trial["recheck"]), (fast, slow))
        for broken in ([1] * 5, [0] * 6, [float("nan")] * 6):
            with self.assertRaises(ValueError):
                score(dict(original=times(*([1] * 6)), default=times(*broken)))

    def test_unverified_cold_pages_fail(self):
        with patch("phase5.condition_pages", return_value=dict(resident=1, pages=4)):
            with self.assertRaises(ValueError):
                pages(Path("private"), True)

    def combine(self, *records):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, data in enumerate(records):
                path = Path(tmp) / str(i)
                path.write_text(json.dumps(data))
                paths.append(path)
            return merge(paths)["groups"]

    def test_no_pooling_across_machines_and_rechecks(self):
        one, two = examples("a"), examples("b")
        two["cases"].pop(HOLDOUT[0])
        self.assertEqual([g["gate"]["index"]["passed"] for g in self.combine(one, two)],
                         [True, False])
        two.update(host="a", recheck=True)
        self.assertEqual(len(self.combine(one, two)), 2)
        two["recheck"] = False
        with self.assertRaises(ValueError):
            self.combine(one, two)

    def test_no_synthetic_or_missing_wins(self):
        data = examples("a")
        for key in HOLDOUT[1:]:
            data["cases"][key]["samples"]["default"] = times(*([1] * 6))
        gate = self.combine(data)[0]["gate"]["index"]
        self.assertFalse(gate["passed"])
        self.assertEqual(gate["improved"], HOLDOUT[:1])

    def test_reject_partial_duplicate_and_mislabeled_runs(self):
        data = examples("a")
        with self.assertRaises(ValueError):
            self.combine(data, data)
        for changes in (dict(complete=False), dict(residency="cold"), dict(pairs=4),
                        dict(variants=["original", "prefetch"])):
            with self.assertRaises(ValueError):
                self.combine({**data, **changes})
