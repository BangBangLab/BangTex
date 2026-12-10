"""Measure the ideal upper bound for parallel layout of runs within a single node."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile
import time

from ablation import bench

HERE = Path(__file__).resolve().parent
REV = "167c6c5e"
SOURCE = "source/texk/web2c/xetexdir/XeTeX_ext.c"
KEYS = "nodes runs multi_nodes max_runs layout_wall_ns layout_cpu_ns saved_wall_ns saved_cpu_ns".split()


def build(args):
    args.work.mkdir(parents=True)
    text = subprocess.check_output(["git", "show", f"{REV}:{SOURCE}"], text=True, cwd=HERE)
    insert = text.index("\nvoid\nmeasure_native_node(")
    text = text[:insert] + '\n#include "bidi_parallel.h"\n' + text[insert:]
    for old, new, count in [
        ("        UBiDiDirection dir;", "        struct BidiNode probe = {0};\n        UBiDiDirection dir;", 1),
        (" = layoutChars(engine, txtPtr,", " = bidi_timed_layout(&probe, engine, txtPtr,", 2),
        ("        ubidi_close(pBiDi);", "        bidi_end(&probe);\n        ubidi_close(pBiDi);", 1),
    ]:
        if text.count(old) != count:
            raise ValueError(f"wrong number of insertion sites for {old}")
        text = text.replace(old, new)
    (args.work / "XeTeX_ext.c").write_text(text)
    subprocess.run(["make", "-s", "-o", "Makefile", "-f", "Makefile", "-f",
                    str(HERE / "bidi_parallel.mk"), f"BIDI_DIR={HERE}", f"BIDI_OUT={args.work}",
                    "bidi-bound"], cwd=args.web2c, check=True)


def run_job(engine, fmt, key):
    with tempfile.TemporaryDirectory(prefix="bidi-bound-") as temp:
        job = Path(temp)
        if key == "bidi_runs":
            shutil.copyfile(HERE / "bidi_runs.tex", job / "main.tex")
            args = ["-jobname=main", r"\def\BidiIterations{16000}\input main"]
            stem = "main"
            inputs = bench.digest(job / "main.tex")
            case = {"expect_text": ["Runs complete: 16000."]}
        else:
            case = bench.catalog()[key]
            inputs = bench.prepare(case, job)
            args = [case["main"]]
            stem = Path(case["main"]).stem
        argv = [str(engine), "-progname=xelatex", f"-fmt={fmt}", "-no-pdf", "-no-shell-escape",
                "-halt-on-error", "-interaction=nonstopmode", *args]
        start = time.perf_counter_ns()
        p = subprocess.run(argv, cwd=job, env={**os.environ, **bench.FIXED_ENV},
                           capture_output=True, timeout=180, check=True)
        wall = time.perf_counter_ns() - start
        match = re.search(rb"^BIDI_BOUND ([0-9 ]+)$", p.stderr, re.M)
        result = {"process_wall_ns": wall}
        if match:
            values = list(map(int, match[1].split()))
            if len(values) != len(KEYS):
                raise ValueError("invalid probe record")
            result.update(zip(KEYS, values))
        bench.timed(["xdvipdfmx", "-q", "-E", "-o", stem + ".pdf", stem + ".xdv"], job, 180)
        return result, inputs, bench.digest(job / (stem + ".xdv")), bench.fingerprint(job / (stem + ".pdf"), case)


def measure(args):
    probe = args.work / "bangtex"
    if args.output.exists():
        raise ValueError("output already exists")
    report = {"revision": REV, "control_sha256": bench.digest(args.control),
              "probe_sha256": bench.digest(probe), "fmt_sha256": bench.digest(args.fmt), "cases": {}}
    for key in ("mixed-bidi", "persian-dropcap", "bidi_runs", "cjk-paragraphs"):
        reference = None
        results = {"control": [], "probe": []}
        for i in range(4):
            for label in (("control", "probe") if i % 2 == 0 else ("probe", "control")):
                sample, inputs, xdv, oracle = run_job(probe if label == "probe" else args.control, args.fmt, key)
                if reference is None:
                    reference = (xdv, oracle)
                if (xdv, oracle) != reference or (label == "probe") != ("nodes" in sample):
                    raise ValueError(f"probe or output mismatch: {key} {label}")
                results[label].append(sample)
        med = statistics.median
        frac = med(s["saved_wall_ns"] / s["process_wall_ns"] for s in results["probe"])
        report["cases"][key] = {"inputs_sha256": inputs, "xdv_sha256": xdv, "oracle_matched": True,
                                "samples": results, "ideal_saved_wall_fraction": frac,
                                "ideal_engine_speedup": 1 / (1-frac)}
        print(key, f"{frac:.3%}", flush=True)
    with args.output.open("x") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "measure"])
    parser.add_argument("--web2c", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--fmt", type=Path)
    parser.add_argument("--output", type=Path)
    a = parser.parse_args()
    a.work = a.work.resolve()
    if a.command == "build":
        if not a.web2c:
            parser.error("build requires --web2c")
        build(a)
    else:
        if not all((a.control, a.fmt, a.output)):
            parser.error("measure requires --control --fmt --output")
        a.control, a.fmt = a.control.resolve(strict=True), a.fmt.resolve(strict=True)
        measure(a)
