"""Check visual-run packing against unmodified BangTex and count actual layout calls."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import tempfile

from ablation import bench


SCRIPT = """set pagination off
set confirm off
set disable-randomization off
set debuginfod enabled off
set $n=0
break layoutChars
commands
silent
set $n=$n+1
continue
end
run
printf "LAYOUT-CALLS:%d\\n", $n
"""


def compile_or_count(engine, fmt, iterations, count=False, *,
                     fixture=Path(__file__).with_suffix(".tex"), prefix="", symbol="layoutChars"):
    with tempfile.TemporaryDirectory(prefix="bangtex-bidi-") as temp:
        job = Path(temp)
        shutil.copyfile(fixture, job / "main.tex")
        argv = [engine, "-progname=xelatex", f"-fmt={fmt}", "-no-pdf", "-no-shell-escape",
                "-halt-on-error", "-interaction=nonstopmode", "-jobname=main",
                prefix + rf"\def\BidiIterations{{{iterations}}}\input main"]
        if count:
            commands = job / "count.gdb"
            commands.write_text(SCRIPT.replace("break layoutChars", "break " + symbol))
            log = subprocess.check_output(["gdb", "-nx", "-batch", "-x", str(commands),
                                           "--args", *argv], cwd=job, stderr=subprocess.STDOUT,
                                          env={**os.environ, **bench.FIXED_ENV}, timeout=180)
            if b"exited normally" not in log:
                raise RuntimeError(log[-2000:])
            return int(re.search(rb"LAYOUT-CALLS:(\d+)", log)[1])
        elapsed = bench.timed(argv, job, 120)
        bench.timed(["xdvipdfmx", "-q", "-E", "-o", "main.pdf", "main.xdv"], job, 120)
        oracle = bench.fingerprint(job / "main.pdf", {
            "expect_pages": 1, "expect_text": [f"Runs complete: {iterations}."]})
        return elapsed, bench.digest(job / "main.xdv"), oracle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("before", "after", "fmt", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=16000)
    parser.add_argument("--pairs", type=int, default=4)
    args = parser.parse_args()
    if args.output.exists() or args.pairs < 2 or args.pairs % 2 or args.iterations < 1:
        parser.error("provide a new output and a positive, even pair count")
    engines = {k: getattr(args, k).resolve(strict=True) for k in ("before", "after")}
    fmt = args.fmt.resolve(strict=True)
    report = {"engine_sha256": {k: bench.digest(v) for k, v in engines.items()},
              "fmt_sha256": bench.digest(fmt), "iterations": args.iterations,
              "fixture_sha256": bench.digest(Path(__file__).with_suffix(".tex")),
              "timing": "single fresh -no-pdf pass; PDF conversion and oracle excluded",
              "samples_s": {k: [] for k in engines}, "calls": {}}
    reference = None
    for i in range(args.pairs):
        for label in (("before", "after") if i % 2 == 0 else ("after", "before")):
            elapsed, xdv, oracle = compile_or_count(engines[label], fmt, args.iterations)
            if reference is None:
                reference = xdv, oracle
            if (xdv, oracle) != reference:
                raise ValueError("XDV bytes or output fingerprint changed")
            report["samples_s"][label].append(elapsed)
            print(label, elapsed, flush=True)
    for key, engine in engines.items():
        counts = [compile_or_count(engine, fmt, n, count=True) for n in (0, 4)]
        report["calls"][key] = {"zero": counts[0], "four": counts[1], "delta": counts[1] - counts[0]}
    a, b = (report["calls"][key]["delta"] for key in ("before", "after"))
    if not (a == 2 * b and b > 0):
        raise ValueError(f"mixed-node layout call count did not halve: {a} vs {b}")
    report["xdv_sha256"] = reference[0]
    report["oracle_matched"] = True
    report["medians_s"] = {k: statistics.median(v) for k, v in report["samples_s"].items()}
    with args.output.open("x") as out:
        json.dump(report, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
