"""Check the PGO release receipt and XJTU sample validation without TexBang."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

SRC = Path(__file__).resolve().parent / "profiling"
with patch.object(sys, "path", [str(SRC), *sys.path]):
    import pgo
    from texbang_xjtu_report import ENGINES, STAGES, score


class PgoBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.args = SimpleNamespace(work=root / "work", control=root / "bangtex",
                                    fmt=root / "fmt", baseline=root / "baseline",
                                    web2c=root, opt_level="2", strip=True)
        self.args.control.write_bytes(b"control")
        self.args.fmt.write_bytes(b"format")
        self.args.baseline.write_bytes(b"baseline")
        self.refs = {k: {"inputs_sha256": k} for k in pgo.TRAIN}

    def tool(self, argv, **kwargs):
        work = self.args.work
        if argv[0] == "strip":
            self.assertEqual(argv[1].parent, work)
            argv[1].write_bytes(argv[1].read_bytes().removesuffix(b"-symbols"))
        elif argv[-1] == "pgo-check-link":
            (work / "control").write_bytes(b"control-symbols")
        elif argv[-1] == "pgo-link":
            if "PGO_LFLAGS=-fprofile-generate" in argv:
                for name in ("xetex-xetex0", "xetex-xetexini"):
                    (work / "profiles" / (name + ".gcda")).write_bytes(b"counts")
            (work / "bangtex").write_bytes(b"candidate-symbols")
        else:
            self.fail(argv)

    def build(self):
        with patch.object(pgo.subprocess, "run", self.tool), \
                patch.object(pgo.bench, "executable", return_value="/usr/bin/xdvipdfmx"), \
                patch.object(pgo.bench, "command_text", return_value="gcc"), \
                patch.object(pgo, "trial") as run:
            pgo.build(self.args, self.refs, self.refs)
            self.assertEqual(run.call_count, len(pgo.TRAIN))
        receipt = json.loads((self.args.work / "build.json").read_text())
        self.assertEqual(receipt["control_sha256"], pgo.bench.digest(self.args.control))
        self.assertEqual(receipt["candidate_sha256"], pgo.bench.digest(self.args.work / "bangtex"))
        self.assertEqual(receipt["stripped"], self.args.strip)
        self.assertEqual(receipt["baseline_sha256"], pgo.bench.digest(self.args.baseline))
        self.assertEqual(receipt["profile_sha256"], {
            p.name: pgo.bench.digest(p) for p in (self.args.work / "profiles").glob("*.gcda")
        })

    def test_stripped_receipt_matches_release_files(self):
        self.build()
        self.assertEqual((self.args.work / "bangtex").read_bytes(), b"candidate")

    def test_unstripped_control_retains_symbols(self):
        self.args.strip = False
        self.args.control.write_bytes(b"control-symbols")
        self.build()
        self.assertEqual((self.args.work / "bangtex").read_bytes(), b"candidate-symbols")

    def test_mixed_control_is_still_rejected(self):
        self.args.control.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "refusing to mix builds"):
            self.build()
        self.assertFalse((self.args.work / "bangtex").exists())


class XjtuTiming(unittest.TestCase):
    def check_summary(self, samples, saved):
        fresh = score(samples)
        for key in ENGINES:
            # statistics.stdev can round its last bit differently across Python versions.
            self.assertAlmostEqual(fresh[key]["stdev_s"], saved[key]["stdev_s"], places=14)
            self.assertEqual(fresh[key]["median_s"], saved[key]["median_s"])
        for key in ("vs_plain", "vs_previous"):
            self.assertEqual(fresh[key], saved[key])

    def test_saved_benchmark_uses_the_recorded_build(self):
        build = json.loads((SRC / "texbang-xjtu-build.json").read_text())
        data = json.loads((SRC / "texbang-xjtu.json").read_text())
        env = data["environment"]
        self.assertEqual(env["engines"]["plain"]["engine_sha256"], build["control_sha256"])
        self.assertEqual(env["engines"]["candidate"]["engine_sha256"], build["candidate_sha256"])
        self.assertEqual(env["format_sha256"], build["format_sha256"])
        self.assertEqual(set(build["training_inputs"]), set(pgo.TRAIN))
        archive = SRC / "texbang-xjtu-profiles.zip"
        self.assertEqual(pgo.bench.digest(archive), build["profiles_zip_sha256"])
        with ZipFile(archive) as z:
            self.assertEqual({k: hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()},
                             build["profile_sha256"])
        for stage in STAGES:
            self.assertEqual(data["checks"][stage]["checked"], len(env["orders"]) * len(ENGINES))
            self.check_summary(data["samples_s"][stage], data["summary"][stage])
        wait = data["preamble_wait"]
        self.check_summary(wait["samples_s"], wait["summary"])

    def test_median_excludes_warmup_and_counts_paired_wins(self):
        rows = [dict(plain=1, previous=1, candidate=100)]
        rows.extend(dict(plain=10, previous=9, candidate=t) for t in [8, 8, 8, 10, 10, 11])
        summary = score(rows)
        self.assertEqual(summary["candidate"]["median_s"], 9)
        self.assertEqual(summary["vs_plain"], dict(saved_pct=10, wins=3))
        self.assertEqual(summary["vs_previous"], dict(saved_pct=0, wins=3))

    def test_incomplete_or_invalid_samples_are_rejected(self):
        rows = [dict.fromkeys(ENGINES, 1) for _ in range(7)]
        with self.assertRaises(ValueError):
            score(rows[:-1])
        for t in (0, -1, float("nan"), float("inf")):
            rows[-1]["candidate"] = t
            with self.assertRaises(ValueError):
                score(rows)
        del rows[-1]["candidate"]
        with self.assertRaises(ValueError):
            score(rows)
